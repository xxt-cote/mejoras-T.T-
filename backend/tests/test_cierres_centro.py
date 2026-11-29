"""Cierre del centro por rango: fechas, citas, avisos separados por público y reapertura."""
from datetime import date, datetime, time, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models.init  # noqa: F401
from app.database import Base, get_db
from app.models.acceso_administrativo import AccesoAdministrativo, AccesoAdminEspecialidad, AccesoAdminPermiso
from app.models.auditoria import Auditoria
from app.models.cierre_centro import CierreCentro
from app.models.cita import Cita
from app.models.correo_log import CorreoLog
from app.models.dia_cerrado import DiaCerrado
from app.models.notificacion import Notificacion
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.rbac.admin_access import normalizar_especialidad
from app.routers import admin, cierres_centro, correos
from app.security import create_access_token
from app.services.agenda_disponibilidad_service import evaluar_disponibilidad_slot
from tests.agenda_fixtures import aprobar_jornada

LUNES = date.today() + timedelta(weeks=2)
LUNES -= timedelta(days=LUNES.weekday())
VIERNES = LUNES + timedelta(days=4)
DOMINGO = LUNES + timedelta(days=6)
INTERNO = "TEXTO-INTERNO-NO-PUBLICAR"


def _usuario(db, correo, rol, activo=True):
    u = Usuario(correo=correo, nombre=correo.split("@")[0], password="hash", rol=rol, activo=activo)
    db.add(u)
    db.flush()
    return u


def _admin(db, correo, perfil, esp=None, permisos=()):
    u = _usuario(db, correo, "admin")
    a = AccesoAdministrativo(usuario_id=u.id, perfil=perfil,
                             tipo_alcance="institucional" if esp is None else "especialidades")
    db.add(a)
    db.flush()
    if esp:
        db.add(AccesoAdminEspecialidad(acceso_admin_id=a.id, especialidad=esp,
                                       especialidad_normalizada=normalizar_especialidad(esp).normalizada))
    for p in permisos:
        db.add(AccesoAdminPermiso(acceso_admin_id=a.id, permiso=p))
    db.flush()
    return u


@pytest.fixture()
def ctx(monkeypatch):
    monkeypatch.setattr("app.services.correo_cola.PAUSA_REINTENTO_SEG", 0)
    enviados = []
    monkeypatch.setattr(correos, "_enviar_smtp", lambda d, a, c: (enviados.append((d, a, c)) or (True, None)))
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    ids = {"super": _usuario(db, "super@utem.cl", "superadmin").id}
    ids["general"] = _admin(db, "general@utem.cl", "administrador_general", permisos=["agenda.ver", "agenda.gestionar"]).id
    ids["esp"] = _admin(db, "esp@utem.cl", "administrador_especialidad", "Nutrición",
                        permisos=["agenda.ver", "agenda.gestionar"]).id
    ids["sin"] = _admin(db, "sin@utem.cl", "administrador_general", permisos=["agenda.ver"]).id
    for clave, esp in (("nut", "Nutrición"), ("kine", "Kinesiología")):
        u = _usuario(db, f"{clave}@utem.cl", "profesional")
        p = Profesional(nombre=clave, especialidad=esp, iniciales=clave[:2].upper(), estado="activo",
                        horario_inicio="09:00", horario_fin="13:00", duracion_min=30, usuario_id=u.id)
        db.add(p)
        db.flush()
        aprobar_jornada(db, p)
        ids[clave], ids[f"p_{clave}"] = u.id, p.id
    baja = _usuario(db, "baja@utem.cl", "profesional", activo=False)
    db.add(Profesional(nombre="baja", especialidad="Psicología", iniciales="BA", estado="activo", usuario_id=baja.id))
    ids["e1"] = _usuario(db, "e1@utem.cl", "estudiante").id
    ids["e2"] = _usuario(db, "e2@utem.cl", "estudiante").id
    db.commit()
    app = FastAPI()
    app.include_router(cierres_centro.router)
    app.include_router(admin.router)
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as client:
        yield db, client, ids, enviados
    db.close()
    engine.dispose()


def h(ids, clave):
    rol = "superadmin" if clave == "super" else "admin"
    return {"Authorization": "Bearer " + create_access_token({"id": ids[clave], "rol": rol})}


def _cita(db, est, prof, fecha, hora="10:00"):
    c = Cita(estudiante_id=est, profesional_id=prof, fecha=fecha.isoformat(), hora=hora, estado="pendiente")
    db.add(c)
    db.commit()
    return c


def _cerrar(client, ids, quien="super", desde=LUNES, hasta=DOMINGO, **extra):
    cuerpo = {"desde": desde if isinstance(desde, str) else desde.isoformat(),
              "hasta": hasta if isinstance(hasta, str) else hasta.isoformat(),
              "tipo": "receso", "motivo_publico": "Receso de invierno", "motivo_interno": INTERNO}
    cuerpo.update(extra)
    return client.post("/admin/cierres-centro", headers=h(ids, quien), json=cuerpo)


