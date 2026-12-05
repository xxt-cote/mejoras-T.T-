"""
Búsquedas de texto sobre estudiantes en los cuatro filtros que el backend resolvía con `ilike` directo:
  · GET /admin/estudiantes?q=            (búsqueda global del topbar del admin)
  · GET /admin/estudiantes/listado       (tabla de estudiantes; q y carrera)
  · GET /agenda/citas?estudiante=        (filtro de la tabla de citas del admin)
  · GET /historial-clinico/{id}/pacientes (Historial Clínico del profesional; busqueda y carrera)

`ilike('%q%')` distingue tildes («nunez» no encuentra «Núñez»), exige el RUT con el mismo formato
guardado, trata `%` y `_` como comodines y no limpia caracteres de control. El módulo
app.busqueda ya resolvía todo eso para Reportes; estas pruebas fijan que TODOS los filtros lo usen.
"""
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models.init  # noqa: F401
from app.busqueda import tokens_busqueda
from app.database import Base, get_db
from app.models.cita import Cita
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.routers import admin, agenda, historial_clinico
from app.security import create_access_token

FUTURO = (date.today() + timedelta(days=20)).isoformat()


def _est(db, correo, nombre, rut, carrera):
    u = Usuario(correo=correo, nombre=nombre, password="hash", rol="estudiante", activo=True, rut=rut, carrera=carrera)
    db.add(u)
    db.flush()
    return u


@pytest.fixture()
def ctx():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    sup = Usuario(correo="super@utem.cl", nombre="Super", password="hash", rol="superadmin", activo=True)
    pro_u = Usuario(correo="pro@utem.cl", nombre="Pro", password="hash", rol="profesional", activo=True)
    db.add_all([sup, pro_u])
    db.flush()
    pro = Profesional(nombre="Pro", especialidad="Nutrición", iniciales="PN", estado="activo", usuario_id=pro_u.id)
    db.add(pro)
    db.flush()
    est = {
        "maria": _est(db, "m@utem.cl", "María Núñez Peña", "12.345.678-9", "Ingeniería Civil"),
        "jose": _est(db, "j@utem.cl", "José Pérez", "9876543-K", "Ingeniería Informática"),
        "pct": _est(db, "p@utem.cl", "Cien 100% Real_Test", "11.111.111-1", "Diseño"),
        "ana": _est(db, "a@utem.cl", "Ana O'Brien", None, "Psicología"),
        "otro": _est(db, "o@utem.cl", "Pedro Sin Citas Con Este Profesional", "22.222.222-2", "Ingeniería Civil"),
    }
    # Todos tienen cita con `pro` salvo «otro»: así el Historial Clínico del profesional no lo ve.
    for clave in ("maria", "jose", "pct", "ana"):
        db.add(Cita(estudiante_id=est[clave].id, profesional_id=pro.id, fecha=FUTURO, hora="10:00", estado="pendiente"))
    db.add(Cita(estudiante_id=est["otro"].id, profesional_id=pro.id + 99, fecha=FUTURO, hora="11:00", estado="pendiente"))
    db.commit()
    app = FastAPI()
    for r in (admin.router, agenda.router, historial_clinico.router):
        app.include_router(r)
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as client:
        yield db, client, {"sup": sup.id, "pro_u": pro_u.id, "pro": pro.id}
    db.close()
    engine.dispose()


def _h(ids, quien):
    rol, uid = ("superadmin", ids["sup"]) if quien == "sup" else ("profesional", ids["pro_u"])
    return {"Authorization": "Bearer " + create_access_token({"id": uid, "rol": rol})}


def _nombres(resp):
    assert resp.status_code == 200, resp.text
    j = resp.json()
    if isinstance(j, dict):
        j = j.get("estudiantes", j.get("citas", []))
    return sorted((x.get("nombre") or x.get("estudiante") or "") for x in j)


# Cada buscador: (nombre, función que recibe (client, ids, texto) y devuelve los nombres encontrados)
def _global(c, ids, q): return _nombres(c.get("/admin/estudiantes", params={"q": q}, headers=_h(ids, "sup")))
def _listado(c, ids, q): return _nombres(c.get("/admin/estudiantes/listado", params={"q": q}, headers=_h(ids, "sup")))
def _citas(c, ids, q): return _nombres(c.get("/agenda/citas", params={"estudiante": q}, headers=_h(ids, "sup")))
def _historial(c, ids, q): return _nombres(c.get(f"/historial-clinico/{ids['pro']}/pacientes", params={"busqueda": q}, headers=_h(ids, "pro")))


BUSCADORES = [("global", _global), ("listado", _listado), ("citas", _citas), ("historial", _historial)]
CASOS_MARIA = [
    "nunez", "NÚÑEZ", "  nunez  ", "maria nunez", "nunez maria", "peña maria", "pena",   # tildes, orden, espacios
    "12345678", "12.345.678-9", "123456789", "12345678-9", "12.345.678",                 # RUT en distintos formatos
]


