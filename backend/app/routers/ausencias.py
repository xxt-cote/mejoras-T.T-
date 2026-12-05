# -*- coding: utf-8 -*-
"""
SESAES — Ausencias del personal (vacaciones, permisos, licencias médicas y faltas).

Quién hace qué:
  · El profesional solicita, retira (si sigue pendiente) y anula (si aprobada y aún
    no comienza). No edita una solicitud ya presentada.
  · Resuelve el SUPERADMIN o un ADMIN con `ausencias.resolver` asignado, dentro de su
    alcance por especialidad. Nadie resuelve su propia solicitud.
  · Nada se borra: se retira o se anula, con motivo, autor y auditoría.
  · La licencia médica rige de inmediato; quien resuelve la confirma después.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.orm import Session, sessionmaker

from app.auditoria import registrar_evento_auditoria
from app.auth_dependencies import get_current_user
from app.database import get_db
from app.models.ausencia import FeriadoNacional, FichaLaboral, SolicitudAusencia
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.rbac.admin_authorization import tiene_permiso_admin_en_especialidad, tiene_permiso_efectivo
from app.rbac.dependencies import require_effective_permission
from app.rbac.permissions import Permission
from app.rbac.roles import Role, normalizar_rol
from app.services import ausencias_agenda_service as agenda_svc
from app.services import ausencias_service as svc
from app.services import avisos_ausencias_service as avisos_svc
from app.services.correo_cola import despachar_pendientes
from app.services.ausencias_reglas import Regimen, tipos_para, CATALOGO
from app.tiempo import ahora_local

router = APIRouter(prefix="/ausencias", tags=["ausencias"])

_Motivo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]
_MotivoOpcional = Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]]


class SolicitudIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tipo: str
    desde: date
    hasta: date
    medio_dia: bool = False
    fecha_del_hecho: Optional[date] = None
    folio_licencia: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=40)]] = None
    motivo: _MotivoOpcional = None


class FaltaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    usuario_id: int
    desde: date
    hasta: date
    motivo: _MotivoOpcional = None


class MotivoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motivo: _Motivo


class AprobarIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motivo: _MotivoOpcional = None
    # Qué hacer con las citas pendientes del profesional dentro del período. Si las hay y
    # no se indica, la aprobación se detiene (409) y se muestra la lista: la decisión es explícita.
    citas_afectadas: Optional[Literal["cancelar", "mantener"]] = None


class FichaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    regimen: Optional[str] = None
    fecha_ingreso: Optional[date] = None
    anios_previos: int = 0
    jornada_con_sabado: bool = False


class FeriadoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fecha: date
    nombre: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]


# ── Helpers ───────────────────────────────────────────────────────────────

def _hoy() -> date:
    return ahora_local().date()


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _especialidad_de(db: Session, usuario_id: int) -> Optional[str]:
    p = db.query(Profesional).filter(Profesional.usuario_id == usuario_id).first()
    return p.especialidad if p else None


def _puede_resolver(db: Session, actor: dict, solicitante_id: int) -> bool:
    """Capacidad efectiva + alcance por especialidad del solicitante."""
    if not tiene_permiso_efectivo(db, actor, Permission.AUSENCIAS_RESOLVER):
        return False
    if normalizar_rol(actor.get("rol")) is Role.SUPERADMIN:
        return True
    esp = _especialidad_de(db, solicitante_id)
    # Sin especialidad conocida solo resuelve el SUPERADMIN (fail-closed).
    return esp is not None and tiene_permiso_admin_en_especialidad(
        db, actor.get("id"), Permission.AUSENCIAS_RESOLVER, esp
    )


def _consulta_solicitud(db: Session, solicitud_id: int, bloquear: bool):
    q = db.query(SolicitudAusencia).filter(SolicitudAusencia.id == solicitud_id)
    if bloquear:
        # SELECT … FOR UPDATE: dos resolutores que actúan a la vez sobre la misma solicitud se
        # serializan (el segundo espera y ve el estado ya cambiado → 409, no una segunda aprobación con
        # citas canceladas y correos duplicados). populate_existing evita leer un estado viejo en memoria.
        # En SQLite (solo pruebas) FOR UPDATE se omite.
        q = q.with_for_update().populate_existing()
    return q


def _cargar(db: Session, solicitud_id: int, bloquear: bool = False) -> SolicitudAusencia:
    s = _consulta_solicitud(db, solicitud_id, bloquear).first()
    if s is None:
        raise HTTPException(status_code=404, detail="Solicitud no encontrada.")
    return s


def _bloquear_persona(db: Session, usuario_id: int) -> None:
    """Serializa las altas de ausencias de una misma persona (evita dos solicitudes simultáneas que se solapen)."""
    db.query(Usuario).filter(Usuario.id == usuario_id).with_for_update().first()


def _exigir_resolutor(db: Session, actor: dict, s: SolicitudAusencia) -> None:
    if s.usuario_id == actor["id"]:
        raise HTTPException(status_code=403, detail="No puedes resolver tu propia solicitud.")
    if not _puede_resolver(db, actor, s.usuario_id):
        # 404 y no 403: no revelar la existencia de solicitudes fuera del alcance.
        raise HTTPException(status_code=404, detail="Solicitud no encontrada.")


def _auditar(db: Session, actor: dict, accion: str, s: SolicitudAusencia) -> None:
    # Solo tipo y estado: el motivo puede contener datos de salud y no va a la auditoría.
    registrar_evento_auditoria(
        db, actor, accion, entidad="solicitud_ausencia", entidad_id=s.id,
        detalle=f"tipo={s.tipo}; estado={s.estado}",
    )


def _nombre(db: Session, usuario_id: Optional[int]) -> Optional[str]:
    if usuario_id is None:
        return None
    u = db.get(Usuario, usuario_id)
    return u.nombre if u else None


def _nombre_tipo(s: SolicitudAusencia) -> str:
    return CATALOGO[svc.TipoAusencia(s.tipo)].nombre if s.tipo in svc.TIPOS_LEGALES else (
        "Licencia médica" if s.tipo == svc.TIPO_LICENCIA else "Falta"
    )


def _salida(db: Session, s: SolicitudAusencia, *, con_solicitante: bool = False) -> dict:
    nombre_tipo = _nombre_tipo(s)
    out = {
        "id": s.id, "tipo": s.tipo, "tipo_nombre": nombre_tipo,
        "desde": s.desde.isoformat(), "hasta": s.hasta.isoformat(), "dias": s.dias,
        "medio_dia": bool(s.medio_dia), "estado": s.estado, "motivo": s.motivo,
        "folio_licencia": s.folio_licencia, "advertencias": list(s.advertencias or []),
        "regimen_aplicado": s.regimen_aplicado,
        "fecha_solicitud": s.fecha_solicitud.isoformat() if s.fecha_solicitud else None,
        "fecha_resolucion": s.fecha_resolucion.isoformat() if s.fecha_resolucion else None,
        "motivo_resolucion": s.motivo_resolucion,
        "motivo_anulacion": s.motivo_anulacion,
        "confirmada": s.confirmada_en is not None,
    }
    if con_solicitante:
        out["solicitante"] = {"usuario_id": s.usuario_id, "nombre": _nombre(db, s.usuario_id),
                              "especialidad": _especialidad_de(db, s.usuario_id)}
    return out


# ── Solicitante (profesional) ─────────────────────────────────────────────

@router.get("/tipos")
def tipos_disponibles(
    current_user: dict = Depends(require_effective_permission(Permission.AUSENCIAS_SOLICITAR_PROPIAS)),
    db: Session = Depends(get_db),
):
    regimen = svc.regimen_de(svc.ficha_de(db, current_user["id"]))
    reglas = tipos_para(regimen) if regimen else list(CATALOGO.values())
    return {
        "regimen": regimen.value if regimen else None,
        "aviso": None if regimen else svc.AVISO_SIN_REGIMEN,
        "tipos": [{"tipo": r.tipo.value, "nombre": r.nombre, "base_legal": r.base_legal,
                   "unidad": r.unidad, "dias": r.dias, "requiere_respaldo": r.requiere_respaldo,
                   "desde_el_hecho": r.desde_el_hecho} for r in reglas]
                + [{"tipo": svc.TIPO_LICENCIA, "nombre": "Licencia médica", "base_legal": "",
                    "unidad": "corridos", "dias": None, "requiere_respaldo": True,
                    "desde_el_hecho": False}],
    }


@router.post("", status_code=201)
def solicitar(
    datos: SolicitudIn,
    fondo: BackgroundTasks,
    current_user: dict = Depends(require_effective_permission(Permission.AUSENCIAS_SOLICITAR_PROPIAS)),
    db: Session = Depends(get_db),
):
    if datos.tipo == svc.TIPO_FALTA:
        raise HTTPException(status_code=422, detail="Las faltas las registra quien administra el centro.")
    if datos.tipo == svc.TIPO_LICENCIA and not datos.folio_licencia:
        raise HTTPException(status_code=422, detail="Indica el folio de la licencia médica.")
    if datos.tipo == svc.TIPO_LICENCIA and datos.motivo:
        # La licencia la autoriza el sistema de salud: aquí solo se registra su recepción.
        # Nunca se guarda diagnóstico ni motivo.
        raise HTTPException(status_code=422, detail="No registres diagnóstico ni motivo en una licencia médica: solo el folio y las fechas.")
    hoy = _hoy()
    ev = svc.evaluar(db, current_user["id"], datos.tipo, datos.desde, datos.hasta, hoy=hoy,
                     medio_dia=datos.medio_dia, fecha_del_hecho=datos.fecha_del_hecho)
    if not ev["valida"]:
        raise HTTPException(status_code=422, detail={"errores": ev["errores"], "advertencias": ev["advertencias"]})
    _bloquear_persona(db, current_user["id"])
    es_licencia = datos.tipo == svc.TIPO_LICENCIA
    cruzadas = svc.solapadas(db, current_user["id"], datos.desde, datos.hasta)
    if es_licencia:
        # La licencia la autoriza el sistema de salud y no se puede «rechazar» por coincidir con otra
        # ausencia (enfermarse durante unas vacaciones es justo el caso): se registra y se avisa a quien
        # resuelve para que reprograme lo que corresponda. Solo otra licencia en las mismas fechas es un duplicado.
        if any(c.tipo == svc.TIPO_LICENCIA for c in cruzadas):
            raise HTTPException(status_code=409, detail="Ya registraste una licencia médica en esas fechas.")
        if cruzadas:
            ev["advertencias"].append(
                "La licencia se solapa con otra ausencia ya solicitada o aprobada en esas fechas "
                f"({len(cruzadas)}). Quien resuelve deberá reprogramarla."
            )
    elif cruzadas:
        raise HTTPException(status_code=409, detail="Ya tienes una ausencia pendiente o aprobada en esas fechas.")

    s = SolicitudAusencia(
        usuario_id=current_user["id"], tipo=datos.tipo, desde=datos.desde, hasta=datos.hasta,
        dias=ev["dias"], medio_dia=datos.medio_dia, fecha_del_hecho=datos.fecha_del_hecho,
        folio_licencia=datos.folio_licencia if es_licencia else None, motivo=datos.motivo,
        estado="aprobada" if es_licencia else "pendiente",  # la licencia rige de inmediato
        regimen_aplicado=ev["regimen"], advertencias=ev["advertencias"],
        creado_por_id=current_user["id"],
    )
    db.add(s)
    db.flush()
    _auditar(db, current_user, "ausencia.licencia_registrar" if es_licencia else "ausencia.solicitar", s)
    ids_correo = avisos_svc.avisar_solicitud_nueva(db, s, _nombre_tipo(s))
    db.commit()
    _despachar(fondo, db, ids_correo)
    db.refresh(s)
    out = _salida(db, s)
    if es_licencia:
        # La licencia rige de inmediato: se avisa cuántas citas quedan afectadas, sin cancelarlas
        # (quien resuelve decide). La agenda ya no ofrece horas nuevas en esas fechas.
        out["citas_afectadas"] = len(agenda_svc.citas_afectadas(db, s))
    return out


@router.get("/mias")
def mis_ausencias(
    current_user: dict = Depends(require_effective_permission(Permission.AUSENCIAS_SOLICITAR_PROPIAS)),
    db: Session = Depends(get_db),
):
    filas = db.query(SolicitudAusencia).filter(SolicitudAusencia.usuario_id == current_user["id"]) \
        .order_by(SolicitudAusencia.desde.desc(), SolicitudAusencia.id.desc()).all()
    return [_salida(db, s) for s in filas]


@router.post("/{solicitud_id}/retirar")
def retirar(
    solicitud_id: int,
    current_user: dict = Depends(require_effective_permission(Permission.AUSENCIAS_SOLICITAR_PROPIAS)),
    db: Session = Depends(get_db),
):
    s = _cargar(db, solicitud_id, bloquear=True)
    if s.usuario_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Solicitud no encontrada.")
    if s.estado != "pendiente":
        raise HTTPException(status_code=409, detail="Solo se puede retirar una solicitud pendiente.")
    s.estado = "retirada"
    _auditar(db, current_user, "ausencia.retirar", s)
    db.commit()
    return _salida(db, s)


@router.post("/{solicitud_id}/anular")
def anular(
    solicitud_id: int,
    datos: MotivoIn,
    fondo: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Anula una ausencia aprobada. El dueño solo antes de que comience; quien resuelve, siempre."""
    s = _cargar(db, solicitud_id, bloquear=True)
    es_dueno = s.usuario_id == current_user["id"]
    if es_dueno:
        if not tiene_permiso_efectivo(db, current_user, Permission.AUSENCIAS_SOLICITAR_PROPIAS):
            raise HTTPException(status_code=403, detail="No tienes permiso para acceder a este recurso.")
        if s.estado == "aprobada" and s.desde <= _hoy():
            raise HTTPException(
                status_code=409,
                detail="La ausencia ya comenzó: solicita a quien administra el centro el reintegro o la anulación.",
            )
    elif not _puede_resolver(db, current_user, s.usuario_id):
        raise HTTPException(status_code=404, detail="Solicitud no encontrada.")
    if s.estado != "aprobada":
        raise HTTPException(status_code=409, detail="Solo se puede anular una ausencia aprobada.")
    s.estado = "anulada"
    s.anulado_por_id = current_user["id"]
    s.anulado_en = _ahora()
    s.motivo_anulacion = datos.motivo
    _auditar(db, current_user, "ausencia.anular", s)
    ids_correo = avisos_svc.avisar_anulacion(db, s, _nombre_tipo(s), current_user["id"])
    db.commit()
    _despachar(fondo, db, ids_correo)
    return _salida(db, s)


