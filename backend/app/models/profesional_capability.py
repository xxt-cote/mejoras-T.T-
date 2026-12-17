# -*- coding: utf-8 -*-
"""
SESAES — Excepciones de capacidad clínica por PERSONA.

La especialidad define lo que puede hacer cada profesional (EspecialidadCapability). Esta tabla guarda solo
las diferencias de una persona respecto de su especialidad: `permitido=True` le autoriza algo que su
especialidad no tiene; `permitido=False` se lo retira. Sin fila, la persona hereda de la especialidad.
Solo las gestiona el superadmin.
"""

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.sql import func

from app.database import Base


class ProfesionalCapability(Base):
    __tablename__ = "profesional_capability"
    __table_args__ = (UniqueConstraint("profesional_id", "capability", name="uq_profesional_capability"),)

    id = Column(Integer, primary_key=True, index=True)
    profesional_id = Column(Integer, ForeignKey("profesional.id"), nullable=False, index=True)
    capability = Column(String, nullable=False)       # valor de ClinicalCapability
    permitido = Column(Boolean, nullable=False)       # sin default: quien crea la excepción decide
    vence_en = Column(Date, nullable=True)            # opcional: hasta ese día (inclusive) rige la excepción
    motivo = Column(String(200), nullable=True)       # opcional
    creado_por_id = Column(Integer, ForeignKey("usuario.id"), nullable=False)
    creado_en = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
