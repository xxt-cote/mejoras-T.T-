"""Ausencias del personal: solicitud, resolución con alcance, anulación y trazabilidad."""
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models.auditoria import Auditoria
from app.models.ausencia import FeriadoNacional, FichaLaboral, SolicitudAusencia
from app.models.acceso_administrativo import AccesoAdministrativo, AccesoAdminEspecialidad, AccesoAdminPermiso
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.rbac.admin_access import (
    PerfilAccesoAdmin, normalizar_especialidad, permisos_permitidos_para_perfil, validar_permisos_para_perfil,
)
from app.rbac.permissions import Permission, has_permission
from app.routers import ausencias
from app.security import create_access_token

HOY = date(2026, 3, 2)  # lunes


def _usuario(db, correo, rol):
    u = Usuario(correo=correo, nombre=correo.split("@")[0], password="hash", rol=rol, activo=True)
    db.add(u)
    db.flush()
    return u


def _admin(db, correo, *, perfil, especialidades=(), permisos=()):
    u = _usuario(db, correo, "admin")
    institucional = perfil in ("administrador_general", "secretaria_general")
    a = AccesoAdministrativo(usuario_id=u.id, perfil=perfil,
                             tipo_alcance="institucional" if institucional else "especialidades")
    db.add(a)
    db.flush()
    for e in especialidades:
        db.add(AccesoAdminEspecialidad(acceso_admin_id=a.id, especialidad=e,
                                       especialidad_normalizada=normalizar_especialidad(e).normalizada))
    for p in permisos:
        db.add(AccesoAdminPermiso(acceso_admin_id=a.id, permiso=p))
    db.flush()
    return u


@pytest.fixture()
def ctx(monkeypatch):
    monkeypatch.setattr(ausencias, "_hoy", lambda: HOY)
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    ids = {}
    ids["super"] = _usuario(db, "super@utem.cl", "superadmin").id
    ids["admin_nut"] = _admin(db, "admin.nut@utem.cl", perfil="administrador_especialidad",
                              especialidades=["Nutrición"], permisos=["ausencias.resolver"]).id
    ids["admin_sin"] = _admin(db, "admin.sin@utem.cl", perfil="administrador_general").id
    ids["admin_kine"] = _admin(db, "admin.kine@utem.cl", perfil="administrador_especialidad",
                               especialidades=["Kinesiología"], permisos=["ausencias.resolver"]).id
    ids["est"] = _usuario(db, "est@utem.cl", "estudiante").id
    for clave, esp in (("pro_nut", "Nutrición"), ("pro_kine", "Kinesiología")):
        u = _usuario(db, f"{clave}@utem.cl", "profesional")
        db.add(Profesional(nombre=clave, especialidad=esp, usuario_id=u.id))
        ids[clave] = u.id
    db.add(FeriadoNacional(fecha=date(2026, 3, 11), nombre="Feriado de prueba"))
    db.commit()
    app = FastAPI()
    app.include_router(ausencias.router)
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as client:
        yield db, client, ids
    db.close()
    engine.dispose()


def h(ids, clave, rol):
    return {"Authorization": "Bearer " + create_access_token({"id": ids[clave], "rol": rol})}


def pedir(client, ids, **extra):
    cuerpo = {"tipo": "feriado_legal", "desde": "2026-03-09", "hasta": "2026-03-13"}
    cuerpo.update(extra)
    return client.post("/ausencias", headers=h(ids, "pro_nut", "profesional"), json=cuerpo)


# ── Solicitud ─────────────────────────────────────────────────────────────

def test_sin_regimen_se_registra_cuenta_dias_y_avisa(ctx):
    _, client, ids = ctx
    r = pedir(client, ids)
    assert r.status_code == 201
    j = r.json()
    assert j["estado"] == "pendiente" and j["regimen_aplicado"] is None
    assert j["dias"] == 4  # 5 días hábiles menos el feriado del miércoles 11
    assert any("régimen laboral" in a for a in j["advertencias"])


def test_regimen_definido_aplica_el_limite_legal(ctx):
    db, client, ids = ctx
    db.add(FichaLaboral(usuario_id=ids["pro_nut"], regimen="estatuto_administrativo"))
    db.commit()
    r = pedir(client, ids, tipo="permiso_administrativo", desde="2026-03-16", hasta="2026-03-24")
    assert r.status_code == 422
    assert r.json()["detail"]["errores"]