# ── Quien resuelve (superadmin o admin con ausencias.resolver) ────────────

@router.get("/gestion")
def listar_para_resolver(
    estado: Optional[str] = Query(default="pendiente"),
    current_user: dict = Depends(require_effective_permission(Permission.AUSENCIAS_RESOLVER)),
    db: Session = Depends(get_db),
):
    if estado is not None and estado not in ("pendiente", "aprobada", "rechazada", "retirada", "anulada", "todas"):
        raise HTTPException(status_code=422, detail="Estado inválido.")
    q = db.query(SolicitudAusencia).filter(SolicitudAusencia.usuario_id != current_user["id"])
    if estado and estado != "todas":
        q = q.filter(SolicitudAusencia.estado == estado)
    filas = q.order_by(SolicitudAusencia.desde.asc(), SolicitudAusencia.id.asc()).limit(500).all()
    return [_salida(db, s, con_solicitante=True) for s in filas
            if _puede_resolver(db, current_user, s.usuario_id)]


def _despachar(fondo: BackgroundTasks, db: Session, ids: list[int]) -> None:
    if ids:
        fondo.add_task(despachar_pendientes, sessionmaker(bind=db.get_bind()), ids)


@router.post("/{solicitud_id}/aprobar")
def aprobar(
    solicitud_id: int,
    datos: AprobarIn,
    fondo: BackgroundTasks,
    current_user: dict = Depends(require_effective_permission(Permission.AUSENCIAS_RESOLVER)),
    db: Session = Depends(get_db),
):
    s = _cargar(db, solicitud_id, bloquear=True)
    _exigir_resolutor(db, current_user, s)
    if s.estado != "pendiente":
        raise HTTPException(status_code=409, detail="Solo se puede resolver una solicitud pendiente.")
    afectadas = agenda_svc.citas_afectadas(db, s)
    if afectadas and datos.citas_afectadas is None:
        raise HTTPException(status_code=409, detail={
            "codigo": "citas_afectadas",
            "mensaje": (f"El profesional tiene {len(afectadas)} cita(s) pendiente(s) en esas fechas. "
                        "Indica si se cancelan (con aviso a los estudiantes) o se mantienen."),
            "citas": agenda_svc.detalle_citas(db, afectadas),
        })
    s.estado = "aprobada"
    s.resuelto_por_id = current_user["id"]
    s.fecha_resolucion = _ahora()
    s.motivo_resolucion = datos.motivo
    ids_correo: list[int] = []
    if afectadas and datos.citas_afectadas == "cancelar":
        ids_correo = agenda_svc.cancelar_citas_afectadas(db, current_user, s, afectadas)
    _auditar(db, current_user, "ausencia.aprobar", s)
    db.commit()
    _despachar(fondo, db, ids_correo)
    out = _salida(db, s, con_solicitante=True)
    out["citas_canceladas"] = len(afectadas) if datos.citas_afectadas == "cancelar" else 0
    out["citas_pendientes_sin_cancelar"] = len(afectadas) if datos.citas_afectadas == "mantener" else 0
    return out


