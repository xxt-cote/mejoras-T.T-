# -*- coding: utf-8 -*-
"""
SESAES — Avisos a quien resuelve ausencias (superadmin o admin con `ausencias.resolver`).

Se avisa cuando (1) entra una solicitud nueva o se registra una licencia, y (2) alguien anula
una ausencia ya aprobada. Cada destinatario recibe una notificación en pantalla y un correo
(en la cola de segundo plano). Un fallo de correo nunca revierte la acción de negocio.

Privacidad: el aviso NO incluye motivo ni diagnóstico (puede contener datos de salud);
solo quién, tipo, fechas y días.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.models.ausencia import SolicitudAusencia
from app.models.notificacion import Notificacion
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.rbac.admin_authorization import tiene_permiso_admin_en_especialidad, tiene_permiso_efectivo
from app.rbac.permissions import Permission
from app.rbac.roles import Role, normalizar_rol
from app.services.correo_cola import encolar_correo


def destinatarios_resolutores(db: Session, solicitante_id: int, excluir_id: int | None = None) -> list[Usuario]:
    """Usuarios activos que pueden resolver una ausencia de `solicitante_id` (misma regla que /aprobar)."""
    prof = db.query(Profesional).filter(Profesional.usuario_id == solicitante_id).first()
    esp = prof.especialidad if prof else None
    candidatos = db.query(Usuario).filter(
        Usuario.activo.is_(True), Usuario.rol.in_([Role.SUPERADMIN.value, Role.ADMIN.value])
    ).order_by(Usuario.id).all()
    salida: list[Usuario] = []
    for u in candidatos:
        if u.id == excluir_id or u.id == solicitante_id:
            continue
        actor = {"id": u.id, "rol": u.rol}
        if not tiene_permiso_efectivo(db, actor, Permission.AUSENCIAS_RESOLVER):
            continue
        if normalizar_rol(u.rol) is not Role.SUPERADMIN:
            # Sin especialidad conocida solo resuelve el SUPERADMIN (fail-closed).
            if esp is None or not tiene_permiso_admin_en_especialidad(db, u.id, Permission.AUSENCIAS_RESOLVER, esp):
                continue
        salida.append(u)
    return salida


def _rango(desde: date, hasta: date) -> str:
    return desde.isoformat() if desde == hasta else f"{desde.isoformat()} al {hasta.isoformat()}"


def _avisar(db: Session, destinatarios: list[Usuario], s: SolicitudAusencia, *,
            asunto: str, cuerpo: str, mensaje: str, tipo_correo: str) -> list[int]:
    ids: list[int] = []
    for u in destinatarios:
        db.add(Notificacion(usuario_id=u.id, mensaje=mensaje, tipo="info"))
        if u.correo:
            ids.append(encolar_correo(db, u.correo, asunto, cuerpo, tipo=tipo_correo, referencia_id=s.id).id)
    return ids


def avisar_solicitud_nueva(db: Session, s: SolicitudAusencia, nombre_tipo: str) -> list[int]:
    """Solicitud pendiente o licencia registrada. No hace commit; devuelve ids de correo a despachar."""
    quien = db.get(Usuario, s.usuario_id)
    nombre = quien.nombre if quien else "Un profesional"
    rango = _rango(s.desde, s.hasta)
    es_licencia = s.estado == "aprobada"
    if es_licencia:
        asunto = "SESAES — Licencia médica registrada"
        cuerpo = (f"{nombre} registró una licencia médica ({rango}; {s.dias:g} día(s)). Rige de inmediato.\n\n"
                  "Revisa en «Ausencias» las citas afectadas para decidir si se cancelan o se reprograman.")
        mensaje = f"{nombre} registró una licencia médica ({rango}). Revisa las citas afectadas."
    else:
        asunto = "SESAES — Nueva solicitud de ausencia"
        cuerpo = (f"{nombre} solicitó {nombre_tipo.lower()} ({rango}; {s.dias:g} día(s)).\n\n"
                  "Está pendiente: apruébala o recházala desde «Ausencias» en el panel de administración.")
        mensaje = f"Nueva solicitud de {nombre_tipo.lower()} de {nombre} ({rango}), pendiente de resolver."
    return _avisar(db, destinatarios_resolutores(db, s.usuario_id), s, asunto=asunto, cuerpo=cuerpo,
                   mensaje=mensaje, tipo_correo="ausencia_nueva")


def avisar_anulacion(db: Session, s: SolicitudAusencia, nombre_tipo: str, actor_id: int) -> list[int]:
    """Se anuló una ausencia aprobada. No avisa a quien anuló. No hace commit."""
    quien = db.get(Usuario, s.usuario_id)
    nombre = quien.nombre if quien else "Un profesional"
    rango = _rango(s.desde, s.hasta)
    por_dueno = s.anulado_por_id == s.usuario_id
    origen = f"{nombre} anuló" if por_dueno else "Se anuló"
    asunto = "SESAES — Ausencia aprobada anulada"
    cuerpo = (f"{origen} la ausencia aprobada de {nombre}: {nombre_tipo.lower()} ({rango}).\n\n"
              "El profesional vuelve a quedar disponible en esas fechas; revisa «Ausencias» si hay algo que ajustar.")
    mensaje = f"{origen} la ausencia aprobada de {nombre} ({nombre_tipo.lower()}, {rango})."
    return _avisar(db, destinatarios_resolutores(db, s.usuario_id, excluir_id=actor_id), s,
                   asunto=asunto, cuerpo=cuerpo, mensaje=mensaje, tipo_correo="ausencia_anulada")