# ── Crear ─────────────────────────────────────────────────────────────────

def test_cierra_solo_dias_habiles_y_la_agenda_lo_respeta(ctx):
    db, client, ids, _ = ctx
    r = _cerrar(client, ids)
    assert r.status_code == 201 and r.json()["dias_cerrados"] == 5  # lunes a viernes; sábado y domingo no
    assert db.query(DiaCerrado).filter(DiaCerrado.cierre_id == r.json()["id"]).count() == 5
    res = evaluar_disponibilidad_slot(db, profesional_id=ids["p_nut"], fecha=VIERNES.isoformat(), hora="09:00")
    assert not res.disponible and res.motivo == "dia_cerrado"
    sig = evaluar_disponibilidad_slot(db, profesional_id=ids["p_nut"], fecha=(DOMINGO + timedelta(days=1)).isoformat(), hora="09:00")
    assert sig.disponible


def test_fecha_sin_cero_se_normaliza_y_si_cancela_las_citas(ctx):
    db, client, ids, _ = ctx
    cita = _cita(db, ids["e1"], ids["p_nut"], LUNES)
    sin_cero = f"{LUNES.year}-{LUNES.month}-{LUNES.day}"
    r = _cerrar(client, ids, desde=sin_cero, hasta=sin_cero)
    assert r.status_code == 201 and r.json()["citas_canceladas"] == 1
    db.expire_all()
    assert db.get(Cita, cita.id).estado == "cancelada"
    assert [d.fecha for d in db.query(DiaCerrado).all()] == [LUNES.isoformat()]


def test_cierre_de_un_dia_antiguo_tambien_normaliza_la_fecha(ctx):
    db, client, ids, _ = ctx
    cita = _cita(db, ids["e1"], ids["p_nut"], LUNES)
    sin_cero = f"{LUNES.year}-{LUNES.month}-{LUNES.day}"
    r = client.post("/admin/dias-cerrados", headers=h(ids, "super"), json={"fecha": sin_cero, "motivo": "Feriado"})
    assert r.status_code == 200 and r.json()["citas_canceladas"] == 1
    db.expire_all()
    assert db.get(Cita, cita.id).estado == "cancelada" and db.query(DiaCerrado).one().fecha == LUNES.isoformat()
    assert client.post("/admin/dias-cerrados", headers=h(ids, "super"), json={"fecha": "hola"}).status_code == 400


@pytest.mark.parametrize("cambios", [
    {"desde": "2026-13-45"}, {"hasta": "no-es-fecha"},
    {"desde": "2020-01-06", "hasta": "2020-01-10"},            # pasada
    {"hasta": (LUNES - timedelta(days=1)).isoformat()},        # invertida
    {"hasta": (LUNES + timedelta(days=200)).isoformat()},      # demasiado larga
    {"desde": (LUNES + timedelta(days=5)).isoformat(), "hasta": DOMINGO.isoformat()},  # solo fin de semana
    {"tipo": "vacaciones"}, {"motivo_publico": "ab"}, {"estado": "reabierto"},
])
def test_entradas_invalidas_no_crean_nada(ctx, cambios):
    db, client, ids, enviados = ctx
    assert _cerrar(client, ids, **cambios).status_code == 422
    assert db.query(CierreCentro).count() == 0 and db.query(DiaCerrado).count() == 0 and enviados == []


def test_solo_alcance_institucional_con_permiso(ctx):
    _, client, ids, _ = ctx
    assert _cerrar(client, ids, "esp").status_code == 403     # alcance por especialidad
    assert _cerrar(client, ids, "sin").status_code == 403     # solo agenda.ver
    assert _cerrar(client, ids, "general").status_code == 201
    assert client.get("/admin/cierres-centro", headers=h(ids, "sin")).status_code == 200


def test_dias_ya_cerrados_se_respetan(ctx):
    db, client, ids, _ = ctx
    db.add(DiaCerrado(fecha=LUNES.isoformat(), motivo="Antes"))
    db.commit()
    r = _cerrar(client, ids)
    assert r.json()["dias_cerrados"] == 4 and r.json()["dias_ya_cerrados"] == 1


# ── Avisos ────────────────────────────────────────────────────────────────

def test_un_correo_por_estudiante_y_uno_por_profesional_activo(ctx):
    db, client, ids, enviados = ctx
    _cita(db, ids["e1"], ids["p_nut"], LUNES, "09:00")
    _cita(db, ids["e1"], ids["p_kine"], VIERNES, "11:00")
    _cita(db, ids["e2"], ids["p_nut"], LUNES, "10:00")
    r = _cerrar(client, ids)
    assert r.json()["citas_canceladas"] == 3 and r.json()["estudiantes_avisados"] == 2
    destinos = sorted(d for d, _, _ in enviados)
    assert destinos == ["e1@utem.cl", "e2@utem.cl", "kine@utem.cl", "nut@utem.cl"]  # 'baja' (inactiva) no recibe
    e1 = next(c for d, _, c in enviados if d == "e1@utem.cl")
    assert LUNES.isoformat() in e1 and VIERNES.isoformat() in e1  # un solo correo con las dos citas
    nut = next(c for d, _, c in enviados if d == "nut@utem.cl")
    assert "2 cita(s)" in nut
    kine = next(c for d, _, c in enviados if d == "kine@utem.cl")
    assert "1 cita(s)" in kine
    assert db.query(Notificacion).filter(Notificacion.usuario_id == ids["e1"]).count() == 1


