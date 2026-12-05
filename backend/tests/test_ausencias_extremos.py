"""
Casos extremos del módulo de ausencias: abuso de rangos, personas sin sentido para una falta,
licencias que caen sobre otras ausencias, idempotencia y dobles envíos. Cada caso nace de preguntarse
«¿qué rompería esto en producción?», no de confirmar el camino feliz.
"""
import time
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
from app.models.ausencia import SolicitudAusencia
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.rbac.admin_access import normalizar_especialidad
from app.routers import ausencias
from app.security import create_access_token

HOY = date(2026, 3, 2)  # lunes


def _usuario(db, correo, rol):
    u = Usuario(correo=correo, nombre=correo.split("@")[0], password="hash", rol=rol, activo=True)
    db.add(u)
    db.flush()
    return u


@pytest.fixture()
def ctx(monkeypatch):
    monkeypatch.setattr(ausencias, "_hoy", lambda: HOY)
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    ids = {"super": _usuario(db, "super@utem.cl", "superadmin").id}
    adm = _usuario(db, "admin@utem.cl", "admin")
    acc = AccesoAdministrativo(usuario_id=adm.id, perfil="administrador_especialidad", tipo_alcance="especialidades")
    db.add(acc)
    db.flush()
    db.add(AccesoAdminEspecialidad(acceso_admin_id=acc.id, especialidad="Nutrición",
                                   especialidad_normalizada=normalizar_especialidad("Nutrición").normalizada))
    db.add(AccesoAdminPermiso(acceso_admin_id=acc.id, permiso="ausencias.resolver"))
    ids["admin"] = adm.id
    pu = _usuario(db, "pro@utem.cl", "profesional")
    db.add(Profesional(nombre="Pro", especialidad="Nutrición", iniciales="PR", estado="activo", usuario_id=pu.id))
    ids["pro"] = pu.id
    ids["est"] = _usuario(db, "est@utem.cl", "estudiante").id
    ids["sec"] = _usuario(db, "sec@utem.cl", "admin").id  # personal sin ficha de profesional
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


def pedir(client, ids, **cuerpo):
    base = {"tipo": "feriado_legal", "desde": "2026-03-09", "hasta": "2026-03-13"}
    base.update(cuerpo)
    return client.post("/ausencias", headers=h(ids, "pro", "profesional"), json=base)


# ── Rangos abusivos ───────────────────────────────────────────────────────

@pytest.mark.parametrize("desde,hasta", [
    ("2026-01-01", "9999-12-31"),   # sobrecarga de CPU y OverflowError
    ("0001-01-01", "2026-03-09"),
    ("2026-03-09", "2030-03-09"),   # 4 años
])
def test_un_rango_absurdo_se_rechaza_rapido_y_sin_error_500(ctx, desde, hasta):
    _, client, ids = ctx
    t0 = time.time()
    r = pedir(client, ids, desde=desde, hasta=hasta)
    assert r.status_code == 422, r.text
    assert time.time() - t0 < 1.0, "no debe recorrer día por día un rango enorme"


@pytest.mark.parametrize("tipo", ["feriado_legal", "permiso_administrativo", "otro_permiso"])
def test_el_mismo_limite_aplica_a_todos_los_tipos_y_a_la_licencia(ctx, tipo):
    _, client, ids = ctx
    if tipo == "otro_permiso":
        r = pedir(client, ids, tipo="licencia_medica", desde="2026-03-09", hasta="2030-03-09", folio_licencia="LM-123456")
    else:
        r = pedir(client, ids, tipo=tipo, desde="2026-03-09", hasta="2030-03-09")
    assert r.status_code == 422


def test_el_limite_es_exactamente_366_dias(ctx):
    _, client, ids = ctx
    assert pedir(client, ids, desde="2026-03-09", hasta="2027-03-09").status_code == 201   # 366 días, ambos extremos
    assert pedir(client, ids, tipo="permiso_sin_goce", desde="2028-03-09", hasta="2029-03-10").status_code == 422  # 367 días