def test_honorarios_no_tienen_feriado_legal(ctx):
    db, client, ids = ctx
    db.add(FichaLaboral(usuario_id=ids["pro_nut"], regimen="honorarios"))
    db.commit()
    assert pedir(client, ids).status_code == 422


def test_fechas_invertidas_y_tipo_desconocido(ctx):
    _, client, ids = ctx
    assert pedir(client, ids, desde="2026-03-13", hasta="2026-03-09").status_code == 422
    assert pedir(client, ids, tipo="inventado").status_code == 422


def test_solapamiento_se_rechaza(ctx):
    _, client, ids = ctx
    assert pedir(client, ids).status_code == 201
    assert pedir(client, ids, desde="2026-03-12", hasta="2026-03-16").status_code == 409


def test_estudiante_no_puede_solicitar_y_cuerpo_con_campos_extra_falla(ctx):
    _, client, ids = ctx
    cuerpo = {"tipo": "feriado_legal", "desde": "2026-03-09", "hasta": "2026-03-13"}
    assert client.post("/ausencias", headers=h(ids, "est", "estudiante"), json=cuerpo).status_code == 403
    assert pedir(client, ids, estado="aprobada").status_code == 422
    assert pedir(client, ids, usuario_id=ids["pro_kine"]).status_code == 422


def test_falta_no_la_puede_pedir_el_profesional(ctx):
    _, client, ids = ctx
    assert pedir(client, ids, tipo="falta").status_code == 422


# ── Resolución y alcance ──────────────────────────────────────────────────

def test_admin_con_permiso_y_alcance_aprueba_y_queda_auditado(ctx):
    db, client, ids = ctx
    sid = pedir(client, ids, motivo="Vacaciones con datos privados").json()["id"]
    r = client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin_nut", "admin"), json={})
    assert r.status_code == 200 and r.json()["estado"] == "aprobada"
    ev = db.query(Auditoria).filter(Auditoria.accion == "ausencia.aprobar").one()
    assert ev.entidad_id == sid and ev.usuario_id == ids["admin_nut"]
    assert "privados" not in (ev.detalle or "")


def test_admin_sin_el_permiso_o_fuera_de_alcance_no_resuelve(ctx):
    _, client, ids = ctx
    sid = pedir(client, ids).json()["id"]
    assert client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin_sin", "admin"), json={}).status_code == 403
    assert client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin_kine", "admin"), json={}).status_code == 404
    assert client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "pro_nut", "profesional"), json={}).status_code == 403


def test_superadmin_resuelve_cualquier_solicitud(ctx):
    _, client, ids = ctx
    sid = pedir(client, ids).json()["id"]
    assert client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "super", "superadmin"), json={}).status_code == 200


def test_nadie_resuelve_su_propia_solicitud(ctx):
    db, client, ids = ctx
    s = SolicitudAusencia(usuario_id=ids["admin_nut"], tipo="feriado_legal", desde=date(2026, 3, 16),
                          hasta=date(2026, 3, 17), dias=2, estado="pendiente", advertencias=[],
                          creado_por_id=ids["admin_nut"])
    db.add(s)
    db.commit()
    r = client.post(f"/ausencias/{s.id}/aprobar", headers=h(ids, "admin_nut", "admin"), json={})
    assert r.status_code == 403


def test_rechazo_exige_motivo_y_solo_se_resuelve_una_vez(ctx):
    _, client, ids = ctx
    sid = pedir(client, ids).json()["id"]
    adm = h(ids, "admin_nut", "admin")
    assert client.post(f"/ausencias/{sid}/rechazar", headers=adm, json={}).status_code == 422
    assert client.post(f"/ausencias/{sid}/rechazar", headers=adm, json={"motivo": "ya"}).status_code == 422
    r = client.post(f"/ausencias/{sid}/rechazar", headers=adm, json={"motivo": "Cierre de semestre"})
    assert r.status_code == 200 and r.json()["estado"] == "rechazada"
    assert client.post(f"/ausencias/{sid}/aprobar", headers=adm, json={}).status_code == 409


