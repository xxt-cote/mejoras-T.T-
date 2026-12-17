"""
Quién puede recetar. Dos riesgos, ambos legales y no solo técnicos:

1. La regla por especialidad buscaba fragmentos EN CUALQUIER PARTE del texto libre: «Paramédico» contiene
   «medico»; «Higienista Dental», «Asistente Dental», «Secretaría Dental», «Administrativo Médico»,
   «Estudiante en práctica – Medicina» y «Medicina Alternativa» recibían receta y medicamento.
2. Un ADMIN con `profesionales.gestionar` podía crear un profesional con «Medicina General» o cambiarle la
   especialidad, y con eso concederle capacidad de recetar sin pasar por el superadmin.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models.init  # noqa: F401
from app.database import Base, get_db
from app.models.acceso_administrativo import AccesoAdministrativo, AccesoAdminPermiso
from app.models.auditoria import Auditoria
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.routers import admin
from app.security import create_access_token
from app.services.capacidades_por_defecto import capacidades_por_defecto

# Quien emite un documento parte pudiendo anularlo y reemitirlo (ver capacidades_por_defecto).
TODAS = {
    "registrar_medicamento_suministrado",
    "emitir_receta", "anular_receta", "reemitir_receta",
    "emitir_justificativo", "anular_justificativo", "reemitir_justificativo",
}
SOLO_JUSTIFICATIVO = {"emitir_justificativo", "anular_justificativo", "reemitir_justificativo"}


# ── 1. Reglas por especialidad ────────────────────────────────────────────

@pytest.mark.parametrize("especialidad", [
    "Paramédico", "Paramedico", "PARAMÉDICO", "Higienista Dental", "Asistente Dental", "Secretaría Dental",
    "Secretaria Dental", "Administrativo Médico", "Administrativo Medico", "Secretaría Médica",
    "Estudiante en práctica – Medicina", "Estudiante de Medicina", "Interno de Medicina", "Alumno de Odontología",
    "Practicante de Psicología", "Estudiante de Psicología", "Técnico en Enfermería", "Técnico Dental",
    "Técnico en Nutrición", "Auxiliar de Odontología", "Auxiliar de Kinesiología", "Medicina Alternativa",
    "Medicina Complementaria", "Medicina Natural", "Naturista", "Medicina Veterinaria", "Veterinaria",
    "Clínica Dental", "Dental", "Secretaria de Medicina General", "Pseudomedicina", "Medicna General",
    "Enfermería Dental", "Odontología Auxiliar", "", "   ", "\t\n", None,
])
def test_cargos_que_no_prescriben_no_reciben_nada(especialidad):
    assert capacidades_por_defecto(especialidad) == frozenset(), repr(especialidad)


@pytest.mark.parametrize("especialidad", [
    "Medicina General", "medicina general", "  MEDICINA   INTERNA ", "Médico General", "MEDICO", "Medicina Familiar",
    "Medicina del Trabajo", "Médico Cirujano", "Odontología", "odontologia", "Odontología General", "Cirujano Dentista",
    "Otorrinolaringología", "Pediatría", "Psiquiatría", "Psiquiatría Infantil", "Ginecología y Obstetricia",
    "Gastroenterología Adulto", "Oftalmología", "Especialista en Medicina Interna",
    "MEDICINA-GENERAL", "Medicina_General", "Medicina\u200b General",   # separadores y caracteres invisibles
])
def test_las_especialidades_que_prescriben_siguen_recibiendo_todo_lo_de_fabrica(especialidad):
    assert capacidades_por_defecto(especialidad) == TODAS, repr(especialidad)


@pytest.mark.parametrize("especialidad", [
    "Psicología", "Psicología Clínica", "Kinesiología", "Nutrición y Dietética", "Nutrición", "Fonoaudiología",
    "Terapia Ocupacional", "Matrona", "Trabajo Social", "Podología", "Especialista en Psicología",
])
def test_las_que_solo_certifican_siguen_recibiendo_el_justificativo(especialidad):
    assert capacidades_por_defecto(especialidad) == SOLO_JUSTIFICATIVO, repr(especialidad)


def test_un_texto_enorme_no_cuelga_la_regla():
    import time
    t0 = time.time()
    assert capacidades_por_defecto("medicina " * 50_000 + "x" * 100_000) in (TODAS, frozenset())
    assert time.time() - t0 < 1.0


# ── 2. Quién puede asignar una especialidad que prescribe ─────────────────

def _usuario(db, correo, rol):
    u = Usuario(correo=correo, nombre=correo.split("@")[0], password="hash", rol=rol, activo=True)
    db.add(u)
    db.flush()
    return u


def _prof(db, nombre, especialidad):
    u = _usuario(db, f"{nombre}@utem.cl", "profesional")
    p = Profesional(nombre=nombre, especialidad=especialidad, iniciales=nombre[:2].upper(), estado="activo", usuario_id=u.id)
    db.add(p)
    db.flush()
    return p.id


@pytest.fixture()
def ctx():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    ids = {"super": _usuario(db, "super@utem.cl", "superadmin").id}
    adm = _usuario(db, "admin@utem.cl", "admin")
    acc = AccesoAdministrativo(usuario_id=adm.id, perfil="administrador_general", tipo_alcance="institucional")
    db.add(acc)
    db.flush()
    for p in ("profesionales.ver", "profesionales.gestionar"):
        db.add(AccesoAdminPermiso(acceso_admin_id=acc.id, permiso=p))
    ids["admin"] = adm.id
    ids["enf"] = _prof(db, "enfermera", "Enfermería")
    ids["psi"] = _prof(db, "psicologa", "Psicología")
    ids["med"] = _prof(db, "medica", "Medicina General")
    db.commit()
    app = FastAPI()
    app.include_router(admin.router)
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as client:
        yield db, client, ids
    db.close()
    engine.dispose()


def h(ids, clave):
    return {"Authorization": "Bearer " + create_access_token({"id": ids[clave], "rol": "superadmin" if clave == "super" else "admin"})}


def alta(client, ids, quien, especialidad, correo="nuevo@utem.cl"):
    return client.post("/admin/profesionales", headers=h(ids, quien), json={
        "nombre": "Nuevo Profesional", "especialidad": especialidad, "correo": correo, "password": "Segura123!x", "rut": "11.111.111-1"})


def cambiar(client, ids, quien, prof, **datos):
    return client.patch(f"/admin/profesionales/{ids[prof]}", headers=h(ids, quien), json=datos)


@pytest.mark.parametrize("especialidad", ["Medicina General", "  MEDICINA   GENERAL ", "Odontología", "Psiquiatría", "médico general"])
def test_un_admin_no_puede_crear_un_profesional_que_prescribe(ctx, especialidad):
    db, client, ids = ctx
    antes = db.query(Usuario).count()
    r = alta(client, ids, "admin", especialidad)
    assert r.status_code == 403, r.text
    assert "superadmin" in r.json()["detail"].lower()
    assert db.query(Usuario).count() == antes and db.query(Profesional).count() == 3, "no debe quedar nada a medias"


@pytest.mark.parametrize("especialidad", ["Enfermería", "Psicología", "Kinesiología", "Nutrición", "Medicina Alternativa", "Paramédico"])
def test_un_admin_si_puede_crear_los_que_no_prescriben(ctx, especialidad):
    _, client, ids = ctx
    assert alta(client, ids, "admin", especialidad).status_code in (200, 201)


def test_el_superadmin_si_puede_crear_un_profesional_que_prescribe(ctx):
    _, client, ids = ctx
    assert alta(client, ids, "super", "Medicina General").status_code in (200, 201)


def test_un_admin_no_puede_darle_receta_a_otro_cambiandole_la_especialidad(ctx):
    db, client, ids = ctx
    r = cambiar(client, ids, "admin", "enf", especialidad="Medicina General")
    assert r.status_code == 403
    db.expire_all()
    assert db.get(Profesional, ids["enf"]).especialidad == "Enfermería"


@pytest.mark.parametrize("nueva", ["Enfermería", "Psicología", "Medicina Alternativa"])
def test_un_admin_tampoco_puede_quitarle_la_receta_a_quien_la_tiene(ctx, nueva):
    db, client, ids = ctx
    assert cambiar(client, ids, "admin", "med", especialidad=nueva).status_code == 403
    db.expire_all()
    assert db.get(Profesional, ids["med"]).especialidad == "Medicina General"


def test_el_rechazo_es_atomico_no_cambia_ningun_otro_campo(ctx):
    db, client, ids = ctx
    r = cambiar(client, ids, "admin", "enf", nombre="Nombre Cambiado", especialidad="Medicina General")
    assert r.status_code == 403
    db.expire_all()
    assert db.get(Profesional, ids["enf"]).nombre == "enfermera"


@pytest.mark.parametrize("prof,nueva", [
    ("psi", "Kinesiología"),            # ambas solo certifican
    ("med", "Pediatría"),               # ambas prescriben
    ("med", "  medicina   general "),   # misma especialidad con otro formato
    ("enf", "Enfermería Infantil"),     # ninguna otorga nada
])
def test_un_admin_si_puede_cambiar_entre_especialidades_con_la_misma_capacidad_de_prescribir(ctx, prof, nueva):
    db, client, ids = ctx
    assert cambiar(client, ids, "admin", prof, especialidad=nueva).status_code == 200
    db.expire_all()
    assert db.get(Profesional, ids[prof]).especialidad == nueva


def test_un_admin_puede_editar_otros_campos_de_quien_prescribe(ctx):
    db, client, ids = ctx
    assert cambiar(client, ids, "admin", "med", descripcion="Atención preventiva").status_code == 200
    assert cambiar(client, ids, "admin", "med", nombre="Dra. Medica").status_code == 200


def test_el_superadmin_puede_asignar_y_quitar_la_capacidad_de_prescribir(ctx):
    db, client, ids = ctx
    assert cambiar(client, ids, "super", "enf", especialidad="Medicina General").status_code == 200
    assert cambiar(client, ids, "super", "med", especialidad="Enfermería").status_code == 200
    db.expire_all()
    assert db.get(Profesional, ids["enf"]).especialidad == "Medicina General"
    assert db.get(Profesional, ids["med"]).especialidad == "Enfermería"


def test_el_intento_rechazado_deja_rastro_en_la_auditoria(ctx):
    db, client, ids = ctx
    cambiar(client, ids, "admin", "enf", especialidad="Medicina General")
    db.rollback()  # el 403 cierra la petición sin más commits: solo lo ya confirmado sobrevive
    ev = db.query(Auditoria).filter(Auditoria.accion == "Denegó asignar una especialidad que prescribe").all()
    assert len(ev) == 1 and ev[0].usuario_id == ids["admin"] and ev[0].resultado == "denegado"