@router.get("/{solicitud_id}/citas-afectadas")
def ver_citas_afectadas(
    solicitud_id: int,
    current_user: dict = Depends(require_effective_permission(Permission.AUSENCIAS_RESOLVER)),
    db: Session = Depends(get_db),
):
    s = _cargar(db, solicitud_id)
    _exigir_resolutor(db, current_user, s)
    return {"citas": agenda_svc.detalle_citas(db, agenda_svc.citas_afectadas(db, s))}


@router.post("/{solicitud_id}/cancelar-citas")
def cancelar_citas(
    solicitud_id: int,
    fondo: BackgroundTasks,
    current_user: dict = Depends(require_effective_permission(Permission.AUSENCIAS_RESOLVER)),
    db: Session = Depends(get_db),
):
    """Cancela las citas pendientes dentro de una ausencia ya aprobada (licencia, falta o 'mantener')."""
    s = _cargar(db, solicitud_id, bloquear=True)
    _exigir_resolutor(db, current_user, s)
    if s.estado != "aprobada":
        raise HTTPException(status_code=409, detail="Solo aplica a una ausencia aprobada.")
    afectadas = agenda_svc.citas_afectadas(db, s)
    ids_correo = agenda_svc.cancelar_citas_afectadas(db, current_user, s, afectadas)
    registrar_evento_auditoria(db, current_user, "ausencia.cancelar_citas", entidad="solicitud_ausencia",
                               entidad_id=s.id, detalle=f"citas_canceladas={len(afectadas)}")
    db.commit()
    _despachar(fondo, db, ids_correo)
    return {"citas_canceladas": len(afectadas)}