def test_listado_de_gestion_respeta_el_alcance(ctx):
    _, client, ids = ctx
    pedir(client, ids)
    ver = lambda clave: client.get("/ausencias/gestion", headers=h(ids, clave, "admin")).json()
    assert len(ver("admin_nut")) == 1 and ver("admin_nut")[0]["solicitante"]["especialidad"] == "Nutrición"
    assert ver("admin_kine") == []
    assert client.get("/ausencias/gestion", headers=h(ids, "admin_sin", "admin")).status_code == 403
    assert len(client.get("/ausencias/gestion", headers=h(ids, "super", "superadmin")).json()) == 1


# ── Retirar y anular (nada se borra) ──────────────────────────────────────

def test_retirar_solo_el_dueno_y_solo_pendiente(ctx):
    _, client, ids = ctx
    sid = pedir(client, ids).json()["id"]
    assert client.post(f"/ausencias/{sid}/retirar", headers=h(ids, "pro_kine", "profesional")).status_code == 404
    assert client.post(f"/ausencias/{sid}/retirar", headers=h(ids, "pro_nut", "profesional")).json()["estado"] == "retirada"
    assert client.post(f"/ausencias/{sid}/retirar", headers=h(ids, "pro_nut", "profesional")).status_code == 409


def test_anular_antes_de_comenzar_lo_hace_el_dueno_con_motivo(ctx):
    db, client, ids = ctx
    sid = pedir(client, ids, desde="2026-03-16", hasta="2026-03-18").json()["id"]
    client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "super", "superadmin"), json={})
    pro = h(ids, "pro_nut", "profesional")
    assert client.post(f"/ausencias/{sid}/anular", headers=pro, json={}).status_code == 422
    r = client.post(f"/ausencias/{sid}/anular", headers=pro, json={"motivo": "Cambio de planes"})
    assert r.status_code == 200 and r.json()["estado"] == "anulada"
    assert db.get(SolicitudAusencia, sid).anulado_por_id == ids["pro_nut"]


def test_ausencia_ya_iniciada_solo_la_anula_quien_resuelve(ctx):
    db, client, ids = ctx
    s = SolicitudAusencia(usuario_id=ids["pro_nut"], tipo="feriado_legal", desde=date(2026, 3, 2),
                          hasta=date(2026, 3, 6), dias=5, estado="aprobada", advertencias=[],
                          creado_por_id=ids["pro_nut"])
    db.add(s)
    db.commit()
    assert client.post(f"/ausencias/{s.id}/anular", headers=h(ids, "pro_nut", "profesional"),
                       json={"motivo": "Me arrepentí"}).status_code == 409
    assert client.post(f"/ausencias/{s.id}/anular", headers=h(ids, "admin_nut", "admin"),
                       json={"motivo": "Reintegro anticipado"}).status_code == 200


def test_no_existe_ninguna_ruta_para_borrar_solicitudes():
    rutas = {(m, r.path) for r in ausencias.router.routes for m in r.methods}
    assert not [x for x in rutas if x[0] == "DELETE" and "{solicitud_id}" in x[1]]
    assert ("DELETE", "/ausencias/feriados/{feriado_id}") in rutas  # calendario: dato de configuración


# ── Licencia médica y faltas ──────────────────────────────────────────────

def test_licencia_medica_rige_de_inmediato_y_se_confirma_despues(ctx):
    _, client, ids = ctx
    pro = h(ids, "pro_nut", "profesional")
    base = {"tipo": "licencia_medica", "desde": "2026-03-02", "hasta": "2026-03-06"}
    assert client.post("/ausencias", headers=pro, json=base).status_code == 422  # falta el folio
    con_motivo = client.post("/ausencias", headers=pro, json={**base, "folio_licencia": "LM-123456", "motivo": "Diagnóstico X"})
    assert con_motivo.status_code == 422 and "diagnóstico" in con_motivo.json()["detail"]  # nunca se guarda
    r = client.post("/ausencias", headers=pro, json={**base, "folio_licencia": "LM-123456"})
    assert r.status_code == 201 and r.json()["estado"] == "aprobada" and r.json()["dias"] == 5
    sid = r.json()["id"]
    adm = h(ids, "admin_nut", "admin")
    assert client.post(f"/ausencias/{sid}/confirmar", headers=adm).json()["confirmada"] is True
    assert client.post(f"/ausencias/{sid}/confirmar", headers=adm).status_code == 409


