"""Receta con el orden del modelo sugerido: N° de registro, dirección del centro y leyenda sin firma avanzada."""
from sqlalchemy import inspect

from app.models.configuracion_centro import ConfiguracionCentro
from app.models.documento_clinico import DocumentoClinico
from app.models.profesional import Profesional
from app.services import documento_clinico_service as svc
from tests.test_pdf_documentos_clinicos import PROF_ID, RECETA, _completar, _setup, _texto_de_contenido, db  # noqa: F401


def _receta(db):
    return db.query(DocumentoClinico).filter(DocumentoClinico.tipo == "receta").one()


def test_la_receta_guarda_registro_y_direccion_del_centro_en_su_contenido(db):
    _setup(db)
    db.get(Profesional, PROF_ID).registro_profesional = "86178"
    db.add(ConfiguracionCentro(direccion="Calle de Prueba 123, Ñuñoa"))
    db.commit()
    _completar(db, receta=RECETA)
    c = _receta(db).contenido
    assert c["profesional"]["registro"] == "86178"
    assert c["centro"]["direccion"] == "Calle de Prueba 123, Ñuñoa"
    assert "firma" not in c


def test_el_pdf_muestra_registro_direccion_y_el_documento_verificable(db):
    _setup(db)
    db.get(Profesional, PROF_ID).registro_profesional = "86178"
    db.add(ConfiguracionCentro(direccion="Calle de Prueba 123, Ñuñoa"))
    db.commit()
    _completar(db, receta=RECETA)
    texto = _texto_de_contenido(svc.renderizar_pdf(_receta(db)))
    assert "86178" in texto and "Calle de Prueba 123" in texto
    assert "Receta de Medicamentos" in texto and "Detalle" in texto
    assert "Documento electr" in texto and "verificable emitido por SESAES" in texto


def test_sin_registro_la_receta_lo_dice_en_vez_de_inventarlo(db):
    _setup(db)
    _completar(db, receta=RECETA)
    assert "registro" not in _receta(db).contenido["profesional"]
    assert "no informado" in _texto_de_contenido(svc.renderizar_pdf(_receta(db)))


def test_la_receta_no_declara_firma_electronica_avanzada(db):
    _setup(db)
    _completar(db, receta=RECETA)
    texto = _texto_de_contenido(svc.renderizar_pdf(_receta(db))).lower()
    assert "avanzada" not in texto and "19.799" not in texto


def test_una_receta_antigua_sin_registro_ni_centro_sigue_renderizando(db):
    _setup(db)
    _completar(db, receta=RECETA)
    doc = _receta(db)
    c = dict(doc.contenido)
    c.pop("centro", None)
    doc.contenido = c
    assert svc.renderizar_pdf(doc).startswith(b"%PDF")


def test_la_columna_registro_profesional_existe_en_el_esquema(db):
    columnas = {c["name"] for c in inspect(db.get_bind()).get_columns("profesional")}
    assert "registro_profesional" in columnas
