# -*- coding: utf-8 -*-
"""
SESAES — Cierre del centro por rango: efectos sobre agenda, citas y avisos.

Reglas:
  · Se cierran solo los días hábiles (lunes a viernes) del rango que aún no estén cerrados.
  · Se cancelan TODAS las citas pendientes de esos días, de cualquier profesional.
  · Avisos (siempre por la cola de correo, nunca dentro de la petición):
      - un correo por estudiante afectado, con TODAS sus citas canceladas y cómo reagendar;
      - un correo por profesional activo: el cierre y, si las tiene, sus citas afectadas.
  · Solo el motivo PÚBLICO sale en avisos; el interno nunca.
  · Reabrir también avisa (a los profesionales y a los estudiantes cuyas citas se cancelaron).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.auditoria import describir_cita, registrar_evento_auditoria, registrar_evento_cita
from app.models.cierre_centro import CierreCentro
from app.models.cita import Cita
from app.models.dia_cerrado import DiaCerrado
from app.models.notificacion import Notificacion
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.services.correo_cola import encolar_correo

MAX_DIAS_CIERRE = 120
ETIQUETA_TIPO = {"feriado": "feriado", "receso": "receso", "mantencion": "mantención"}


def marca_cancelacion(cierre_id: int) -> str:
    return f"Cierre del centro #{cierre_id}"


def dias_habiles(desde: date, hasta: date) -> list[date]:
    dias, d = [], desde
    while d <= hasta:
        if d.weekday() < 5:
            dias.append(d)
        d += timedelta(days=1)
    return dias


def _rango_texto(desde: date, hasta: date) -> str:
    return desde.isoformat() if desde == hasta else f"{desde.isoformat()} al {hasta.isoformat()}"


def _profesionales_a_avisar(db: Session) -> list[tuple[Profesional, Usuario]]:
    filas = (
        db.query(Profesional, Usuario)
        .join(Usuario, Usuario.id == Profesional.usuario_id)
        .filter(Usuario.activo.is_(True))
        .order_by(Profesional.id)
        .all()
    )
    return [(p, u) for p, u in filas if u.correo]


def crear_cierre(
    db: Session, actor: dict, *, desde: date, hasta: date, tipo: str,
    motivo_publico: str, motivo_interno: str | None,
) -> dict:
    """Crea el cierre y todos sus efectos en la sesión actual. No hace commit."""
    candidatos = dias_habiles(desde, hasta)
    ya = {f for (f,) in db.query(DiaCerrado.fecha).filter(
        DiaCerrado.fecha >= desde.isoformat(), DiaCerrado.fecha <= hasta.isoformat()).all()}
    nuevos = [d for d in candidatos if d.isoformat() not in ya]

    cierre = CierreCentro(desde=desde, hasta=hasta, tipo=tipo, motivo_publico=motivo_publico,
                          motivo_interno=motivo_interno, creado_por_id=actor["id"])
    db.add(cierre)
    db.flush()
    for d in nuevos:
        db.add(DiaCerrado(fecha=d.isoformat(), motivo=motivo_publico, creado_por=actor["id"], cierre_id=cierre.id))

    fechas_nuevas = [d.isoformat() for d in nuevos]
    citas = db.query(Cita).filter(Cita.fecha.in_(fechas_nuevas), Cita.estado == "pendiente") \
        .order_by(Cita.fecha, Cita.hora).all() if fechas_nuevas else []

    por_estudiante: dict[int, list[Cita]] = defaultdict(list)
    por_profesional: dict[int, list[Cita]] = defaultdict(list)
    for cita in citas:
        cita.estado = "cancelada"
        cita.cancelada_por_admin = True
        cita.motivo_cancelacion = f"{marca_cancelacion(cierre.id)}: {motivo_publico}"
        registrar_evento_cita(
            db, actor, "Canceló cita", cita=cita,
            detalle=f"{describir_cita(cita)}. Estado: pendiente → cancelada. Motivo: centro cerrado ({motivo_publico}).",
        )
        por_estudiante[cita.estudiante_id].append(cita)
        por_profesional[cita.profesional_id].append(cita)

    rango = _rango_texto(desde, hasta)
    etiqueta = ETIQUETA_TIPO[tipo]
    ids_correo: list[int] = []

    for est_id, lista in por_estudiante.items():
        db.add(Notificacion(
            usuario_id=est_id, tipo="cancelacion",
            mensaje=(f"Tu(s) cita(s) del centro cerrado ({rango}) fueron canceladas. "
                     "Puedes reagendar cuando quieras desde tu dashboard."),
        ))
        est = db.get(Usuario, est_id)
        if est and est.correo:
            detalle = "\n".join(f"- {c.fecha} a las {c.hora}" for c in lista)
            ids_correo.append(encolar_correo(
                db, est.correo, "SESAES — Tus citas fueron canceladas (centro cerrado)",
                (f"El centro permanecerá cerrado ({etiqueta}) del {rango}. Motivo: {motivo_publico}.\n\n"
                 f"Se cancelaron tus citas:\n{detalle}\n\n"
                 "Puedes reagendar cuando quieras desde tu dashboard."),
                tipo="cancelacion", referencia_id=lista[0].id).id)

    for prof, usuario in _profesionales_a_avisar(db):
        propias = por_profesional.get(prof.id, [])
        cuerpo = (f"El centro permanecerá cerrado ({etiqueta}) del {rango}. Motivo: {motivo_publico}.\n")
        if propias:
            cuerpo += f"\nSe cancelaron {len(propias)} cita(s) tuyas:\n" + \
                "\n".join(f"- {c.fecha} a las {c.hora}" for c in propias) + "\nLos estudiantes ya fueron avisados."
        else:
            cuerpo += "\nNo tienes citas pendientes en esas fechas."
        ids_correo.append(encolar_correo(
            db, usuario.correo, "SESAES — El centro permanecerá cerrado", cuerpo,
            tipo="cierre_centro", referencia_id=cierre.id).id)

    registrar_evento_auditoria(
        db, actor, "Cerró el centro por rango", entidad="cierre_centro", entidad_id=cierre.id,
        detalle=f"{rango} ({tipo}); días cerrados={len(nuevos)}; ya cerrados={len(candidatos) - len(nuevos)}; "
                f"citas canceladas={len(citas)}",
    )
    return {"cierre": cierre, "dias_cerrados": len(nuevos), "dias_ya_cerrados": len(candidatos) - len(nuevos),
            "citas_canceladas": len(citas), "estudiantes_avisados": len(por_estudiante),
            "ids_correo": ids_correo}


def reabrir_cierre(db: Session, actor: dict, cierre: CierreCentro, *, hoy: date, ahora) -> dict:
    """
    Reabre los días FUTUROS del cierre (los ya transcurridos quedan como ocurrieron) y avisa.
    Las citas canceladas no se restauran: se invita a reagendar. No hace commit.
    """
    futuros = db.query(DiaCerrado).filter(
        DiaCerrado.cierre_id == cierre.id, DiaCerrado.fecha >= hoy.isoformat()).all()
    for d in futuros:
        db.delete(d)
    cierre.estado = "reabierto"
    cierre.reabierto_por_id = actor["id"]
    cierre.reabierto_en = ahora

    afectados = db.query(Cita.estudiante_id).filter(
        Cita.motivo_cancelacion.like(f"{marca_cancelacion(cierre.id)}:%")).distinct().all()
    rango = _rango_texto(cierre.desde, cierre.hasta)
    ids_correo: list[int] = []
    for (est_id,) in afectados:
        db.add(Notificacion(usuario_id=est_id, tipo="info",
                            mensaje=f"El centro vuelve a atender ({rango}). Ya puedes reagendar tu cita desde tu dashboard."))
        est = db.get(Usuario, est_id)
        if est and est.correo:
            ids_correo.append(encolar_correo(
                db, est.correo, "SESAES — Ya puedes reagendar tu cita",
                f"El centro vuelve a atender ({rango}). Si tu cita fue cancelada por el cierre, "
                "puedes reagendarla cuando quieras desde tu dashboard.",
                tipo="info", referencia_id=cierre.id).id)
    for _, usuario in _profesionales_a_avisar(db):
        ids_correo.append(encolar_correo(
            db, usuario.correo, "SESAES — El centro vuelve a atender",
            f"Se reabrió el cierre del centro ({rango}). La agenda vuelve a estar disponible.",
            tipo="cierre_centro", referencia_id=cierre.id).id)
    registrar_evento_auditoria(db, actor, "Reabrió un cierre del centro", entidad="cierre_centro",
                               entidad_id=cierre.id, detalle=f"{rango}; días reabiertos={len(futuros)}")
    return {"dias_reabiertos": len(futuros), "estudiantes_avisados": len(afectados), "ids_correo": ids_correo}