def test_falta_la_registra_quien_resuelve_dentro_de_su_alcance(ctx):
    _, client, ids = ctx
    cuerpo = {"usuario_id": ids["pro_nut"], "desde": "2026-03-03", "hasta": "2026-03-03", "motivo": "No se presentó"}
    r = client.post("/ausencias/faltas", headers=h(ids, "admin_nut", "admin"), json=cuerpo)
    assert r.status_code == 201 and r.json()["estado"] == "aprobada" and r.json()["tipo"] == "falta"
    assert client.post("/ausencias/faltas", headers=h(ids, "admin_kine", "admin"),
                       json={**cuerpo, "desde": "2026-03-04", "hasta": "2026-03-04"}).status_code == 404
    assert client.post("/ausencias/faltas", headers=h(ids, "admin_nut", "admin"),
                       json={**cuerpo, "usuario_id": ids["admin_nut"]}).status_code == 403


# ── Ficha laboral y calendario ────────────────────────────────────────────

def test_ficha_laboral_solo_superadmin(ctx):
    db, client, ids = ctx
    url = f"/ausencias/ficha/{ids['pro_nut']}"
    assert client.get(url, headers=h(ids, "admin_nut", "admin")).status_code == 403
    assert client.put(url, headers=h(ids, "admin_nut", "admin"), json={"regimen": "honorarios"}).status_code == 403
    sup = h(ids, "super", "superadmin")
    assert client.put(url, headers=sup, json={"regimen": "inventado"}).status_code == 422
    r = client.put(url, headers=sup, json={"regimen": "estatuto_administrativo", "fecha_ingreso": "2015-04-01"})
    assert r.status_code == 200 and r.json()["regimen"] == "estatuto_administrativo"
    assert client.get(url, headers=sup).json()["fecha_ingreso"] == "2015-04-01"
    assert db.query(Auditoria).filter(Auditoria.accion == "ausencia.ficha_laboral").count() == 1


def test_calendario_de_feriados_solo_superadmin_y_sin_duplicados(ctx):
    _, client, ids = ctx
    cuerpo = {"fecha": "2026-05-21", "nombre": "Día de las Glorias Navales"}
    assert client.post("/ausencias/feriados", headers=h(ids, "admin_nut", "admin"), json=cuerpo).status_code == 403
    sup = h(ids, "super", "superadmin")
    creado = client.post("/ausencias/feriados", headers=sup, json=cuerpo)
    assert creado.status_code == 201
    assert client.post("/ausencias/feriados", headers=sup, json=cuerpo).status_code == 409
    assert len(client.get("/ausencias/feriados?anio=2026", headers=sup).json()) == 2
    assert client.delete(f"/ausencias/feriados/{creado.json()['id']}", headers=sup).status_code == 200


def test_aviso_cuando_no_hay_calendario_del_anio(ctx):
    _, client, ids = ctx
    r = pedir(client, ids, desde="2027-03-01", hasta="2027-03-05")
    assert any("No hay feriados cargados para 2027" in a for a in r.json()["advertencias"])


# ── Catálogo de permisos ──────────────────────────────────────────────────

def test_resolver_ausencias_solo_para_administradores_no_secretarias():
    assert has_permission("superadmin", Permission.AUSENCIAS_RESOLVER)
    assert not has_permission("admin", Permission.AUSENCIAS_RESOLVER)  # exige asignación explícita
    assert has_permission("profesional", Permission.AUSENCIAS_SOLICITAR_PROPIAS)
    assert not has_permission("estudiante", Permission.AUSENCIAS_SOLICITAR_PROPIAS)
    assert Permission.AUSENCIAS_RESOLVER in permisos_permitidos_para_perfil(PerfilAccesoAdmin.ADMINISTRADOR_GENERAL)
    for perfil in (PerfilAccesoAdmin.SECRETARIA_GENERAL, PerfilAccesoAdmin.SECRETARIA_ESPECIALIDAD):
        assert Permission.AUSENCIAS_RESOLVER not in permisos_permitidos_para_perfil(perfil)
        with pytest.raises(ValueError):
            validar_permisos_para_perfil(perfil=perfil, permisos=[Permission.AUSENCIAS_RESOLVER])
