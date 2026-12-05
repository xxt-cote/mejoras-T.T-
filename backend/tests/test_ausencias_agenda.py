"""Ausencias y agenda: bloqueo de horas, citas afectadas y avisos por correo en segundo plano."""
from datetime import date, timedelta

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
from app.models.ausencia import SolicitudAusencia
from app.models.cita import Cita
from app.models.correo_log import CorreoLog
from app.models.notificacion import Notificacion
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.rbac.admin_access import normalizar_especialidad
from app.routers import ausencias, correos
from app.security import create_access_token
from app.services.agenda_disponibilidad_service import (
    evaluar_disponibilidad_slot, listar_disponibilidad_rango, listar_horas_disponibles,
)
from tests.agenda_fixtures import aprobar_jornada


def _lunes_futuro(semanas=2) -> date:
    d = date.today() + timedelta(weeks=semanas)
    return d - timedelta(days=d.weekday())


LUNES = _lunes_futuro()
MARTES = LUNES + timedelta(days=1)


def _usuario(db, correo, rol):
    u = Usuario(correo=correo, nombre=correo.split("@")[0], password="hash", rol=rol, activo=True)
    db.add(u)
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
    adm = _usuario(db, "admin.nut@utem.cl", "admin")
    acc = AccesoAdministrativo(usuario_id=adm.id, perfil="administrador_especialidad", tipo_alcance="especialidades")
    db.add(acc)
    db.flush()
    db.add(AccesoAdminEspecialidad(acceso_admin_id=acc.id, especialidad="Nutrición",
                                   especialidad_normalizada=normalizar_especialidad("Nutrición").normalizada))
    db.add(AccesoAdminPermiso(acceso_admin_id=acc.id, permiso="ausencias.resolver"))
    ids["admin"] = adm.id
    kine = _usuario(db, "admin.kine@utem.cl", "admin")
    acc2 = AccesoAdministrativo(usuario_id=kine.id, perfil="administrador_especialidad", tipo_alcance="especialidades")
    db.add(acc2)
    db.flush()
    db.add(AccesoAdminEspecialidad(acceso_admin_id=acc2.id, especialidad="Kinesiología",
                                   especialidad_normalizada=normalizar_especialidad("Kinesiología").normalizada))
    db.add(AccesoAdminPermiso(acceso_admin_id=acc2.id, permiso="ausencias.resolver"))
    ids["admin_kine"] = kine.id
    pro_u = _usuario(db, "pro@utem.cl", "profesional")
    prof = Profesional(nombre="Pro Nutri", especialidad="Nutrición", iniciales="PN", estado="activo",
                       horario_inicio="09:00", horario_fin="13:00", duracion_min=30, usuario_id=pro_u.id)
    db.add(prof)
    db.flush()
    aprobar_jornada(db, prof)
    ids["pro"], ids["prof_id"] = pro_u.id, prof.id
    est = _usuario(db, "estudiante@utem.cl", "estudiante")
    est.rut = "11.111.111-1"
    ids["est"] = est.id
    db.commit()
    app = FastAPI()
    app.include_router(ausencias.router)
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as client:
        yield db, client, ids, enviados
    db.close()
    engine.dispose()


def h(ids, clave, rol):
    return {"Authorization": "Bearer " + create_access_token({"id": ids[clave], "rol": rol})}


def _cita(db, ids, fecha, hora="10:00"):
    c = Cita(estudiante_id=ids["est"], profesional_id=ids["prof_id"], fecha=fecha.isoformat(), hora=hora,
             estado="pendiente")
    db.add(c)
    db.commit()
    return c


def _pedir(client, ids, desde=LUNES, hasta=MARTES, **extra):
    r = client.post("/ausencias", headers=h(ids, "pro", "profesional"),
                    json={"tipo": "feriado_legal", "desde": desde.isoformat(), "hasta": hasta.isoformat(), **extra})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _descartar_avisos_de_la_solicitud(db, enviados=None):
    """Pedir una ausencia ya avisa a la administración; estas pruebas miran solo los correos de la aprobación."""
    db.query(CorreoLog).delete()
    db.commit()
    if enviados is not None:
        enviados.clear()