@router.post("/{solicitud_id}/rechazar")
def rechazar(
    solicitud_id: int,
    datos: MotivoIn,
    current_user: dict = Depends(require_effective_permission(Permission.AUSENCIAS_RESOLVER)),
    db: Session = Depends(get_db),
):
    s = _cargar(db, solicitud_id, bloquear=True)
    _exigir_resolutor(db, current_user, s)
    if s.estado != "pendiente":
        raise HTTPException(status_code=409, detail="Solo se puede resolver una solicitud pendiente.")
    s.estado = "rechazada"
    s.resuelto_por_id = current_user["id"]
    s.fecha_resolucion = _ahora()
    s.motivo_resolucion = datos.motivo
    _auditar(db, current_user, "ausencia.rechazar", s)
    db.commit()
    return _salida(db, s, con_solicitante=True)


@router.post("/{solicitud_id}/confirmar")
def confirmar_licencia(
    solicitud_id: int,
    current_user: dict = Depends(require_effective_permission(Permission.AUSENCIAS_RESOLVER)),
    db: Session = Depends(get_db),
):
    s = _cargar(db, solicitud_id, bloquear=True)
    _exigir_resolutor(db, current_user, s)
    if s.tipo != svc.TIPO_LICENCIA or s.estado != "aprobada":
        raise HTTPException(status_code=409, detail="Solo se confirma una licencia médica vigente.")
    if s.confirmada_en is not None:
        raise HTTPException(status_code=409, detail="La licencia ya fue confirmada.")
    s.confirmada_por_id = current_user["id"]
    s.confirmada_en = _ahora()
    _auditar(db, current_user, "ausencia.confirmar_licencia", s)
    db.commit()
    return _salida(db, s, con_solicitante=True)


