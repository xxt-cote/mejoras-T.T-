# -*- coding: utf-8 -*-
"""
SESAES — Cola de correos con envío en segundo plano.

`simular_envio_correo` (routers/correos.py) envía por SMTP DENTRO de la petición, con
hasta 10 s de espera por mensaje: un aviso a muchos destinatarios dejaría la pantalla
colgada. Aquí la petición solo REGISTRA los correos (filas de correo_log pendientes) y
una tarea en segundo plano los envía después de responder.

Estado de una fila de correo_log:
  enviado=False y error_envio vacío  → pendiente de envío
  enviado=True                       → enviado
  enviado=False y error_envio lleno  → falló (el error queda visible en el panel "Correos")

Cada correo se intenta INTENTOS_ENVIO veces. Un fallo de SMTP nunca revierte la acción de negocio que lo originó.
"""

from __future__ import annotations

import time
from typing import Callable, Iterable, Optional

from sqlalchemy.orm import Session

from app.models.correo_log import CorreoLog

INTENTOS_ENVIO = 2
PAUSA_REINTENTO_SEG = 1.0


def encolar_correo(
    db: Session, destinatario: str, asunto: str, cuerpo: str,
    tipo: str = "info", referencia_id: Optional[int] = None,
) -> CorreoLog:
    """Registra el correo como pendiente. No envía ni hace commit (lo hace quien llama)."""
    log = CorreoLog(
        destinatario=destinatario, asunto=asunto, cuerpo=cuerpo,
        enviado=False, error_envio=None, tipo=tipo, referencia_id=referencia_id,
    )
    db.add(log)
    db.flush()
    return log


def despachar_pendientes(session_factory: Callable[[], Session], ids: Iterable[int]) -> None:
    """Envía los correos pendientes `ids` con una sesión propia (tarea en segundo plano)."""
    from app.routers.correos import _enviar_smtp  # import tardío: evita ciclos con los routers

    ids = list(ids)
    if not ids:
        return
    db = session_factory()
    try:
        pendientes = db.query(CorreoLog).filter(
            CorreoLog.id.in_(ids), CorreoLog.enviado.is_(False), CorreoLog.error_envio.is_(None),
        ).all()
        for log in pendientes:
            for intento in range(INTENTOS_ENVIO):
                exito, error = _enviar_smtp(log.destinatario, log.asunto, log.cuerpo)
                if exito:
                    break
                if intento + 1 < INTENTOS_ENVIO:
                    time.sleep(PAUSA_REINTENTO_SEG)
            log.enviado = exito
            log.error_envio = error
            db.commit()  # uno por uno: si el proceso cae, lo ya enviado queda marcado
    finally:
        db.close()
