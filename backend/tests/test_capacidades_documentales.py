# -*- coding: utf-8 -*-
"""
Emitir, anular y reemitir documentos como capacidades, y excepciones por persona (solo superadmin).

Mismo patrón que test_documentos_clinicos: base real en SQLite en memoria y llamadas directas a las rutas.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import HTTPException

from app.models.auditoria import Auditoria
from app.models.documento_clinico import DocumentoClinico
from app.models.especialidad_capability import EspecialidadCapability
from app.models.profesional import Profesional
from app.models.profesional_capability import ProfesionalCapability
from app.models.usuario import Usuario
from app.routers import admin_capacidades_clinicas as admin
from app.routers import documentos_clinicos as docs_router
from app.schemas import CompletarCitaBody
from app.services import capacidades_por_defecto as por_defecto
from app.services.capacidades_personales import aplicar_excepciones, capacidades_efectivas_de_profesional
from tests.test_documentos_clinicos import (  # noqa: F401  (db es una fixture)
    CITA_ID, JUSTIFICATIVO, PROF_ID, PROF_USER, RECETA, _completar, _setup, db,
)

HOY = date(2026, 12, 15)
SUPER = {"id": 1, "rol": "superadmin"}


def _superadmin(db):
    db.add(Usuario(id=1, correo="super@utem.cl", password="x", rol="superadmin", activo=True, nombre="Super"))
    db.commit()


def _regla(db, clave, capacidad, activo):
    db.add(EspecialidadCapability(especialidad_normalizada=clave, capability=capacidad, activo=activo))
    db.commit()


def _excepcion(db, capacidad, permitido, vence_en=None, motivo=None):
    db.add(ProfesionalCapability(profesional_id=PROF_ID, capability=capacidad, permitido=permitido,
                                 vence_en=vence_en, motivo=motivo, creado_por_id=1))
    db.commit()


def _efectivas(db):
    return capacidades_efectivas_de_profesional(db.get(Profesional, PROF_ID), db)


# ───────────── valores de fábrica y regla «anular/reemitir siguen a emitir» ─────────────

def test_de_fabrica_quien_emite_un_documento_tambien_puede_anularlo_y_reemitirlo():
    medico = por_defecto.capacidades_por_defecto("Medicina General")
    assert {"emitir_receta", "anular_receta", "reemitir_receta",
            "emitir_justificativo", "anular_justificativo", "reemitir_justificativo",
            "registrar_medicamento_suministrado"} <= medico
    psico = por_defecto.capacidades_por_defecto("Psicología")
    assert psico == {"emitir_justificativo", "anular_justificativo", "reemitir_justificativo"}
    assert por_defecto.capacidades_por_defecto("Enfermería") == frozenset()


def test_autorizacion_adicional_de_emitir_trae_anular_y_reemitir_hasta_que_se_guarden_aparte(db):
    _setup(db, capacidades=("emitir_receta",))                        # Enfermería con «emitir receta» adicional
    assert {"emitir_receta", "anular_receta", "reemitir_receta"} <= set(_efectivas(db))
    _regla(db, "enfermeria", "anular_receta", activo=False)            # el superadmin separa «anular»
    efectivas = set(_efectivas(db))
    assert "emitir_receta" in efectivas and "anular_receta" not in efectivas and "reemitir_receta" in efectivas


# ───────────── excepciones por persona ─────────────

def test_excepcion_autoriza_lo_que_la_especialidad_no_da_y_otra_lo_retira(db):
    _setup(db, capacidades=())                                         # Enfermería: nada
    _excepcion(db, "emitir_justificativo", True)
    assert "emitir_justificativo" in _efectivas(db)
    _regla(db, "enfermeria", "emitir_receta", activo=True)
    _excepcion(db, "emitir_receta", False)
    assert "emitir_receta" not in _efectivas(db)


def test_excepcion_vencida_no_rige_y_la_de_hoy_si():
    class E:  # sólo lo que lee aplicar_excepciones
        def __init__(self, cap, permitido, vence_en): self.capability, self.permitido, self.vence_en = cap, permitido, vence_en
    base = {"emitir_receta"}
    assert aplicar_excepciones(base, [E("emitir_receta", False, HOY - timedelta(days=1))], HOY) == ["emitir_receta"]
    assert aplicar_excepciones(base, [E("emitir_receta", False, HOY)], HOY) == []
    assert aplicar_excepciones(base, [E("emitir_receta", False, None)], HOY) == []
    assert aplicar_excepciones(base, [E("capacidad_inventada", True, None)], HOY) == ["emitir_receta"]  # fail-closed


# ───────────── se exige de verdad ─────────────

def test_anular_exige_la_capacidad_de_anular_y_no_solo_ser_el_emisor(db):
    _setup(db)
    _completar(db, receta=RECETA)
    doc = db.query(DocumentoClinico).one()
    _regla(db, "enfermeria", "anular_receta", activo=False)
    with pytest.raises(HTTPException) as exc:
        docs_router.anular_documento(doc.id, docs_router.AnularIn(motivo="error de dosis"), db=db, current_user=PROF_USER)
    assert exc.value.status_code == 403 and "anular recetas" in exc.value.detail
    db.refresh(doc)
    assert doc.estado == "vigente"


def test_excepcion_personal_puede_retirar_anular_a_una_sola_persona(db):
    _setup(db)
    _completar(db, justificativo=JUSTIFICATIVO)
    doc = db.query(DocumentoClinico).one()
    _excepcion(db, "anular_justificativo", False)
    with pytest.raises(HTTPException) as exc:
        docs_router.anular_documento(doc.id, docs_router.AnularIn(motivo="fecha equivocada"), db=db, current_user=PROF_USER)
    assert exc.value.status_code == 403


def test_reemitir_exige_su_propia_capacidad_y_queda_vinculado_al_anulado(db):
    _setup(db)
    _completar(db, receta=RECETA)
    primero = db.query(DocumentoClinico).one()
    docs_router.anular_documento(primero.id, docs_router.AnularIn(motivo="error de dosis"), db=db, current_user=PROF_USER)

    _regla(db, "enfermeria", "reemitir_receta", activo=False)           # puede emitir y anular, no reemitir
    with pytest.raises(HTTPException) as exc:
        _completar(db, receta=RECETA)
    assert exc.value.status_code == 403 and "reemitir recetas" in exc.value.detail
    assert db.query(DocumentoClinico).count() == 1                      # no se creó nada

    _excepcion(db, "reemitir_receta", True)                             # excepción de esta persona
    _completar(db, receta=RECETA)
    nuevo = db.query(DocumentoClinico).filter_by(estado="vigente").one()
    assert nuevo.reemplaza_folio == primero.folio
    assert primero.reemplaza_folio is None


def test_primera_emision_sigue_pidiendo_emitir_y_no_reemitir(db):
    _setup(db, capacidades=("emitir_receta",))
    _regla(db, "enfermeria", "reemitir_receta", activo=False)
    _completar(db, receta=RECETA)                                       # primera vez: basta «emitir»
    assert db.query(DocumentoClinico).filter_by(estado="vigente").count() == 1


def test_justificativo_y_receta_se_controlan_por_separado(db):
    _setup(db, capacidades=("emitir_justificativo",))
    with pytest.raises(HTTPException) as exc:
        _completar(db, receta=RECETA)
    assert exc.value.status_code == 403
    _completar(db, justificativo=JUSTIFICATIVO)


def test_medicamento_suministrado_se_resuelve_por_persona(db):
    _setup(db, capacidades=())
    with pytest.raises(HTTPException) as exc:
        _completar(db, medicamento="Paracetamol 500 mg")
    assert exc.value.status_code == 403
    _excepcion(db, "registrar_medicamento_suministrado", True)
    _completar(db, medicamento="Paracetamol 500 mg")


# ───────────── pantalla de administración: solo superadmin ─────────────

def test_catalogo_solo_trae_lo_que_existe_y_separa_documentos_del_registro(db):
    _setup(db); _superadmin(db)
    r = admin.listar_capacidades(db=db, current_user=SUPER)
    valores = {c["valor"] for c in r["catalogo"]}
    assert valores == {"emitir_receta", "anular_receta", "reemitir_receta", "emitir_justificativo",
                       "anular_justificativo", "reemitir_justificativo", "registrar_medicamento_suministrado"}
    por_valor = {c["valor"]: c for c in r["catalogo"]}
    assert por_valor["anular_receta"]["grupo"] == "documento" and por_valor["anular_receta"]["documento"] == "receta"
    assert por_valor["registrar_medicamento_suministrado"]["grupo"] == "registro"
    assert all("activa_en_sistema" not in c for c in r["catalogo"])
    esp = r["especialidades"][0]
    assert esp["profesionales"] == 1 and esp["personas"][0]["id"] == PROF_ID and esp["personas"][0]["tiene_registro"] is False


@pytest.mark.parametrize("rol", ["admin", "profesional", "estudiante"])
def test_solo_el_superadmin_ve_y_cambia_capacidades_y_excepciones(db, rol):
    _setup(db); _superadmin(db)
    actor = {"id": 50, "rol": rol}
    with pytest.raises(HTTPException) as e1:
        admin.listar_capacidades(db=db, current_user=actor)
    with pytest.raises(HTTPException) as e2:
        admin.actualizar_capacidades("enfermeria", admin.CapacidadesIn(capacidades=[]), db=db, current_user=actor)
    with pytest.raises(HTTPException) as e3:
        admin.actualizar_excepciones_de_persona(PROF_ID, admin.ExcepcionesIn(excepciones=[]), db=db, current_user=actor)
    assert e1.value.status_code == e2.value.status_code == e3.value.status_code == 403


def test_guardar_excepciones_solo_conserva_diferencias_reales_y_audita(db):
    _setup(db, capacidades=()); _superadmin(db)
    cuerpo = admin.ExcepcionesIn(excepciones=[
        admin.ExcepcionIn(capability="emitir_justificativo", permitido=True, motivo="  Cubre al médico  "),
        admin.ExcepcionIn(capability="emitir_receta", permitido=False),   # ya no la tiene: no es excepción
    ])
    out = admin.actualizar_excepciones_de_persona(PROF_ID, cuerpo, db=db, current_user=SUPER)
    filas = db.query(ProfesionalCapability).all()
    assert [(f.capability, f.permitido, f.motivo, f.vence_en) for f in filas] == [
        ("emitir_justificativo", True, "Cubre al médico", None)]
    assert "emitir_justificativo" in out["capacidades"] and out["excepciones"][0]["vigente"] is True
    assert any("excepciones clínicas" in a.accion for a in db.query(Auditoria).all())


def test_vencimiento_y_motivo_son_opcionales_y_lista_vacia_borra_las_excepciones(db):
    _setup(db, capacidades=()); _superadmin(db)
    manana = date.today() + timedelta(days=1)
    admin.actualizar_excepciones_de_persona(PROF_ID, admin.ExcepcionesIn(excepciones=[
        admin.ExcepcionIn(capability="emitir_justificativo", permitido=True, vence_en=manana)]), db=db, current_user=SUPER)
    assert db.query(ProfesionalCapability).one().vence_en == manana
    admin.actualizar_excepciones_de_persona(PROF_ID, admin.ExcepcionesIn(excepciones=[]), db=db, current_user=SUPER)
    assert db.query(ProfesionalCapability).count() == 0


@pytest.mark.parametrize("exc,detalle", [
    (dict(capability="emitir_orden_examen", permitido=True), "desconocida"),
    (dict(capability="inventada", permitido=True), "desconocida"),
    (dict(capability="emitir_receta", permitido=True, vence_en=date.today() - timedelta(days=1)), "anterior a hoy"),
])
def test_excepciones_invalidas_se_rechazan_sin_guardar_nada(db, exc, detalle):
    _setup(db, capacidades=()); _superadmin(db)
    with pytest.raises(HTTPException) as e:
        admin.actualizar_excepciones_de_persona(PROF_ID, admin.ExcepcionesIn(excepciones=[admin.ExcepcionIn(**exc)]),
                                                db=db, current_user=SUPER)
    assert e.value.status_code == 400 and detalle in e.value.detail.lower()
    assert db.query(ProfesionalCapability).count() == 0


def test_capacidad_repetida_y_profesional_inexistente(db):
    _setup(db, capacidades=()); _superadmin(db)
    dos = [admin.ExcepcionIn(capability="emitir_receta", permitido=True)] * 2
    with pytest.raises(HTTPException) as e:
        admin.actualizar_excepciones_de_persona(PROF_ID, admin.ExcepcionesIn(excepciones=dos), db=db, current_user=SUPER)
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        admin.actualizar_excepciones_de_persona(999, admin.ExcepcionesIn(excepciones=[]), db=db, current_user=SUPER)
    assert e.value.status_code == 404


def test_guardar_una_especialidad_deja_anular_y_reemitir_explicitos(db):
    _setup(db, capacidades=("emitir_receta",)); _superadmin(db)
    admin.actualizar_capacidades("enfermeria", admin.CapacidadesIn(capacidades=["emitir_receta"]), db=db, current_user=SUPER)
    efectivas = set(_efectivas(db))
    assert "emitir_receta" in efectivas and "anular_receta" not in efectivas and "reemitir_receta" not in efectivas
    with pytest.raises(HTTPException) as e:
        admin.actualizar_capacidades("enfermeria", admin.CapacidadesIn(capacidades=["emitir_orden_examen"]), db=db, current_user=SUPER)
    assert e.value.status_code == 400