def _slot(db, ids, fecha=LUNES, hora="09:00"):
    return evaluar_disponibilidad_slot(db, profesional_id=ids["prof_id"], fecha=fecha.isoformat(), hora=hora)


# ── La agenda respeta solo las ausencias aprobadas ────────────────────────

def test_solo_la_ausencia_aprobada_bloquea_la_agenda(ctx):
    db, client, ids, _ = ctx
    assert _slot(db, ids).disponible
    sid = _pedir(client, ids)
    assert _slot(db, ids).disponible, "una solicitud pendiente no bloquea"
    client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin", "admin"), json={})
    r = _slot(db, ids)
    assert not r.disponible and r.motivo == "profesional_ausente" and not r.overridable_con_sobrecupo
    assert _slot(db, ids, MARTES).motivo == "profesional_ausente"
    assert _slot(db, ids, MARTES + timedelta(days=1)).disponible, "el día siguiente al término sí atiende"
    client.post(f"/ausencias/{sid}/anular", headers=h(ids, "admin", "admin"), json={"motivo": "Reintegro anticipado"})
    assert _slot(db, ids).disponible, "al anular, la agenda se reabre"


def test_rechazada_o_retirada_no_bloquean(ctx):
    db, client, ids, _ = ctx
    sid = _pedir(client, ids)
    client.post(f"/ausencias/{sid}/rechazar", headers=h(ids, "admin", "admin"), json={"motivo": "Cierre de semestre"})
    assert _slot(db, ids).disponible


def test_horas_y_rango_tambien_se_bloquean(ctx):
    db, client, ids, _ = ctx
    sid = _pedir(client, ids)
    client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin", "admin"), json={})
    horas, mensaje = listar_horas_disponibles(db, profesional_id=ids["prof_id"], fecha=LUNES.isoformat(), ventana_dias=60)
    assert horas == [] and "no atiende" in mensaje
    rango = listar_disponibilidad_rango(db, profesional_id=ids["prof_id"], fecha_inicio=LUNES.isoformat(),
                                        fecha_fin=(MARTES + timedelta(days=1)).isoformat())
    por_dia = {d["fecha"]: {s["motivo"] for s in d["slots"]} for d in rango["dias"]}
    assert por_dia[LUNES.isoformat()] == {"profesional_ausente"} == por_dia[MARTES.isoformat()]
    assert "profesional_ausente" not in por_dia[(MARTES + timedelta(days=1)).isoformat()]


def test_licencia_y_falta_bloquean_de_inmediato(ctx):
    db, client, ids, _ = ctx
    r = client.post("/ausencias", headers=h(ids, "pro", "profesional"), json={
        "tipo": "licencia_medica", "desde": LUNES.isoformat(), "hasta": LUNES.isoformat(), "folio_licencia": "LM-998877"})
    assert r.status_code == 201 and _slot(db, ids).motivo == "profesional_ausente"
    assert _slot(db, ids, MARTES).disponible
    client.post("/ausencias/faltas", headers=h(ids, "admin", "admin"),
                json={"usuario_id": ids["pro"], "desde": MARTES.isoformat(), "hasta": MARTES.isoformat()})
    assert _slot(db, ids, MARTES).motivo == "profesional_ausente"


# ── Citas afectadas ───────────────────────────────────────────────────────

def test_aprobar_con_citas_pendientes_exige_decidir_y_no_cambia_nada(ctx):
    db, client, ids, enviados = ctx
    cita = _cita(db, ids, LUNES)
    sid = _pedir(client, ids)
    _descartar_avisos_de_la_solicitud(db, enviados)
    r = client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin", "admin"), json={})
    assert r.status_code == 409
    detalle = r.json()["detail"]
    assert detalle["codigo"] == "citas_afectadas" and detalle["citas"][0]["cita_id"] == cita.id
    db.expire_all()
    assert db.get(SolicitudAusencia, sid).estado == "pendiente" and db.get(Cita, cita.id).estado == "pendiente"
    assert enviados == []


