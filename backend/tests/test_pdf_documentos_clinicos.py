# -*- coding: utf-8 -*-
"""
PDF de los documentos clínicos (receta y justificativo): paginación, aviso normativo y compatibilidad con
instantáneas antiguas que traen un bloque `firma` (la firma gráfica se retiró: ningún PDF la dibuja).

DB real en SQLite en memoria (mismo patrón que test_documentos_clinicos).
"""

from __future__ import annotations

import re
import zlib

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models.init  # noqa: F401
import app.models.solicitud_horario  # noqa: F401

from app.database import Base
from app.models.cita import Cita
from app.models.documento_clinico import DocumentoClinico
from app.models.especialidad_capability import EspecialidadCapability
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.rbac.clinical_capabilities import normalizar_especialidad
from app.routers import profesionales as prof_router
from app.schemas import CompletarCitaBody
from app.services import documento_clinico_service as docs_svc

PROF_ID, USUARIO_PROF_ID, EST_ID, CITA_ID = 5, 10, 99, 7
PROF_USER = {"id": USUARIO_PROF_ID, "rol": "profesional"}
RECETA = {"valida_hasta": "2099-12-31", "medicamentos": [{"medicamento": "Amoxicilina 500 mg", "dosis": "1 cápsula",
                            "frecuencia": "Cada 8 horas", "periodo": "7 días"}]}
FIRMA_ANTIGUA = {"tipo": "imagen_manuscrita_digitalizada", "metodo": "dibujada", "imagen": "data:image/png;base64,AAAA"}


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _setup(db):
    db.add(Usuario(id=USUARIO_PROF_ID, correo="p@utem.cl", password="x", rol="profesional", activo=True, nombre="Ana"))
    db.add(Usuario(id=EST_ID, correo="e@utem.cl", password="x", rol="estudiante", activo=True,
                   nombre="Valentina Torres Silva", rut="19.876.543-2", carrera="Estudiante"))
    db.add(Profesional(id=PROF_ID, usuario_id=USUARIO_PROF_ID, nombre="Ana Pérez", tratamiento="Dra.",
                       especialidad="Enfermería", iniciales="AP", rut="12.345.678-5"))
    db.add(Cita(id=CITA_ID, profesional_id=PROF_ID, estudiante_id=EST_ID, estado="pendiente",
                fecha="2020-01-01", hora="09:00"))
    for c in ("emitir_receta", "emitir_justificativo"):
        db.add(EspecialidadCapability(especialidad_normalizada=normalizar_especialidad("Enfermería"),
                                      capability=c, activo=True))
    db.commit()


def _completar(db, **kw):
    return prof_router.completar_cita(prof_id=PROF_ID, cita_id=CITA_ID, body=CompletarCitaBody(**kw),
                                      db=db, current_user=PROF_USER)


def _texto_pdf(pdf: bytes) -> str:
    return pdf.decode("latin-1", errors="ignore")


# ───────────────────── instantáneas con bloque `firma` (anteriores al retiro) ─────────────────────
def _con_firma_antigua(db, doc):
    """Simula una instantánea emitida cuando la firma existía: el bloque forma parte del contenido y de la huella."""
    doc.contenido = {**doc.contenido, "firma": FIRMA_ANTIGUA}
    doc.huella_sha256 = docs_svc.calcular_huella(doc.tipo, doc.folio, doc.cita_id, doc.contenido)
    db.commit()
    return doc


def test_un_documento_nuevo_no_trae_bloque_de_firma(db):
    _setup(db)
    _completar(db, receta=RECETA)
    doc = db.query(DocumentoClinico).one()
    assert "firma" not in doc.contenido and docs_svc.huella_es_valida(doc)


def test_una_instantanea_antigua_con_firma_mantiene_su_huella_y_detecta_alteraciones(db):
    _setup(db)
    _completar(db, receta=RECETA)
    doc = _con_firma_antigua(db, db.query(DocumentoClinico).one())
    assert docs_svc.huella_es_valida(doc)
    doc.contenido = {**doc.contenido, "firma": {**FIRMA_ANTIGUA, "imagen": "data:image/png;base64,BBBB"}}
    assert not docs_svc.huella_es_valida(doc)
    assert docs_svc.validar_publicamente(db, doc.folio)["estado"] == "modificado"


