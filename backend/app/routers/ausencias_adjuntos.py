# -*- coding: utf-8 -*-
"""
SESAES — Adjuntos OPCIONALES de una solicitud de ausencia (vacaciones, permisos, licencias).

Nada depende de que exista un adjunto: se puede solicitar, resolver y anular sin él.

Quién puede qué (404 y no 403 fuera del alcance, para no revelar solicitudes ajenas):
  · El dueño de la solicitud (con `ausencias.solicitar_propias`): subir, ver, descargar y borrar los suyos.
  · El SUPERADMIN o un ADMIN con `ausencias.resolver` dentro del alcance de la especialidad del
    solicitante: subir, ver, descargar y borrar. Nadie opera sobre su propia solicitud como resolutor.
"Editar" un adjunto es reemplazarlo: se sube el nuevo y se borra el anterior; todo queda auditado.
Borrar elimina el contenido y conserva metadatos, huella, quién y cuándo.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session, undefer

from app.auditoria import registrar_evento_auditoria
from app.auth_dependencies import get_current_user
from app.database import get_db
from app.models.ausencia import AdjuntoAusencia, SolicitudAusencia
from app.rbac.admin_authorization import tiene_permiso_efectivo
from app.rbac.permissions import Permission
from app.routers.ausencias import _cargar, _puede_resolver
from app.services import adjuntos_ausencia_service as svc

router = APIRouter(prefix="/ausencias", tags=["ausencias-adjuntos"])

_ESTADOS_QUE_ADMITEN_SUBIDA = ("pendiente", "aprobada")


def _acceso(db: Session, actor: dict, solicitud_id: int, *, bloquear: bool = False) -> SolicitudAusencia:
    s = _cargar(db, solicitud_id, bloquear=bloquear)
    if s.usuario_id == actor["id"]:
        if not tiene_permiso_efectivo(db, actor, Permission.AUSENCIAS_SOLICITAR_PROPIAS):
            raise HTTPException(status_code=403, detail="No tienes permiso para acceder a este recurso.")
        return s
    if not _puede_resolver(db, actor, s.usuario_id):
        raise HTTPException(status_code=404, detail="Solicitud no encontrada.")
    return s


def _auditar(db: Session, actor: dict, accion: str, a: AdjuntoAusencia, s: SolicitudAusencia) -> None:
    # Sin nombre de archivo ni contenido: solo ids, tipo y tamaño.
    registrar_evento_auditoria(
        db, actor, accion, entidad="adjunto_ausencia", entidad_id=a.id,
        detalle=f"solicitud={s.id}; tipo={a.tipo_mime}; bytes={a.tamano}",
    )


def _meta(a: AdjuntoAusencia) -> dict:
    return {
        "id": a.id, "nombre": a.nombre, "tipo_mime": a.tipo_mime, "tamano": a.tamano,
        "sha256": a.sha256, "subido_por_id": a.subido_por_id,
        "subido_en": a.subido_en.isoformat() if a.subido_en else None,
    }


def _activos(db: Session, solicitud_id: int):
    return db.query(AdjuntoAusencia).filter(
        AdjuntoAusencia.solicitud_id == solicitud_id, AdjuntoAusencia.eliminado_en.is_(None),
    )


@router.post("/{solicitud_id}/adjuntos", status_code=201)
def subir_adjunto(
    solicitud_id: int,
    archivo: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = _acceso(db, current_user, solicitud_id, bloquear=True)
    if s.estado not in _ESTADOS_QUE_ADMITEN_SUBIDA:
        raise HTTPException(status_code=409, detail="Solo se puede adjuntar a una solicitud pendiente o aprobada.")
    if _activos(db, s.id).count() >= svc.MAX_ACTIVOS_POR_SOLICITUD:
        raise HTTPException(status_code=409, detail=f"Máximo {svc.MAX_ACTIVOS_POR_SOLICITUD} adjuntos por solicitud: borra uno para subir otro.")

    contenido = archivo.file.read(svc.MAX_BYTES + 1)
    if not contenido:
        raise HTTPException(status_code=422, detail="El archivo está vacío.")
    if len(contenido) > svc.MAX_BYTES:
        raise HTTPException(status_code=413, detail=f"El archivo supera el máximo de {svc.MAX_BYTES // (1024 * 1024)} MB.")
    mime = svc.detectar_tipo(contenido)
    if mime is None:
        raise HTTPException(status_code=415, detail="Solo se admiten archivos PDF, JPG o PNG.")
    if svc.tiene_contenido_activo(mime, contenido):
        raise HTTPException(status_code=422, detail="El PDF contiene contenido activo (scripts o archivos incrustados) y no se admite.")

    a = AdjuntoAusencia(
        solicitud_id=s.id, nombre=svc.nombre_seguro(archivo.filename, mime), tipo_mime=mime,
        tamano=len(contenido), sha256=hashlib.sha256(contenido).hexdigest(), contenido=contenido,
        subido_por_id=current_user["id"],
    )
    db.add(a)
    db.flush()
    _auditar(db, current_user, "ausencia.adjunto_subir", a, s)
    db.commit()
    db.refresh(a)
    out = _meta(a)
    if s.tipo == "licencia_medica":
        out["aviso"] = svc.AVISO_LICENCIA
    return out


@router.get("/{solicitud_id}/adjuntos")
def listar_adjuntos(
    solicitud_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = _acceso(db, current_user, solicitud_id)
    filas = _activos(db, s.id).order_by(AdjuntoAusencia.id).all()  # `contenido` es diferido: no se carga
    return [_meta(a) for a in filas]


def _adjunto(db: Session, s: SolicitudAusencia, adjunto_id: int, *, con_contenido: bool) -> AdjuntoAusencia:
    q = _activos(db, s.id).filter(AdjuntoAusencia.id == adjunto_id)
    if con_contenido:
        q = q.options(undefer(AdjuntoAusencia.contenido))
    a = q.first()
    if a is None:
        raise HTTPException(status_code=404, detail="Adjunto no encontrado.")
    return a


@router.get("/{solicitud_id}/adjuntos/{adjunto_id}")
def descargar_adjunto(
    solicitud_id: int,
    adjunto_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = _acceso(db, current_user, solicitud_id)
    a = _adjunto(db, s, adjunto_id, con_contenido=True)
    _auditar(db, current_user, "ausencia.adjunto_descargar", a, s)
    db.commit()
    return Response(
        content=a.contenido, media_type=a.tipo_mime,
        headers={
            "Content-Disposition": f'attachment; filename="{a.nombre}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Content-Security-Policy": "sandbox; default-src 'none'",
        },
    )


@router.delete("/{solicitud_id}/adjuntos/{adjunto_id}")
def borrar_adjunto(
    solicitud_id: int,
    adjunto_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = _acceso(db, current_user, solicitud_id, bloquear=True)
    a = _adjunto(db, s, adjunto_id, con_contenido=False)
    a.contenido = None
    a.eliminado_por_id = current_user["id"]
    a.eliminado_en = datetime.now(timezone.utc)
    _auditar(db, current_user, "ausencia.adjunto_borrar", a, s)
    db.commit()
    return {"id": a.id, "eliminado": True}