def test_falta_con_rango_gigante_tambien_se_limita(ctx):
    _, client, ids = ctx
    t0 = time.time()
    r = client.post("/ausencias/faltas", headers=h(ids, "super", "superadmin"),
                    json={"usuario_id": ids["pro"], "desde": "2026-03-09", "hasta": "9999-12-31"})
    assert r.status_code == 422 and time.time() - t0 < 1.0


# ── A quién se le puede registrar una falta ───────────────────────────────

def test_no_se_registra_una_falta_a_un_estudiante(ctx):
    db, client, ids = ctx
    r = client.post("/ausencias/faltas", headers=h(ids, "super", "superadmin"),
                    json={"usuario_id": ids["est"], "desde": "2026-03-09", "hasta": "2026-03-09"})
    assert r.status_code in (404, 422), r.text
    assert db.query(SolicitudAusencia).count() == 0


def test_no_se_registra_una_falta_a_una_cuenta_inexistente(ctx):
    _, client, ids = ctx
    r = client.post("/ausencias/faltas", headers=h(ids, "super", "superadmin"),
                    json={"usuario_id": 987654, "desde": "2026-03-09", "hasta": "2026-03-09"})
    assert r.status_code == 404


# ── Licencia sobre otras ausencias ────────────────────────────────────────

def test_una_licencia_no_puede_bloquearse_por_unas_vacaciones_solo_pendientes(ctx):
    """Enfermarse durante unas vacaciones aún no resueltas: la licencia manda, no se puede rechazar por solape."""
    db, client, ids = ctx
    assert pedir(client, ids).status_code == 201  # vacaciones pendientes 9-13 marzo
    r = client.post("/ausencias", headers=h(ids, "pro", "profesional"), json={
        "tipo": "licencia_medica", "desde": "2026-03-10", "hasta": "2026-03-11", "folio_licencia": "LM-445566"})
    assert r.status_code == 201, r.text
    assert r.json()["estado"] == "aprobada"
    assert any("vacaciones" in a.lower() or "solapa" in a.lower() or "traslap" in a.lower() for a in r.json()["advertencias"])


def test_una_licencia_sobre_vacaciones_ya_aprobadas_se_registra_y_avisa_el_conflicto(ctx):
    db, client, ids = ctx
    sid = pedir(client, ids).json()["id"]
    assert client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin", "admin"), json={}).status_code == 200
    r = client.post("/ausencias", headers=h(ids, "pro", "profesional"), json={
        "tipo": "licencia_medica", "desde": "2026-03-10", "hasta": "2026-03-10", "folio_licencia": "LM-778899"})
    assert r.status_code == 201, r.text
    assert any("vacaciones" in a.lower() or "solapa" in a.lower() or "traslap" in a.lower() for a in r.json()["advertencias"])


def test_dos_vacaciones_que_se_solapan_siguen_rechazandose(ctx):
    _, client, ids = ctx
    assert pedir(client, ids).status_code == 201
    assert pedir(client, ids, desde="2026-03-12", hasta="2026-03-16").status_code == 409


# ── Idempotencia y dobles envíos ──────────────────────────────────────────

def test_aprobar_dos_veces_no_duplica_nada_ni_pisa_al_primer_resolutor(ctx):
    db, client, ids = ctx
    sid = pedir(client, ids).json()["id"]
    assert client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin", "admin"), json={}).status_code == 200
    segunda = client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "super", "superadmin"), json={})
    assert segunda.status_code == 409
    db.expire_all()
    assert db.get(SolicitudAusencia, sid).resuelto_por_id == ids["admin"]


def test_rechazar_y_luego_aprobar_no_resucita_la_solicitud(ctx):
    db, client, ids = ctx
    sid = pedir(client, ids).json()["id"]
    client.post(f"/ausencias/{sid}/rechazar", headers=h(ids, "admin", "admin"), json={"motivo": "Cierre de semestre"})
    assert client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin", "admin"), json={}).status_code == 409
    assert db.get(SolicitudAusencia, sid).estado == "rechazada"