@pytest.mark.parametrize("nombre,buscar", BUSCADORES)
@pytest.mark.parametrize("q", CASOS_MARIA)
def test_encuentra_a_maria_sin_importar_tildes_orden_ni_formato_de_rut(ctx, nombre, buscar, q):
    _, client, ids = ctx
    assert buscar(client, ids, q) == ["María Núñez Peña"], f"{nombre}: la consulta {q!r} debía encontrarla"


@pytest.mark.parametrize("nombre,buscar", BUSCADORES)
@pytest.mark.parametrize("q", ["9876543k", "9.876.543-K", "9876543-k"])
def test_rut_con_digito_verificador_k(ctx, nombre, buscar, q):
    _, client, ids = ctx
    assert buscar(client, ids, q) == ["José Pérez"], nombre


@pytest.mark.parametrize("nombre,buscar", BUSCADORES)
@pytest.mark.parametrize("q,esperado", [("%", ["Cien 100% Real_Test"]), ("_", ["Cien 100% Real_Test"]),
                                         ("100%", ["Cien 100% Real_Test"]), ("real_test", ["Cien 100% Real_Test"]),
                                         ("o'brien", ["Ana O'Brien"])])
def test_porcentaje_guion_bajo_y_apostrofe_son_texto_literal(ctx, nombre, buscar, q, esperado):
    _, client, ids = ctx
    if nombre == "global" and len(q.strip()) < 2:
        esperado = []  # regla de la búsqueda global: mínimo 2 caracteres, también para comodines
    assert buscar(client, ids, q) == esperado, f"{nombre}: {q!r}"


@pytest.mark.parametrize("nombre,buscar", BUSCADORES)
@pytest.mark.parametrize("q", ["'; DROP TABLE usuario; --", "\\", "%%%", "\x00", "ana\x00", "😀", "a" * 20000, "ñ" * 500])
def test_entradas_hostiles_no_rompen_ni_devuelven_de_mas(ctx, nombre, buscar, q):
    db, client, ids = ctx
    buscar(client, ids, q)  # _nombres ya exige 200: nunca 500
    assert db.execute(text("SELECT COUNT(*) FROM usuario")).scalar() == 7, "la tabla debe seguir intacta"


@pytest.mark.parametrize("nombre,buscar", BUSCADORES)
@pytest.mark.parametrize("q", ["zzzz", "xyz 123", "nunez zzzz"])
def test_sin_coincidencias_devuelve_vacio(ctx, nombre, buscar, q):
    _, client, ids = ctx
    assert buscar(client, ids, q) == []


def test_busqueda_global_con_solo_espacios_no_devuelve_a_todos(ctx):
    _, client, ids = ctx
    assert _global(client, ids, "   ") == []
    assert _global(client, ids, "a") == []  # mínimo 2 caracteres
    # Dos caracteres de control: pasan el mínimo de longitud pero no son una búsqueda. Sin la guarda se
    # devolvería a TODOS los estudiantes (filtrar con una condición nula no filtra nada).
    assert _global(client, ids, "\x00\x00") == []
    assert _global(client, ids, "\u200b\u200b") == []


@pytest.mark.parametrize("nombre,buscar,total", [("listado", _listado, 5), ("citas", _citas, 5), ("historial", _historial, 4)])
@pytest.mark.parametrize("q", ["", "   ", "\t\n"])
def test_consulta_vacia_o_de_espacios_no_filtra(ctx, nombre, buscar, total, q):
    _, client, ids = ctx
    assert len(buscar(client, ids, q)) == total


def test_historial_solo_ve_a_sus_propios_pacientes_aun_buscando_por_otro_rut(ctx):
    _, client, ids = ctx
    assert _historial(client, ids, "22.222.222-2") == []   # «otro» no tiene cita con este profesional
    assert _historial(client, ids, "sin citas") == []


@pytest.mark.parametrize("carrera,esperado", [("ingenieria", 3), ("INGENIERÍA CIVIL", 2), ("civil ingenieria", 2), ("diseno", 1), ("%", 0)])
def test_filtro_de_carrera_tolerante_en_el_listado(ctx, carrera, esperado):
    _, client, ids = ctx
    r = client.get("/admin/estudiantes/listado", params={"carrera": carrera}, headers=_h(ids, "sup"))
    assert r.status_code == 200 and len(r.json()["estudiantes"]) == esperado


@pytest.mark.parametrize("carrera,esperado", [("ingenieria", 2), ("INGENIERÍA CIVIL", 1), ("diseno", 1), ("%", 0)])
def test_filtro_de_carrera_tolerante_en_el_historial(ctx, carrera, esperado):
    _, client, ids = ctx
    r = client.get(f"/historial-clinico/{ids['pro']}/pacientes", params={"carrera": carrera}, headers=_h(ids, "pro"))
    assert r.status_code == 200 and len(r.json()) == esperado


def test_la_consulta_elimina_caracteres_de_control():
    # PostgreSQL rechaza el byte nulo en un literal (500): debe eliminarse antes de consultar.
    assert tokens_busqueda("ana\x00 pérez\x07\u200b") == ["ana", "perez"]
    assert tokens_busqueda("\x00\x00") == []
