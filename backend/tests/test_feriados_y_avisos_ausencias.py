"""Carga inicial de feriados y avisos a quien resuelve ausencias (solicitud nueva y anulación)."""
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models.init  # noqa: F401
from app.database import Base, get_db
from app.models.acceso_administrativo import AccesoAdministrativo, AccesoAdminEspecialidad, AccesoAdminPermiso
from app.models.ausencia import FeriadoNacional
from app.models.correo_log import CorreoLog
from app.models.notificacion import Notificacion
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.rbac.admin_access import normalizar_especialidad
from app.routers import ausencias
from app.security import create_access_token
from app.services.feriados_chile import FERIADOS_CHILE, cargar_feriados_iniciales
from app.services.ausencias_service import evaluar

HOY = date(2026, 3, 2)


def _usuario(db, correo, rol, activo=True):
    u = Usuario(correo=correo, nombre=correo.split("@")[0], password="hash", rol=rol, activo=activo)
    db.add(u)
    db.flush()
    return u


def _admin(db, correo, esp, permisos):
    u = _usuario(db, correo, "admin")
    a = AccesoAdministrativo(usuario_id=u.id, perfil="administrador_especialidad", tipo_alcance="especialidades")
    db.add(a)
    db.flush()
    db.add(AccesoAdminEspecialidad(acceso_admin_id=a.id, especialidad=esp,
                                   especialidad_normalizada=normalizar_especialidad(esp).normalizada))
    for p in permisos:
        db.add(AccesoAdminPermiso(acceso_admin_id=a.id, permiso=p))
    db.flush()
    return u


@pytest.fixture()
def db_vacia():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    yield db
    db.close()
    engine.dispose()


# ── Feriados ──────────────────────────────────────────────────────────────

def test_carga_inicial_siembra_2026_y_2027_y_es_idempotente(db_vacia):
    total = sum(len(v) for v in FERIADOS_CHILE.values())
    assert cargar_feriados_iniciales(db_vacia) == total
    assert db_vacia.query(FeriadoNacional).count() == total == 33  # 16 en 2026 + 17 en 2027
    assert cargar_feriados_iniciales(db_vacia) == 0
    assert db_vacia.query(FeriadoNacional).count() == total


def test_carga_inicial_respeta_un_anio_ya_administrado(db_vacia):
    db_vacia.add(FeriadoNacional(fecha=date(2027, 1, 1), nombre="Año Nuevo (propio)"))
    db_vacia.commit()
    cargar_feriados_iniciales(db_vacia)
    # 2027 ya tenía datos: no se toca. 2026 sí se siembra.
    assert db_vacia.query(FeriadoNacional).filter(FeriadoNacional.fecha >= date(2027, 1, 1)).count() == 1
    assert db_vacia.query(FeriadoNacional).filter(FeriadoNacional.fecha < date(2027, 1, 1)).count() == 16


def test_las_fechas_sembradas_son_validas_y_unicas():
    for anio, lista in FERIADOS_CHILE.items():
        fechas = [f for f, _ in lista]
        assert len(set(fechas)) == len(fechas)
        assert all(f.year == anio for f in fechas)


def test_el_1_de_enero_ya_no_cuenta_como_dia_habil(db_vacia):
    cargar_feriados_iniciales(db_vacia)
    u = _usuario(db_vacia, "p@utem.cl", "profesional")
    db_vacia.commit()
    # Jue 31-dic-2026 al lun 4-ene-2027: el viernes 1 es feriado y 2-3 es fin de semana → 2 días hábiles.
    ev = evaluar(db_vacia, u.id, "feriado_legal", date(2026, 12, 31), date(2027, 1, 4), hoy=date(2026, 12, 5))
    assert ev["dias"] == 2


# ── Avisos a la administración ────────────────────────────────────────────

@pytest.fixture()
def ctx(monkeypatch):
    monkeypatch.setattr(ausencias, "_hoy", lambda: HOY)
    monkeypatch.setattr("app.services.correo_cola.PAUSA_REINTENTO_SEG", 0)
    enviados = []
    monkeypatch.setattr("app.routers.correos._enviar_smtp",
                        lambda dest, asunto, cuerpo: (enviados.append((dest, asunto, cuerpo)) or (True, None)))
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    ids = {}
    ids["super"] = _usuario(db, "super@utem.cl", "superadmin").id
    ids["admin_nut"] = _admin(db, "admin.nut@utem.cl", "Nutrición", ["ausencias.resolver"]).id
    ids["admin_kine"] = _admin(db, "admin.kine@utem.cl", "Kinesiología", ["ausencias.resolver"]).id
    ids["admin_sin"] = _admin(db, "admin.sin@utem.cl", "Nutrición", []).id
    ids["admin_baja"] = _admin(db, "admin.baja@utem.cl", "Nutrición", ["ausencias.resolver"]).id
    db.get(Usuario, ids["admin_baja"]).activo = False
    u = _usuario(db, "pro_nut@utem.cl", "profesional")
    db.add(Profesional(nombre="pro_nut", especialidad="Nutrición", usuario_id=u.id))
    ids["pro_nut"] = u.id
    db.commit()
    app = FastAPI()
    app.include_router(ausencias.router)
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as client:
        yield db, client, ids, enviados
    db.close()
    engine.dispose()