def test_profesional_sin_citas_igual_es_avisado(ctx):
    _, client, ids, enviados = ctx
    _cerrar(client, ids)
    assert sorted(d for d, _, _ in enviados) == ["kine@utem.cl", "nut@utem.cl"]
    assert all("No tienes citas pendientes" in c for _, _, c in enviados)


def test_el_motivo_interno_nunca_sale_en_ningun_aviso(ctx):
    db, client, ids, enviados = ctx
    cita = _cita(db, ids["e1"], ids["p_nut"], LUNES)
    _cerrar(client, ids)
    textos = [c for _, _, c in enviados] + [a for _, a, _ in enviados]
    textos += [n.mensaje for n in db.query(Notificacion).all()] + [l.cuerpo for l in db.query(CorreoLog).all()]
    db.expire_all()
    textos += [db.get(Cita, cita.id).motivo_cancelacion, db.query(DiaCerrado).first().motivo]
    textos += [a.detalle or "" for a in db.query(Auditoria).all()]
    assert textos and all(INTERNO not in t for t in textos)
    assert any("Receso de invierno" in t for t in textos)  # el público sí


def test_fallo_de_smtp_no_deshace_el_cierre_y_se_reintenta(ctx, monkeypatch):
    db, client, ids, _ = ctx
    intentos = []
    monkeypatch.setattr(correos, "_enviar_smtp", lambda d, a, c: (intentos.append(d) or (False, "SMTP caído")))
    cita = _cita(db, ids["e1"], ids["p_nut"], LUNES)
    assert _cerrar(client, ids).status_code == 201
    db.expire_all()
    assert db.get(Cita, cita.id).estado == "cancelada" and db.query(DiaCerrado).count() == 5
    assert intentos.count("e1@utem.cl") == 2  # dos intentos
    assert {l.error_envio for l in db.query(CorreoLog).all()} == {"SMTP caído"}


# ── Reabrir ───────────────────────────────────────────────────────────────

def test_reabrir_libera_la_agenda_y_avisa(ctx):
    db, client, ids, enviados = ctx
    cita = _cita(db, ids["e1"], ids["p_nut"], LUNES)
    cid = _cerrar(client, ids).json()["id"]
    enviados.clear()
    r = client.post(f"/admin/cierres-centro/{cid}/reabrir", headers=h(ids, "super"))
    assert r.status_code == 200 and r.json()["dias_reabiertos"] == 5 and r.json()["estado"] == "reabierto"
    db.expire_all()
    assert db.query(DiaCerrado).count() == 0
    assert db.get(Cita, cita.id).estado == "cancelada"  # no se restauran: se invita a reagendar
    assert sorted(d for d, _, _ in enviados) == ["e1@utem.cl", "kine@utem.cl", "nut@utem.cl"]
    assert "reagendar" in next(c for d, _, c in enviados if d == "e1@utem.cl")
    assert evaluar_disponibilidad_slot(db, profesional_id=ids["p_nut"], fecha=VIERNES.isoformat(), hora="09:00").disponible
    assert client.post(f"/admin/cierres-centro/{cid}/reabrir", headers=h(ids, "super")).status_code == 409
    assert db.query(Auditoria).filter(Auditoria.accion == "Reabrió un cierre del centro").count() == 1


def test_reabrir_deja_intactos_los_dias_que_ya_pasaron(ctx, monkeypatch):
    db, client, ids, _ = ctx
    cid = _cerrar(client, ids).json()["id"]
    miercoles = LUNES + timedelta(days=2)
    monkeypatch.setattr(cierres_centro, "ahora_local", lambda: datetime.combine(miercoles, time(8, 0)))
    r = client.post(f"/admin/cierres-centro/{cid}/reabrir", headers=h(ids, "super"))
    assert r.json()["dias_reabiertos"] == 3  # miércoles, jueves y viernes
    assert sorted(d.fecha for d in db.query(DiaCerrado).all()) == [LUNES.isoformat(), (LUNES + timedelta(days=1)).isoformat()]


def test_reabrir_exige_los_mismos_permisos(ctx):
    _, client, ids, _ = ctx
    cid = _cerrar(client, ids).json()["id"]
    assert client.post(f"/admin/cierres-centro/{cid}/reabrir", headers=h(ids, "esp")).status_code == 403
    assert client.post(f"/admin/cierres-centro/{cid}/reabrir", headers=h(ids, "sin")).status_code == 403
    assert client.post("/admin/cierres-centro/9999/reabrir", headers=h(ids, "super")).status_code == 404
