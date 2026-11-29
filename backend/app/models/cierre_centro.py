# -*- coding: utf-8 -*-
"""
SESAES — Cierre del centro por rango de fechas.

Un cierre agrupa los DiaCerrado (uno por día hábil) que genera, para poder mostrarlo,
avisar y REABRIRLO como una sola operación. La agenda sigue decidiendo por DiaCerrado.

motivo_publico: lo único que viaja en correos y notificaciones.
motivo_interno: solo lo ve quien administra; nunca sale en un aviso.
"""

from sqlalchemy import CheckConstraint, Column, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.sql import func

from app.database import Base

TIPOS_CIERRE = ("feriado", "receso", "mantencion")


class CierreCentro(Base):
    __tablename__ = "cierre_centro"
    __table_args__ = (
        CheckConstraint("tipo IN ('feriado', 'receso', 'mantencion')", name="ck_cierre_centro_tipo"),
        CheckConstraint("estado IN ('vigente', 'reabierto')", name="ck_cierre_centro_estado"),
        CheckConstraint("hasta >= desde", name="ck_cierre_centro_fechas"),
    )

    id = Column(Integer, primary_key=True, index=True)
    desde = Column(Date, nullable=False)
    hasta = Column(Date, nullable=False)
    tipo = Column(String(16), nullable=False)
    motivo_publico = Column(String(200), nullable=False)
    motivo_interno = Column(Text, nullable=True)
    estado = Column(String(12), nullable=False, default="vigente")
    creado_por_id = Column(Integer, ForeignKey("usuario.id"), nullable=False)
    creado_en = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    reabierto_por_id = Column(Integer, ForeignKey("usuario.id"), nullable=True)
    reabierto_en = Column(DateTime(timezone=True), nullable=True)
