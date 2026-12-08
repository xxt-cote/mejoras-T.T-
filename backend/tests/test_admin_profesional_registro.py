"""N° de registro profesional (Superintendencia de Salud): alta, edición, borrado y validación."""
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models.init  # noqa: F401
import app.models.solicitud_horario  # noqa: F401
from app.database import Base
from app.models.profesional import Profesional
from app.routers.admin import actualizar_profesional, crear_profesional, get_profesionales_admin
from app.schemas import ProfesionalCreate, ProfesionalUpdate

FAKE_ADMIN = {"id": -1, "rol": "superadmin"}


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _crear(db, **extra):
    datos = ProfesionalCreate(password="PruebaSegura123!", nombre="Ana Prueba", especialidad="Nutrición",
                              correo="ana.prueba@utem.cl", **extra)
    return crear_profesional(datos, db, FAKE_ADMIN)


@pytest.mark.parametrize("malo", ["86A78", "12345678901", "8617 8", "-1", "86178\n"])
def test_el_esquema_rechaza_registros_que_no_son_solo_digitos(malo):
    with pytest.raises(ValidationError):
        ProfesionalUpdate(registro_profesional=malo)
    with pytest.raises(ValidationError):
        ProfesionalCreate(password="PruebaSegura123!", nombre="X", especialidad="Y", correo="x@utem.cl",
                          registro_profesional=malo)


def test_el_alta_guarda_el_registro_y_vacio_queda_sin_registro(db_session):
    con = _crear(db_session, registro_profesional="86178")
    assert db_session.get(Profesional, con.id).registro_profesional == "86178"


def test_el_alta_con_cadena_vacia_no_guarda_nada(db_session):
    sin = _crear(db_session, registro_profesional="")
    assert db_session.get(Profesional, sin.id).registro_profesional is None


def test_editar_cambia_y_vacio_quita_el_registro_pero_omitirlo_no_lo_toca(db_session):
    p = _crear(db_session, registro_profesional="86178")
    actualizar_profesional(p.id, ProfesionalUpdate(registro_profesional="90123"), db_session, FAKE_ADMIN)
    assert db_session.get(Profesional, p.id).registro_profesional == "90123"
    actualizar_profesional(p.id, ProfesionalUpdate(duracion_min=30), db_session, FAKE_ADMIN)
    assert db_session.get(Profesional, p.id).registro_profesional == "90123"
    actualizar_profesional(p.id, ProfesionalUpdate(registro_profesional=""), db_session, FAKE_ADMIN)
    assert db_session.get(Profesional, p.id).registro_profesional is None


def test_el_listado_de_administracion_incluye_el_registro(db_session):
    _crear(db_session, registro_profesional="86178")
    filas = get_profesionales_admin(db_session, FAKE_ADMIN)
    assert [f["registro_profesional"] for f in filas] == ["86178"]