@router.post("/faltas", status_code=201)
def registrar_falta(
    datos: FaltaIn,
    current_user: dict = Depends(require_effective_permission(Permission.AUSENCIAS_RESOLVER)),
    db: Session = Depends(get_db),
):
    if datos.usuario_id == current_user["id"]:
        raise HTTPException(status_code=403, detail="No puedes registrarte una falta a ti mismo.")
    objetivo = db.get(Usuario, datos.usuario_id)
    if objetivo is None:
        raise HTTPException(status_code=404, detail="Persona no encontrada.")
    if normalizar_rol(objetivo.rol) is Role.ESTUDIANTE:
        raise HTTPException(status_code=422, detail="Solo se registran faltas del personal del centro.")
    if not _puede_resolver(db, current_user, datos.usuario_id):
        raise HTTPException(status_code=404, detail="Persona no encontrada.")
    ev = svc.evaluar(db, datos.usuario_id, svc.TIPO_FALTA, datos.desde, datos.hasta, hoy=_hoy())
    if not ev["valida"]:
        raise HTTPException(status_code=422, detail={"errores": ev["errores"], "advertencias": ev["advertencias"]})
    _bloquear_persona(db, datos.usuario_id)
    if svc.hay_solapamiento(db, datos.usuario_id, datos.desde, datos.hasta):
        raise HTTPException(status_code=409, detail="La persona ya tiene una ausencia pendiente o aprobada en esas fechas.")
    s = SolicitudAusencia(
        usuario_id=datos.usuario_id, tipo=svc.TIPO_FALTA, desde=datos.desde, hasta=datos.hasta,
        dias=ev["dias"], motivo=datos.motivo, estado="aprobada", advertencias=ev["advertencias"],
        creado_por_id=current_user["id"], resuelto_por_id=current_user["id"], fecha_resolucion=_ahora(),
    )
    db.add(s)
    db.flush()
    _auditar(db, current_user, "ausencia.registrar_falta", s)
    db.commit()
    db.refresh(s)
    out = _salida(db, s, con_solicitante=True)
    out["citas_afectadas"] = len(agenda_svc.citas_afectadas(db, s))
    return out


