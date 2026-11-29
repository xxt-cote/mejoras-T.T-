# -*- coding: utf-8 -*-
"""
SESAES — Efecto de una ausencia sobre las citas ya agendadas.

Al bloquearse la agenda (ver fechas_con_ausencia_aprobada) no se pueden crear citas nuevas,
pero pueden existir citas pendientes dentro del período. Aquí se encuentran y, si quien
resuelve lo decide, se cancelan avisando a cada estudiante.

PRIVACIDAD: el aviso al estudiante dice solo que el profesional no atenderá esa fecha.
Nunca menciona el tipo de ausencia (una licencia médica es un dato de salud).
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.auditoria import describir_cita, registrar_evento_cita
from app.models.ausencia import SolicitudAusencia
from app.models.cita import Cita
from app.models.notificacion import Notificacion
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.services.correo_cola import encolar_correo


def profesional_de(db: Session, usuario_id: int) -> Optional[Profesional]:
    return db.query(Profesional).filter(Profesional.usuario_id == usuario_id).first()


def citas_afectadas(db: Session, s: SolicitudAusencia) -> list[Cita]:
    """Citas PENDIENTES del profesional dentro del período de la ausencia."""
    prof = profesional_de(db, s.usuario_id)
    if prof is None:
        return []
    return db.query(Cita).filter(
        Cita.profesional_id == prof.id,
        Cita.estado == "pendiente",
        Cita.fecha >= s.desde.isoformat(),
        Cita.fecha <= s.hasta.isoformat(),
    ).order_by(Cita.fecha, Cita.hora).all()


def detalle_citas(db: Session, citas: list[Cita]) -> list[dict]:
    salida = []
    for c in citas:
        est = db.get(Usuario, c.estudiante_id)
        salida.append({"cita_id": c.id, "fecha": c.fecha, "hora": c.hora,
                       "estudiante": est.nombre if est else "—"})
    return salida


def cancelar_citas_afectadas(
    db: Session, actor: dict, s: SolicitudAusencia, citas: list[Cita],
) -> list[int]:
    """
    Cancela las citas, deja una fila de auditoría por cita, crea la notificación en pantalla
    y encola el correo del estudiante. Devuelve los ids de correo_log a despachar.
    No hace commit.
    """
    prof = profesional_de(db, s.usuario_id)
    nombre_prof = prof.nombre if prof else "el profesional"
    ids_correo: list[int] = []
    for cita in citas:
        cita.estado = "cancelada"
        cita.cancelada_por_admin = True
        cita.motivo_cancelacion = f"El profesional no atenderá el {cita.fecha}."
        registrar_evento_cita(
            db, actor, "Canceló cita", cita=cita,
            detalle=f"{describir_cita(cita)}. Estado: pendiente → cancelada. Motivo: ausencia del profesional.",
        )
        db.add(Notificacion(
            usuario_id=cita.estudiante_id,
            mensaje=(f"Tu cita del {cita.fecha} fue cancelada: el profesional no atenderá esa fecha. "
                     "Puedes reagendar cuando quieras desde tu dashboard."),
            tipo="cancelacion",
        ))
        est = db.get(Usuario, cita.estudiante_id)
        if est and est.correo:
            log = encolar_correo(
                db, est.correo, "SESAES — Tu cita fue cancelada",
                (f"Tu cita del {cita.fecha} a las {cita.hora} con {nombre_prof} fue cancelada porque "
                 "el profesional no atenderá esa fecha. Puedes reagendar cuando quieras desde tu dashboard."),
                tipo="cancelacion", referencia_id=cita.id,
            )
            ids_correo.append(log.id)
    return ids_correo
