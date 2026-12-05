# -*- coding: utf-8 -*-
"""
SESAES — Evaluación de solicitudes de ausencia contra la ficha laboral y el calendario.

Pega el motor legal (ausencias_reglas, sin base de datos) con los datos reales.
Principio: lo que el sistema NO sabe, no lo supone. Sin régimen laboral definido la
solicitud se registra y se cuenta, pero no se valida contra límites legales: se avisa
a quien resuelve para que lo confirme con la Unidad de Personas.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.models.ausencia import FeriadoNacional, FichaLaboral, SolicitudAusencia
from app.services.ausencias_reglas import (
    CORRIDOS, MEDIO_DIA, Regimen, TipoAusencia, anios_completos, contar_dias_habiles,
    dias_feriado_anual, evaluar_solicitud, regla_de,
)

TIPOS_LEGALES = frozenset(t.value for t in TipoAusencia)
TIPO_LICENCIA = "licencia_medica"
TIPO_FALTA = "falta"
TIPOS_VALIDOS = TIPOS_LEGALES | {TIPO_LICENCIA, TIPO_FALTA}
ESTADOS_ACTIVOS = ("pendiente", "aprobada")

# Una ausencia no abarca más de un año. Sin este tope, un rango de 2026 a 9999 se recorría día por día
# (casi 2 s de CPU) y terminaba en OverflowError → 500: un vector de abuso para cualquier cuenta.
MAX_DIAS_RANGO = 366
ANIO_MINIMO, ANIO_MAXIMO = 2000, 2100

AVISO_SIN_REGIMEN = (
    "El régimen laboral de la persona no está definido: no se validaron los límites "
    "legales. Confirma el derecho y el saldo con la Unidad de Personas antes de resolver."
)


def ficha_de(db: Session, usuario_id: int) -> Optional[FichaLaboral]:
    return db.query(FichaLaboral).filter(FichaLaboral.usuario_id == usuario_id).first()


def regimen_de(ficha: Optional[FichaLaboral]) -> Optional[Regimen]:
    if ficha is None or not ficha.regimen:
        return None
    try:
        return Regimen(ficha.regimen)
    except ValueError:
        return None


def feriados_entre(db: Session, desde: date, hasta: date) -> set[date]:
    filas = db.query(FeriadoNacional.fecha).filter(
        FeriadoNacional.fecha >= desde, FeriadoNacional.fecha <= hasta
    ).all()
    return {f[0] for f in filas}


def _anios_sin_calendario(db: Session, desde: date, hasta: date) -> list[int]:
    faltan = []
    for anio in range(desde.year, hasta.year + 1):
        hay = db.query(FeriadoNacional.id).filter(
            FeriadoNacional.fecha >= date(anio, 1, 1), FeriadoNacional.fecha <= date(anio, 12, 31)
        ).first()
        if hay is None:
            faltan.append(anio)
    return faltan


def usado_en_el_anio(db: Session, usuario_id: int, tipo: str, anio: int, excluir_id: Optional[int] = None) -> float:
    q = db.query(SolicitudAusencia).filter(
        SolicitudAusencia.usuario_id == usuario_id,
        SolicitudAusencia.tipo == tipo,
        SolicitudAusencia.estado.in_(ESTADOS_ACTIVOS),
        SolicitudAusencia.desde >= date(anio, 1, 1),
        SolicitudAusencia.desde <= date(anio, 12, 31),
    )
    if excluir_id is not None:
        q = q.filter(SolicitudAusencia.id != excluir_id)
    return float(sum(s.dias for s in q.all()))


def solapadas(db: Session, usuario_id: int, desde: date, hasta: date) -> list[SolicitudAusencia]:
    """Ausencias pendientes o aprobadas de la persona que se cruzan con [desde, hasta]."""
    return db.query(SolicitudAusencia).filter(
        SolicitudAusencia.usuario_id == usuario_id,
        SolicitudAusencia.estado.in_(ESTADOS_ACTIVOS),
        SolicitudAusencia.desde <= hasta,
        SolicitudAusencia.hasta >= desde,
    ).all()


def hay_solapamiento(db: Session, usuario_id: int, desde: date, hasta: date) -> bool:
    return bool(solapadas(db, usuario_id, desde, hasta))


def evaluar(
    db: Session, usuario_id: int, tipo: str, desde: date, hasta: date, *,
    hoy: date, medio_dia: bool = False, fecha_del_hecho: Optional[date] = None,
) -> dict:
    """Devuelve {valida, dias, errores, advertencias, regimen} sin escribir nada."""
    errores: list[str] = []
    advertencias: list[str] = []
    if tipo not in TIPOS_VALIDOS:
        return {"valida": False, "dias": 0.0, "errores": ["Tipo de ausencia desconocido."],
                "advertencias": [], "regimen": None}
    if hasta < desde:
        return {"valida": False, "dias": 0.0,
                "errores": ["La fecha de término no puede ser anterior a la de inicio."],
                "advertencias": [], "regimen": None}
    if not (ANIO_MINIMO <= desde.year <= ANIO_MAXIMO and ANIO_MINIMO <= hasta.year <= ANIO_MAXIMO):
        return {"valida": False, "dias": 0.0,
                "errores": [f"Las fechas deben estar entre los años {ANIO_MINIMO} y {ANIO_MAXIMO}."],
                "advertencias": [], "regimen": None}
    if (hasta - desde).days + 1 > MAX_DIAS_RANGO:
        return {"valida": False, "dias": 0.0,
                "errores": [f"Una ausencia no puede abarcar más de {MAX_DIAS_RANGO} días. Divídela en períodos."],
                "advertencias": [], "regimen": None}

    ficha = ficha_de(db, usuario_id)
    regimen = regimen_de(ficha)
    sabado = bool(ficha and ficha.jornada_con_sabado)
    feriados = feriados_entre(db, desde, hasta)
    for anio in _anios_sin_calendario(db, desde, hasta):
        advertencias.append(
            f"No hay feriados cargados para {anio}: los días hábiles pueden estar mal contados."
        )

    if tipo == TIPO_LICENCIA:
        dias = float((hasta - desde).days + 1)
    elif tipo == TIPO_FALTA:
        dias = float(contar_dias_habiles(desde, hasta, feriados, sabado_habil=sabado))
        if dias == 0:
            errores.append("El período no incluye ningún día hábil.")
    elif regimen is not None:
        res = evaluar_solicitud(
            regimen, TipoAusencia(tipo), desde, hasta, feriados=feriados, hoy=hoy,
            usado_en_el_anio=usado_en_el_anio(db, usuario_id, tipo, desde.year),
            fecha_del_hecho=fecha_del_hecho, medio_dia=medio_dia, sabado_habil=sabado,
        )
        errores += res.errores
        advertencias += res.advertencias
        dias = res.dias
        if tipo == TipoAusencia.FERIADO_LEGAL.value and ficha and ficha.fecha_ingreso:
            # Solo informativo: el feriado puede acumularse; no se niega por saldo.
            anuales = dias_feriado_anual(
                regimen, anios_servicio=anios_completos(ficha.fecha_ingreso, desde),
                anios_previos=ficha.anios_previos or 0,
            )
            usado = usado_en_el_anio(db, usuario_id, tipo, desde.year)
            advertencias.append(
                f"Feriado anual estimado: {anuales} días hábiles; ya solicitados en {desde.year}: {usado:g}."
            )
    else:
        regla = regla_de(TipoAusencia(tipo))
        advertencias.append(AVISO_SIN_REGIMEN)
        if regla.unidad == MEDIO_DIA or (tipo == TipoAusencia.PERMISO_ADMINISTRATIVO.value and medio_dia):
            if desde != hasta:
                errores.append("Un permiso de medio día debe ser de un solo día.")
            dias = 0.5
        elif regla.unidad == CORRIDOS:
            dias = float((hasta - desde).days + 1)
        else:
            dias = float(contar_dias_habiles(desde, hasta, feriados, sabado_habil=sabado))
            if dias == 0:
                errores.append("El período no incluye ningún día hábil.")
        if regla.desde_el_hecho and fecha_del_hecho is None:
            errores.append("Indica la fecha del hecho que origina el permiso.")
        if regla.requiere_respaldo:
            advertencias.append("Corresponde acreditar el hecho con el certificado respectivo.")
        if desde < hoy and tipo in (
            TipoAusencia.FERIADO_LEGAL.value, TipoAusencia.PERMISO_ADMINISTRATIVO.value,
            TipoAusencia.PERMISO_SIN_GOCE.value,
        ):
            advertencias.append("La solicitud comienza en una fecha pasada.")

    return {"valida": not errores, "dias": dias, "errores": errores,
            "advertencias": advertencias, "regimen": regimen.value if regimen else None}
