# -*- coding: utf-8 -*-
"""
SESAES — Carga inicial del calendario de feriados nacionales de Chile.

Sin feriados cargados, los días hábiles de una solicitud se cuentan mal (el 1 de enero
contaría como día hábil). Esta carga es IDEMPOTENTE y respeta lo que administre el equipo:
solo siembra un año cuando no tiene NINGÚN feriado en la tabla. Si alguien quita o agrega
fechas de un año ya cargado, el arranque no lo vuelve a tocar.

Fuente: calendario legal vigente (Ley 2.977, Ley 19.973, Ley 20.983, Ley 21.357). Si se
decreta un feriado nuevo, se agrega desde la API /ausencias/feriados.
"""

from __future__ import annotations

import logging
from datetime import date

from sqlalchemy.orm import Session

from app.models.ausencia import FeriadoNacional

logger = logging.getLogger(__name__)

FERIADOS_CHILE: dict[int, list[tuple[date, str]]] = {
    2026: [
        (date(2026, 1, 1), "Año Nuevo"),
        (date(2026, 4, 3), "Viernes Santo"),
        (date(2026, 4, 4), "Sábado Santo"),
        (date(2026, 5, 1), "Día del Trabajo"),
        (date(2026, 5, 21), "Día de las Glorias Navales"),
        (date(2026, 6, 21), "Día Nacional de los Pueblos Indígenas"),
        (date(2026, 6, 29), "San Pedro y San Pablo"),
        (date(2026, 7, 16), "Virgen del Carmen"),
        (date(2026, 8, 15), "Asunción de la Virgen"),
        (date(2026, 9, 18), "Independencia Nacional"),
        (date(2026, 9, 19), "Día de las Glorias del Ejército"),
        (date(2026, 10, 12), "Encuentro de Dos Mundos"),
        (date(2026, 10, 31), "Día de las Iglesias Evangélicas y Protestantes"),
        (date(2026, 11, 1), "Día de Todos los Santos"),
        (date(2026, 12, 8), "Inmaculada Concepción"),
        (date(2026, 12, 25), "Navidad"),
    ],
    2027: [
        (date(2027, 1, 1), "Año Nuevo"),
        (date(2027, 3, 26), "Viernes Santo"),
        (date(2027, 3, 27), "Sábado Santo"),
        (date(2027, 5, 1), "Día del Trabajo"),
        (date(2027, 5, 21), "Día de las Glorias Navales"),
        (date(2027, 6, 21), "Día Nacional de los Pueblos Indígenas"),
        (date(2027, 6, 28), "San Pedro y San Pablo"),
        (date(2027, 7, 16), "Virgen del Carmen"),
        (date(2027, 8, 15), "Asunción de la Virgen"),
        (date(2027, 9, 17), "Feriado adicional de Fiestas Patrias"),
        (date(2027, 9, 18), "Independencia Nacional"),
        (date(2027, 9, 19), "Día de las Glorias del Ejército"),
        (date(2027, 10, 11), "Encuentro de Dos Mundos"),
        (date(2027, 10, 31), "Día de las Iglesias Evangélicas y Protestantes"),
        (date(2027, 11, 1), "Día de Todos los Santos"),
        (date(2027, 12, 8), "Inmaculada Concepción"),
        (date(2027, 12, 25), "Navidad"),
    ],
}


def cargar_feriados_iniciales(db: Session) -> int:
    """Siembra los años que no tienen ningún feriado. Devuelve cuántos insertó. Hace commit."""
    insertados = 0
    for anio, lista in FERIADOS_CHILE.items():
        hay = db.query(FeriadoNacional.id).filter(
            FeriadoNacional.fecha >= date(anio, 1, 1), FeriadoNacional.fecha <= date(anio, 12, 31)
        ).first()
        if hay is not None:
            continue
        for fecha, nombre in lista:
            db.add(FeriadoNacional(fecha=fecha, nombre=nombre))
            insertados += 1
    if insertados:
        db.commit()
    return insertados


def cargar_feriados_al_arrancar(session_factory) -> None:
    """Para init_db: un fallo aquí se registra pero nunca impide que la aplicación arranque."""
    db = session_factory()
    try:
        n = cargar_feriados_iniciales(db)
        if n:
            logger.info("Feriados iniciales cargados: %d", n)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("No se pudieron cargar los feriados iniciales")
    finally:
        db.close()