# ── Ficha laboral (solo superadmin) ───────────────────────────────────────

def _ficha_salida(f: Optional[FichaLaboral], usuario_id: int) -> dict:
    return {
        "usuario_id": usuario_id,
        "regimen": f.regimen if f else None,
        "fecha_ingreso": f.fecha_ingreso.isoformat() if f and f.fecha_ingreso else None,
        "anios_previos": f.anios_previos if f else 0,
        "jornada_con_sabado": bool(f.jornada_con_sabado) if f else False,
    }


@router.get("/ficha/{usuario_id}")
def ver_ficha(
    usuario_id: int,
    current_user: dict = Depends(require_effective_permission(Permission.ROLES_GESTIONAR)),
    db: Session = Depends(get_db),
):
    if db.get(Usuario, usuario_id) is None:
        raise HTTPException(status_code=404, detail="Persona no encontrada.")
    return _ficha_salida(svc.ficha_de(db, usuario_id), usuario_id)


@router.put("/ficha/{usuario_id}")
def guardar_ficha(
    usuario_id: int,
    datos: FichaIn,
    current_user: dict = Depends(require_effective_permission(Permission.ROLES_GESTIONAR)),
    db: Session = Depends(get_db),
):
    if db.get(Usuario, usuario_id) is None:
        raise HTTPException(status_code=404, detail="Persona no encontrada.")
    if datos.regimen is not None and datos.regimen not in {r.value for r in Regimen}:
        raise HTTPException(status_code=422, detail="Régimen laboral inválido.")
    if not 0 <= datos.anios_previos <= 60:
        raise HTTPException(status_code=422, detail="Años previos fuera de rango.")
    f = svc.ficha_de(db, usuario_id)
    if f is None:
        f = FichaLaboral(usuario_id=usuario_id)
        db.add(f)
    f.regimen = datos.regimen
    f.fecha_ingreso = datos.fecha_ingreso
    f.anios_previos = datos.anios_previos
    f.jornada_con_sabado = datos.jornada_con_sabado
    f.actualizada_por_id = current_user["id"]
    registrar_evento_auditoria(db, current_user, "ausencia.ficha_laboral", entidad="ficha_laboral",
                               entidad_id=usuario_id, detalle=f"regimen={datos.regimen or 'sin_definir'}")
    db.commit()
    return _ficha_salida(f, usuario_id)