def _h(ids, clave, rol):
    return {"Authorization": "Bearer " + create_access_token({"id": ids[clave], "rol": rol})}


def _pedir(client, ids, **extra):
    cuerpo = {"tipo": "feriado_legal", "desde": "2026-03-09", "hasta": "2026-03-13", "motivo": "DATO-PRIVADO-123"}
    cuerpo.update(extra)
    return client.post("/ausencias", headers=_h(ids, "pro_nut", "profesional"), json=cuerpo)


def _correos(db):
    return {c.destinatario: c for c in db.query(CorreoLog).all()}


def test_solicitud_nueva_avisa_solo_a_quien_puede_resolverla(ctx):
    db, client, ids, enviados = ctx
    assert _pedir(client, ids).status_code == 201
    correos = _correos(db)
    # Superadmin y admin de Nutrición con el permiso; no el de Kinesiología, ni el sin permiso, ni el inactivo.
    assert set(correos) == {"super@utem.cl", "admin.nut@utem.cl"}
    assert all(c.enviado for c in correos.values())
    assert {d for d, _, _ in enviados} == set(correos)
    notif = {n.usuario_id for n in db.query(Notificacion).all()}
    assert notif == {ids["super"], ids["admin_nut"]}
    c = correos["super@utem.cl"]
    assert c.tipo == "ausencia_nueva" and "pendiente" in c.cuerpo
    assert "2026-03-09 al 2026-03-13" in c.cuerpo
    # El motivo puede traer datos de salud: nunca viaja por correo ni por notificación.
    assert "DATO-PRIVADO-123" not in c.cuerpo
    assert all("DATO-PRIVADO-123" not in (n.mensaje or "") for n in db.query(Notificacion).all())


def test_licencia_medica_registrada_avisa_que_rige_de_inmediato(ctx):
    db, client, ids, _ = ctx
    r = _pedir(client, ids, tipo="licencia_medica", folio_licencia="LIC-0001", motivo=None)
    assert r.status_code == 201, r.text
    c = _correos(db)["super@utem.cl"]
    assert "Licencia médica registrada" in c.asunto and "Rige de inmediato" in c.cuerpo


def test_anular_una_aprobada_avisa_a_la_administracion_menos_a_quien_anula(ctx):
    db, client, ids, _ = ctx
    sid = _pedir(client, ids).json()["id"]
    assert client.post(f"/ausencias/{sid}/aprobar", headers=_h(ids, "super", "superadmin"), json={}).status_code == 200
    db.query(CorreoLog).delete()
    db.query(Notificacion).delete()
    db.commit()
    r = client.post(f"/ausencias/{sid}/anular", headers=_h(ids, "super", "superadmin"), json={"motivo": "ya no corresponde"})
    assert r.status_code == 200, r.text
    correos = _correos(db)
    assert set(correos) == {"admin.nut@utem.cl"}  # el superadmin que anuló no se avisa a sí mismo
    assert correos["admin.nut@utem.cl"].tipo == "ausencia_anulada"
    assert "ya no corresponde" not in correos["admin.nut@utem.cl"].cuerpo


def test_anulacion_por_el_dueno_avisa_a_todos_los_resolutores(ctx):
    db, client, ids, _ = ctx
    sid = _pedir(client, ids).json()["id"]
    client.post(f"/ausencias/{sid}/aprobar", headers=_h(ids, "super", "superadmin"), json={})
    db.query(CorreoLog).delete()
    db.commit()
    r = client.post(f"/ausencias/{sid}/anular", headers=_h(ids, "pro_nut", "profesional"), json={"motivo": "cambio de planes"})
    assert r.status_code == 200, r.text
    assert set(_correos(db)) == {"super@utem.cl", "admin.nut@utem.cl"}
    assert "anuló" in _correos(db)["super@utem.cl"].cuerpo


def test_si_el_correo_falla_la_solicitud_igual_queda_registrada(ctx, monkeypatch):
    db, client, ids, _ = ctx
    monkeypatch.setattr("app.routers.correos._enviar_smtp", lambda *a: (False, "SMTP caído"))
    r = _pedir(client, ids)
    assert r.status_code == 201
    assert all(c.error_envio == "SMTP caído" for c in db.query(CorreoLog).all())
    assert db.query(Notificacion).count() == 2  # el aviso en pantalla no depende del correo


def test_rechazar_o_retirar_no_generan_avisos_a_la_administracion(ctx):
    db, client, ids, _ = ctx
    sid = _pedir(client, ids).json()["id"]
    db.query(CorreoLog).delete()
    db.commit()
    assert client.post(f"/ausencias/{sid}/retirar", headers=_h(ids, "pro_nut", "profesional")).status_code == 200
    assert db.query(CorreoLog).count() == 0