def test_el_pdf_no_dibuja_la_firma_de_una_instantanea_antigua(db):
    _setup(db)
    _completar(db, receta=RECETA)
    sin = docs_svc.renderizar_pdf(db.query(DocumentoClinico).one())
    con = docs_svc.renderizar_pdf(_con_firma_antigua(db, db.query(DocumentoClinico).one()))
    assert con.startswith(b"%PDF")
    assert _texto_pdf(con).count("/Subtype /Image") == _texto_pdf(sin).count("/Subtype /Image") == 1   # solo el logo


def test_la_validacion_publica_y_los_listados_no_exponen_imagenes(db):
    _setup(db)
    _completar(db, receta=RECETA)
    doc = _con_firma_antigua(db, db.query(DocumentoClinico).one())
    assert "base64" not in str(docs_svc.validar_publicamente(db, doc.folio))
    assert "base64" not in str(docs_svc.resumen_documento(doc))
    assert "base64" not in str(docs_svc.documentos_por_citas(db, [CITA_ID]))


# ───────────────────── receta larga: no se omite nada ─────────────────────
def _texto_de_contenido(pdf: bytes) -> str:
    """Texto de todas las hojas: descomprime los streams del PDF (sin librerías externas)."""
    import re
    partes = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.S):
        try:
            partes.append(zlib.decompress(m.group(1)).decode("latin-1"))
        except zlib.error:
            continue
    return "\n".join(partes)


def _paginas(pdf: bytes) -> int:
    import re
    return len(re.findall(rb"/Type /Page\b(?!s)", pdf))


def test_una_receta_con_muchos_medicamentos_no_omite_ninguno_en_el_pdf(db):
    _setup(db)
    meds = [{"medicamento": f"Medicamento {i + 1} 500 mg", "dosis": "1 comprimido", "frecuencia": "Cada 8 horas",
             "periodo": "7 días", "indicacion": "Tomar con alimentos"} for i in range(10)]
    _completar(db, receta={"valida_hasta": "2099-12-31", "medicamentos": meds})
    pdf = docs_svc.renderizar_pdf(db.query(DocumentoClinico).one())
    texto = _texto_de_contenido(pdf)
    for i in range(10):
        assert f"Medicamento {i + 1} 500 mg" in texto, f"falta el medicamento {i + 1} en el PDF"
    assert _paginas(pdf) >= 2
    assert "Continúa en la página siguiente" in texto


def test_una_receta_corta_sigue_en_una_sola_hoja(db):
    _setup(db)
    _completar(db, receta=RECETA)
    pdf = docs_svc.renderizar_pdf(db.query(DocumentoClinico).one())
    assert _paginas(pdf) == 1
    assert "Continúa en la página siguiente" not in _texto_de_contenido(pdf)


# ───────────────────── aviso normativo en la receta ─────────────────────
AVISO_CONTROLADOS = "No válido para estupefacientes ni psicotrópicos"


def test_la_receta_lleva_el_aviso_de_medicamentos_de_control_legal(db):
    _setup(db)
    _completar(db, receta=RECETA)
    pdf = docs_svc.renderizar_pdf(db.query(DocumentoClinico).filter(DocumentoClinico.tipo == "receta").one())
    assert AVISO_CONTROLADOS in _texto_de_contenido(pdf)
    assert "receta retenida o receta cheque" in _texto_de_contenido(pdf)


def test_el_justificativo_no_lleva_el_aviso_de_recetas(db):
    _setup(db)
    _completar(db, justificativo={"reposo": False})
    pdf = docs_svc.renderizar_pdf(db.query(DocumentoClinico).filter(DocumentoClinico.tipo == "justificativo").one())
    assert AVISO_CONTROLADOS not in _texto_de_contenido(pdf)


def test_la_receta_larga_conserva_el_aviso_y_sigue_en_dos_o_mas_hojas(db):
    _setup(db)
    meds = [{"medicamento": f"Medicamento {i + 1}", "dosis": "1", "frecuencia": "c/8h", "periodo": "7 días",
             "indicacion": "con alimentos"} for i in range(8)]
    _completar(db, receta={"valida_hasta": "2099-12-31", "medicamentos": meds})
    pdf = docs_svc.renderizar_pdf(db.query(DocumentoClinico).one())
    assert _paginas(pdf) >= 2 and AVISO_CONTROLADOS in _texto_de_contenido(pdf)
