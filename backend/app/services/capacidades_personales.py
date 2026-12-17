# -*- coding: utf-8 -*-
"""
SESAES — Capacidades clínicas efectivas de UNA persona.

Parte de lo que tiene su especialidad (capacidades_por_defecto.capacidades_efectivas_profesional) y le aplica
las excepciones propias vigentes (ProfesionalCapability): `permitido=True` agrega, `permitido=False` retira.
Una excepción con `vence_en` anterior a hoy ya no rige. Es el único lugar que combina ambas capas: quien
necesite saber qué puede hacer una persona llama a `capacidades_efectivas_de_profesional`.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.models.profesional import Profesional
from app.models.profesional_capability import ProfesionalCapability
from app.rbac.clinical_capabilities import es_capability_valida
from app.services.capacidades_por_defecto import capacidades_efectivas_profesional
from app.tiempo import ahora_local


def _hoy(hoy: Optional[date]) -> date:
    return hoy or ahora_local().date()


def excepciones_de(db: Session, profesional_id: int) -> list[ProfesionalCapability]:
    return (
        db.query(ProfesionalCapability)
        .filter(ProfesionalCapability.profesional_id == profesional_id)
        .order_by(ProfesionalCapability.capability.asc())
        .all()
    )


def vigente(exc: ProfesionalCapability, hoy: Optional[date] = None) -> bool:
    return exc.vence_en is None or exc.vence_en >= _hoy(hoy)


def aplicar_excepciones(base, excepciones, hoy: Optional[date] = None) -> list[str]:
    """`base` = lo de la especialidad. Agrega lo autorizado y retira lo retirado, si la excepción rige."""
    efectivas = set(base)
    for exc in excepciones:
        if not es_capability_valida(exc.capability) or not vigente(exc, hoy):
            continue  # fail-closed: una fila obsoleta o vencida no concede ni retira nada
        if exc.permitido:
            efectivas.add(exc.capability)
        else:
            efectivas.discard(exc.capability)
    return sorted(efectivas)


def capacidades_efectivas_de_profesional(prof: Profesional, db: Session, hoy: Optional[date] = None) -> list[str]:
    return aplicar_excepciones(
        capacidades_efectivas_profesional(prof.especialidad, db), excepciones_de(db, prof.id), hoy,
    )


def tiene_capacidad(prof: Profesional, capacidad: str, db: Session, hoy: Optional[date] = None) -> bool:
    return capacidad in capacidades_efectivas_de_profesional(prof, db, hoy)