def test_aprobar_y_cancelar_avisa_al_estudiante_sin_revelar_el_tipo(ctx):
    db, client, ids, enviados = ctx
    cita = _cita(db, ids, LUNES)
    sid = _pedir(client, ids, motivo="Vacaciones familiares")
    _descartar_avisos_de_la_solicitud(db, enviados)
    r = client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin", "admin"), json={"citas_afectadas": "cancelar"})
    assert r.status_code == 200 and r.json()["citas_canceladas"] == 1
    db.expire_all()
    assert db.get(Cita, cita.id).estado == "cancelada" and db.get(Cita, cita.id).cancelada_por_admin
    nota = db.query(Notificacion).filter(Notificacion.usuario_id == ids["est"]).one()
    log = db.query(CorreoLog).one()
    assert log.enviado is True and log.destinatario == "estudiante@utem.cl"  # enviado en segundo plano
    assert enviados and enviados[0][0] == "estudiante@utem.cl"
    for texto in (nota.mensaje, log.cuerpo, log.asunto, db.get(Cita, cita.id).motivo_cancelacion):
        assert not any(p in texto.lower() for p in ("vacaci", "licencia", "feriado", "permiso", "médic"))
    assert db.query(Auditoria).filter(Auditoria.accion == "Canceló cita").count() == 1


def test_aprobar_y_mantener_deja_las_citas_y_la_agenda_bloqueada(ctx):
    db, client, ids, enviados = ctx
    cita = _cita(db, ids, LUNES)
    sid = _pedir(client, ids)
    _descartar_avisos_de_la_solicitud(db, enviados)
    r = client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin", "admin"), json={"citas_afectadas": "mantener"})
    assert r.status_code == 200 and r.json()["citas_pendientes_sin_cancelar"] == 1
    db.expire_all()
    assert db.get(Cita, cita.id).estado == "pendiente" and enviados == []
    assert client.get(f"/ausencias/{sid}/citas-afectadas", headers=h(ids, "admin", "admin")).json()["citas"]
    assert client.post(f"/ausencias/{sid}/cancelar-citas", headers=h(ids, "admin", "admin")).json() == {"citas_canceladas": 1}
    db.expire_all()
    assert db.get(Cita, cita.id).estado == "cancelada"


def test_licencia_informa_citas_afectadas_y_quien_resuelve_las_cancela(ctx):
    db, client, ids, _ = ctx
    _cita(db, ids, LUNES)
    r = client.post("/ausencias", headers=h(ids, "pro", "profesional"), json={
        "tipo": "licencia_medica", "desde": LUNES.isoformat(), "hasta": LUNES.isoformat(), "folio_licencia": "LM-445566"})
    assert r.json()["citas_afectadas"] == 1
    sid = r.json()["id"]
    assert client.post(f"/ausencias/{sid}/cancelar-citas", headers=h(ids, "admin_kine", "admin")).status_code == 404
    assert client.post(f"/ausencias/{sid}/cancelar-citas", headers=h(ids, "pro", "profesional")).status_code == 403
    assert client.post(f"/ausencias/{sid}/cancelar-citas", headers=h(ids, "admin", "admin")).json()["citas_canceladas"] == 1


def test_un_fallo_de_smtp_no_revierte_la_aprobacion(ctx, monkeypatch):
    db, client, ids, _ = ctx
    monkeypatch.setattr(correos, "_enviar_smtp", lambda d, a, c: (False, "SMTP caído"))
    cita = _cita(db, ids, LUNES)
    sid = _pedir(client, ids)
    _descartar_avisos_de_la_solicitud(db)
    r = client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin", "admin"), json={"citas_afectadas": "cancelar"})
    assert r.status_code == 200
    db.expire_all()
    assert db.get(SolicitudAusencia, sid).estado == "aprobada" and db.get(Cita, cita.id).estado == "cancelada"
    log = db.query(CorreoLog).one()
    assert log.enviado is False and log.error_envio == "SMTP caído"


def test_citas_de_otras_fechas_o_estados_no_se_tocan(ctx):
    db, client, ids, _ = ctx
    fuera = _cita(db, ids, MARTES + timedelta(days=2))
    ya_cancelada = _cita(db, ids, LUNES, "11:00")
    ya_cancelada.estado = "cancelada"
    db.commit()
    sid = _pedir(client, ids)
    assert client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin", "admin"), json={}).status_code == 200
    db.expire_all()
    assert db.get(Cita, fuera.id).estado == "pendiente"
