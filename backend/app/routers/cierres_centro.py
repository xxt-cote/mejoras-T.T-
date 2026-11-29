# -*- coding: utf-8 -*-
"""
SESAES — Cierre del centro por rango de fechas (feriado, receso o mantención).

Misma regla de acceso que el cierre de un día: agenda.gestionar + alcance institucional.
Fechas validadas y normalizadas; avisos por la cola de correo (en segundo plano).
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.orm import Session, sessionmaker

from app.database import get_db
from app.models.cierre_centro import CierreCentro
from app.rbac.admin_authorization import obtener_alcance_administrativo_efectivo
from app.rbac.dependencies import require_effective_permission
from app.rbac.permissions import Permission
from app.services import cierres_centro_service as svc
from app.services.agenda_disponibilidad_service import SlotInvalidoError, canonicalizar_fecha_valida
from app.services.correo_cola import despachar_pendientes
from app.tiempo import ahora_local

router = APIRouter(prefix="/admin/cierres-centro", tags=["cierres-centro"])


class CierreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    desde: str
    hasta: str
    tipo: Literal["feriado", "receso", "mantencion"]
    motivo_publico: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=200)]
    motivo_interno: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]] = None


def _exigir_institucional(db: Session, actor: dict) -> None:
    alcance = obtener_alcance_administrativo_efectivo(db, actor)
    if alcance is None or not alcance.institucional:
        raise HTTPException(status_code=403, detail="Esta operación requiere alcance administrativo institucional.")


def _fecha(valor: str, campo: str) -> date:
    try:
        return date.fromisoformat(canonicalizar_fecha_valida(valor))
    except SlotInvalidoError:
        raise HTTPException(status_code=422, detail=f"Fecha inválida en «{campo}».")


def _salida(c: CierreCentro) -> dict:
    return {"id": c.id, "desde": c.desde.isoformat(), "hasta": c.hasta.isoformat(), "tipo": c.tipo,
            "motivo_publico": c.motivo_publico, "motivo_interno": c.motivo_interno, "estado": c.estado}


@router.post("", status_code=201)
def crear(
    datos: CierreIn, fondo: BackgroundTasks,
    current_user: dict = Depends(require_effective_permission(Permission.AGENDA_GESTIONAR)),
    db: Session = Depends(get_db),
):
    _exigir_institucional(db, current_user)
    desde, hasta = _fecha(datos.desde, "desde"), _fecha(datos.hasta, "hasta")
    if hasta < desde:
        raise HTTPException(status_code=422, detail="La fecha de término no puede ser anterior a la de inicio.")
    if desde < ahora_local().date():
        raise HTTPException(status_code=422, detail="No se puede cerrar el centro en una fecha pasada.")
    if (hasta - desde).days + 1 > svc.MAX_DIAS_CIERRE:
        raise HTTPException(status_code=422, detail=f"El cierre no puede superar {svc.MAX_DIAS_CIERRE} días.")
    if not svc.dias_habiles(desde, hasta):
        raise HTTPException(status_code=422, detail="El rango no incluye ningún día hábil.")
    res = svc.crear_cierre(db, current_user, desde=desde, hasta=hasta, tipo=datos.tipo,
                           motivo_publico=datos.motivo_publico, motivo_interno=datos.motivo_interno)
    db.commit()
    if res["ids_correo"]:
        fondo.add_task(despachar_pendientes, sessionmaker(bind=db.get_bind()), res["ids_correo"])
    return {**_salida(res["cierre"]), "dias_cerrados": res["dias_cerrados"],
            "dias_ya_cerrados": res["dias_ya_cerrados"], "citas_canceladas": res["citas_canceladas"],
            "estudiantes_avisados": res["estudiantes_avisados"]}


@router.get("")
def listar(
    current_user: dict = Depends(require_effective_permission(Permission.AGENDA_VER)),
    db: Session = Depends(get_db),
):
    return [_salida(c) for c in db.query(CierreCentro).order_by(CierreCentro.desde.desc(), CierreCentro.id.desc()).all()]


@router.post("/{cierre_id}/reabrir")
def reabrir(
    cierre_id: int, fondo: BackgroundTasks,
    current_user: dict = Depends(require_effective_permission(Permission.AGENDA_GESTIONAR)),
    db: Session = Depends(get_db),
):
    _exigir_institucional(db, current_user)
    cierre = db.get(CierreCentro, cierre_id)
    if cierre is None:
        raise HTTPException(status_code=404, detail="Cierre no encontrado.")
    if cierre.estado != "vigente":
        raise HTTPException(status_code=409, detail="Ese cierre ya fue reabierto.")
    res = svc.reabrir_cierre(db, current_user, cierre, hoy=ahora_local().date(), ahora=datetime.now(timezone.utc))
    db.commit()
    if res["ids_correo"]:
        fondo.add_task(despachar_pendientes, sessionmaker(bind=db.get_bind()), res["ids_correo"])
    return {**_salida(cierre), "dias_reabiertos": res["dias_reabiertos"], "estudiantes_avisados": res["estudiantes_avisados"]}