def test_anular_dos_veces_y_anular_algo_no_aprobado(ctx):
    _, client, ids = ctx
    sid = pedir(client, ids).json()["id"]
    pro = h(ids, "pro", "profesional")
    assert client.post(f"/ausencias/{sid}/anular", headers=pro, json={"motivo": "Cambio de planes"}).status_code == 409  # pendiente
    client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "admin", "admin"), json={})
    assert client.post(f"/ausencias/{sid}/anular", headers=pro, json={"motivo": "Cambio de planes"}).status_code == 200
    assert client.post(f"/ausencias/{sid}/anular", headers=pro, json={"motivo": "Otra vez por error"}).status_code == 409


def test_ids_inexistentes_y_con_formato_invalido(ctx):
    _, client, ids = ctx
    adm = h(ids, "admin", "admin")
    assert client.post("/ausencias/999999/aprobar", headers=adm, json={}).status_code == 404
    assert client.post("/ausencias/abc/aprobar", headers=adm, json={}).status_code == 422
    assert client.post("/ausencias/-1/aprobar", headers=adm, json={}).status_code == 404


# ── Entradas hostiles en los textos ───────────────────────────────────────

@pytest.mark.parametrize("texto", ["<script>alert(1)</script>", "'; DROP TABLE solicitud_ausencia;--", "\x00\x01", "😀" * 100, "a" * 501])
def test_textos_hostiles_no_rompen_ni_se_ejecutan(ctx, texto):
    db, client, ids = ctx
    r = pedir(client, ids, motivo=texto)
    assert r.status_code in (201, 422)  # nunca 500
    db.query(SolicitudAusencia).count()  # la tabla sigue ahí


def test_el_cuerpo_con_tipos_equivocados_responde_422_no_500(ctx):
    _, client, ids = ctx
    for cuerpo in ({"tipo": 5, "desde": "2026-03-09", "hasta": "2026-03-10"},
                   {"tipo": "feriado_legal", "desde": "no-fecha", "hasta": "2026-03-10"},
                   {"tipo": "feriado_legal", "desde": "2026-02-30", "hasta": "2026-03-10"},
                   {"tipo": "feriado_legal", "desde": None, "hasta": "2026-03-10"}, {}):
        assert client.post("/ausencias", headers=h(ids, "pro", "profesional"), json=cuerpo).status_code == 422, cuerpo


def test_ano_bisiesto_29_de_febrero(ctx):
    _, client, ids = ctx
    assert pedir(client, ids, desde="2028-02-29", hasta="2028-03-03").status_code == 201   # 2028 es bisiesto
    assert pedir(client, ids, desde="2027-02-29", hasta="2027-03-03").status_code == 422   # 2027 no lo es


def test_fin_de_semana_completo_no_cuenta_dias_habiles(ctx):
    _, client, ids = ctx
    r = pedir(client, ids, desde="2026-03-07", hasta="2026-03-08")  # sábado y domingo
    assert r.status_code == 422 or r.json()["dias"] == 0


# ── Concurrencia (lo verificable sin un PostgreSQL real) ─────────────────

def test_las_transiciones_de_estado_piden_la_fila_con_for_update_en_postgresql():
    """Dos resolutores simultáneos: el segundo debe esperar al primero. Se comprueba el SQL que se emitiría."""
    from sqlalchemy.dialects import postgresql
    db = sessionmaker(bind=create_engine("sqlite://"))()
    sql_bloqueada = str(ausencias._consulta_solicitud(db, 1, True).statement.compile(dialect=postgresql.dialect()))
    sql_normal = str(ausencias._consulta_solicitud(db, 1, False).statement.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in sql_bloqueada and "FOR UPDATE" not in sql_normal


def test_cada_endpoint_que_cambia_el_estado_usa_el_bloqueo():
    import inspect
    for nombre in ("retirar", "anular", "aprobar", "rechazar", "confirmar_licencia", "cancelar_citas"):
        assert "bloquear=True" in inspect.getsource(getattr(ausencias, nombre)), nombre
    for nombre in ("solicitar", "registrar_falta"):
        assert "_bloquear_persona" in inspect.getsource(getattr(ausencias, nombre)), nombre
