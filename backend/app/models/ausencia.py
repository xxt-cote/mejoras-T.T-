# -*- coding: utf-8 -*-
"""
SESAES — Ausencias del personal: ficha laboral, feriados y solicitudes.

  ficha_laboral    : régimen laboral de cada persona. NULL = "sin definir": el sistema
                     NO lo supone; registra la solicitud, avisa a quien resuelve y no
                     calcula derechos que no puede confirmar.
  feriado_nacional : calendario de feriados (dato administrable, no código).
  solicitud_ausencia : vacaciones, permisos, licencias médicas y faltas.

Las solicitudes nunca se borran: se retiran (antes de resolverse) o se anulan
(después de aprobadas), con motivo y autor.
"""

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Column, Date, DateTime, Float, ForeignKey,
    Integer, LargeBinary, String, Text,
)
from sqlalchemy.orm import deferred
from sqlalchemy.sql import func

from app.database import Base

ESTADOS_SOLICITUD = ("pendiente", "aprobada", "rechazada", "retirada", "anulada")
TIPOS_REGISTRO = ("licencia_medica", "falta")


class FichaLaboral(Base):
    __tablename__ = "ficha_laboral"
    __table_args__ = (
        CheckConstraint(
            "regimen IS NULL OR regimen IN ('codigo_trabajo', 'estatuto_administrativo', 'honorarios')",
            name="ck_ficha_laboral_regimen",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuario.id"), nullable=False, unique=True, index=True)
    regimen = Column(String(32), nullable=True)
    fecha_ingreso = Column(Date, nullable=True)
    anios_previos = Column(Integer, nullable=False, default=0)
    jornada_con_sabado = Column(Boolean, nullable=False, default=False)
    actualizada_por_id = Column(Integer, ForeignKey("usuario.id"), nullable=True)
    actualizada_en = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class FeriadoNacional(Base):
    __tablename__ = "feriado_nacional"

    id = Column(Integer, primary_key=True, index=True)
    fecha = Column(Date, nullable=False, unique=True, index=True)
    nombre = Column(String(120), nullable=False)


class SolicitudAusencia(Base):
    __tablename__ = "solicitud_ausencia"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('pendiente', 'aprobada', 'rechazada', 'retirada', 'anulada')",
            name="ck_solicitud_ausencia_estado",
        ),
        CheckConstraint("hasta >= desde", name="ck_solicitud_ausencia_fechas"),
    )

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuario.id"), nullable=False, index=True)
    tipo = Column(String(48), nullable=False)
    desde = Column(Date, nullable=False)
    hasta = Column(Date, nullable=False)
    dias = Column(Float, nullable=False)
    medio_dia = Column(Boolean, nullable=False, default=False)
    fecha_del_hecho = Column(Date, nullable=True)
    folio_licencia = Column(String(40), nullable=True)
    motivo = Column(Text, nullable=True)
    estado = Column(String(16), nullable=False, default="pendiente", index=True)
    regimen_aplicado = Column(String(32), nullable=True)
    advertencias = Column(JSON, nullable=False, default=list)

    creado_por_id = Column(Integer, ForeignKey("usuario.id"), nullable=False)
    fecha_solicitud = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    resuelto_por_id = Column(Integer, ForeignKey("usuario.id"), nullable=True)
    fecha_resolucion = Column(DateTime(timezone=True), nullable=True)
    motivo_resolucion = Column(Text, nullable=True)

    confirmada_por_id = Column(Integer, ForeignKey("usuario.id"), nullable=True)
    confirmada_en = Column(DateTime(timezone=True), nullable=True)

    anulado_por_id = Column(Integer, ForeignKey("usuario.id"), nullable=True)
    anulado_en = Column(DateTime(timezone=True), nullable=True)
    motivo_anulacion = Column(Text, nullable=True)


class AdjuntoAusencia(Base):
    """Respaldo OPCIONAL de una solicitud (PDF, JPG o PNG). Nunca es requisito para solicitar.

    El archivo vive en la base (el disco del servidor es efímero). Al borrarlo se elimina el
    contenido y se conservan solo los metadatos, la huella y quién y cuándo lo borró.
    """
    __tablename__ = "adjunto_ausencia"
    __table_args__ = (CheckConstraint("tamano > 0", name="ck_adjunto_ausencia_tamano"),)

    id = Column(Integer, primary_key=True, index=True)
    solicitud_id = Column(Integer, ForeignKey("solicitud_ausencia.id"), nullable=False, index=True)
    nombre = Column(String(120), nullable=False)
    tipo_mime = Column(String(40), nullable=False)
    tamano = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    contenido = deferred(Column(LargeBinary, nullable=True))  # NULL = borrado
    subido_por_id = Column(Integer, ForeignKey("usuario.id"), nullable=False)
    subido_en = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    eliminado_por_id = Column(Integer, ForeignKey("usuario.id"), nullable=True)
    eliminado_en = Column(DateTime(timezone=True), nullable=True)