# ── Calendario de feriados ────────────────────────────────────────────────

@router.get("/feriados")
def listar_feriados(
    anio: int = Query(ge=2000, le=2100),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    filas = db.query(FeriadoNacional).filter(
        FeriadoNacional.fecha >= date(anio, 1, 1), FeriadoNacional.fecha <= date(anio, 12, 31)
    ).order_by(FeriadoNacional.fecha).all()
    return [{"id": f.id, "fecha": f.fecha.isoformat(), "nombre": f.nombre} for f in filas]


@router.post("/feriados", status_code=201)
def agregar_feriado(
    datos: FeriadoIn,
    current_user: dict = Depends(require_effective_permission(Permission.CONFIGURACION_GESTIONAR)),
    db: Session = Depends(get_db),
):
    if db.query(FeriadoNacional.id).filter(FeriadoNacional.fecha == datos.fecha).first():
        raise HTTPException(status_code=409, detail="Esa fecha ya está en el calendario.")
    f = FeriadoNacional(fecha=datos.fecha, nombre=datos.nombre)
    db.add(f)
    db.flush()
    registrar_evento_auditoria(db, current_user, "ausencia.feriado_agregar", entidad="feriado_nacional",
                               entidad_id=f.id, detalle=f"fecha={datos.fecha.isoformat()}")
    db.commit()
    return {"id": f.id, "fecha": f.fecha.isoformat(), "nombre": f.nombre}


@router.delete("/feriados/{feriado_id}")
def quitar_feriado(
    feriado_id: int,
    current_user: dict = Depends(require_effective_permission(Permission.CONFIGURACION_GESTIONAR)),
    db: Session = Depends(get_db),
):
    f = db.get(FeriadoNacional, feriado_id)
    if f is None:
        raise HTTPException(status_code=404, detail="Feriado no encontrado.")
    registrar_evento_auditoria(db, current_user, "ausencia.feriado_quitar", entidad="feriado_nacional",
                               entidad_id=f.id, detalle=f"fecha={f.fecha.isoformat()}")
    db.delete(f)
    db.commit()
    return {"ok": True}
