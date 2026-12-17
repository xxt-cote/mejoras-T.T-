# -*- coding: utf-8 -*-
"""
SESAES — Administración de capacidades clínicas por especialidad.

Es la contraparte de administración de SA-11.2: define QUÉ documentos y
registros puede emitir un profesional según su especialidad (receta,
justificativo, medicamento suministrado...). Quien lo gestiona es quien
tiene el permiso `configuracion.gestionar` (hoy, SUPERADMIN). Cada especialidad parte con lo propio de su
profesión (capacidades_por_defecto.py), y el superadmin puede retirarlo o agregar lo que falte.

  GET /admin/capacidades-clinicas            catálogo + especialidades + reglas vigentes
  PUT /admin/capacidades-clinicas/{clave}    reemplaza las capacidades de UNA especialidad

Cada especialidad trae de fábrica lo propio de su profesión (ver
capacidades_por_defecto.py): un médico no necesita autorización. Todo se puede
ajustar aquí: se AGREGAN autorizaciones (por ejemplo, enfermería) y se RETIRA lo
que la especialidad traía (queda como regla inactiva; la fila no se borra).

Reglas (las mismas de SA-11.2, fail-closed):
  - la clave de especialidad es SIEMPRE la normalizada (normalizar_especialidad);
  - solo se aceptan capacidades del catálogo ClinicalCapability;
  - una capacidad desmarcada queda como regla inactiva (no se borra la fila),
    así queda el historial de que existió.
"""

from collections import Counter
from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.orm import Session

from app.auditoria import registrar_evento_auditoria
from app.auth_dependencies import get_current_user
from app.database import get_db
from app.models.especialidad_capability import EspecialidadCapability
from app.models.profesional import Profesional
from app.models.profesional_capability import ProfesionalCapability
from app.rbac.clinical_capabilities import (
    ClinicalCapability,
    es_capability_valida,
    normalizar_especialidad,
)
from app.rbac.permissions import Permission, has_permission
from app.rbac.roles import Role, normalizar_rol
from app.services.capacidades_personales import aplicar_excepciones, excepciones_de, vigente
from app.services.documento_clinico_service import nombre_profesional
from app.tiempo import ahora_local
from app.services.capacidades_por_defecto import (
    capacidades_efectivas_profesional,
    capacidades_por_defecto,
    capacidades_retiradas,
)

router = APIRouter(prefix="/admin/capacidades-clinicas", tags=["admin-capacidades-clinicas"])

# Texto para la pantalla de administración. Solo figura lo que hoy cambia algo en el sistema: documentos
# (receta y justificativo, con emitir, anular y reemitir) y el registro del medicamento suministrado, que NO
# es un documento sino un dato de la atención.
CATALOGO_CAPACIDADES = [
    (ClinicalCapability.EMITIR_RECETA, "Emitir receta",
     "Emitir recetas con folio y código de verificación."),
    (ClinicalCapability.ANULAR_RECETA, "Anular receta",
     "Anular una receta emitida por la persona; queda el motivo y se avisa al estudiante."),
    (ClinicalCapability.REEMITIR_RECETA, "Reemitir receta",
     "Emitir una receta en reemplazo de una anulada; queda vinculada a la anterior."),
    (ClinicalCapability.EMITIR_JUSTIFICATIVO, "Emitir justificativo",
     "Emitir justificativos de atención y reposo (sin diagnóstico)."),
    (ClinicalCapability.ANULAR_JUSTIFICATIVO, "Anular justificativo",
     "Anular un justificativo emitido por la persona; queda el motivo y se avisa al estudiante."),
    (ClinicalCapability.REEMITIR_JUSTIFICATIVO, "Reemitir justificativo",
     "Emitir un justificativo en reemplazo de uno anulado; queda vinculado al anterior."),
    (ClinicalCapability.REGISTRAR_MEDICAMENTO_SUMINISTRADO, "Registrar medicamento suministrado",
     "Registrar el medicamento entregado durante la atención (no es un documento)."),
]
_GRUPO = {  # capacidad -> (grupo, documento, acción) para armar la matriz de la pantalla
    ClinicalCapability.EMITIR_RECETA.value: ("documento", "receta", "emitir"),
    ClinicalCapability.ANULAR_RECETA.value: ("documento", "receta", "anular"),
    ClinicalCapability.REEMITIR_RECETA.value: ("documento", "receta", "reemitir"),
    ClinicalCapability.EMITIR_JUSTIFICATIVO.value: ("documento", "justificativo", "emitir"),
    ClinicalCapability.ANULAR_JUSTIFICATIVO.value: ("documento", "justificativo", "anular"),
    ClinicalCapability.REEMITIR_JUSTIFICATIVO.value: ("documento", "justificativo", "reemitir"),
    ClinicalCapability.REGISTRAR_MEDICAMENTO_SUMINISTRADO.value: ("registro", None, "registrar"),
}
_VISIBLES = frozenset(_GRUPO)


class CapacidadesIn(BaseModel):
    capacidades: list[str]


def _exigir_gestion(current_user: dict) -> None:
    # Por ahora solo el superadmin. Si más adelante se delega a administradores, será una decisión aparte.
    if normalizar_rol(current_user.get("rol")) is not Role.SUPERADMIN or not has_permission(
        current_user, Permission.CONFIGURACION_GESTIONAR
    ):
        raise HTTPException(status_code=403, detail="No tienes permiso para administrar las capacidades clínicas.")


def _persona(prof: Profesional, de_la_especialidad: list[str], excs: list[ProfesionalCapability], hoy: date) -> dict:
    return {
        "id": prof.id,
        "nombre": nombre_profesional(prof),
        "tiene_registro": bool((prof.registro_profesional or "").strip()),
        "capacidades": aplicar_excepciones(de_la_especialidad, excs, hoy),
        "excepciones": [
            {
                "capability": e.capability, "permitido": e.permitido, "motivo": e.motivo,
                "vence_en": e.vence_en.isoformat() if e.vence_en else None, "vigente": vigente(e, hoy),
            }
            for e in excs if e.capability in _VISIBLES
        ],
    }


def _especialidades(db: Session) -> list[dict]:
    """Une las especialidades de los profesionales con las que ya tienen reglas."""
    nombres: dict[str, Counter] = {}
    conteo: Counter = Counter()
    personas: dict[str, list[Profesional]] = {}
    for prof in db.query(Profesional).order_by(Profesional.id).all():
        esp = prof.especialidad
        clave = normalizar_especialidad(esp)
        if not clave:
            continue
        nombres.setdefault(clave, Counter())[(esp or "").strip()] += 1
        conteo[clave] += 1
        personas.setdefault(clave, []).append(prof)
    excepciones: dict[int, list[ProfesionalCapability]] = {}
    for exc in db.query(ProfesionalCapability).order_by(ProfesionalCapability.capability).all():
        excepciones.setdefault(exc.profesional_id, []).append(exc)
    hoy = ahora_local().date()
    for (clave,) in db.query(EspecialidadCapability.especialidad_normalizada).distinct().all():
        nombres.setdefault(clave, Counter())

    salida = []
    for clave in sorted(nombres):
        visible = nombres[clave].most_common(1)[0][0] if nombres[clave] else clave.title()
        efectivas = capacidades_efectivas_profesional(clave, db)
        salida.append({
            "clave": clave,
            "nombre": visible,
            "profesionales": conteo.get(clave, 0),
            "incluidas": sorted(capacidades_por_defecto(clave)),     # de fábrica (punto de partida)
            "retiradas": sorted(capacidades_retiradas(clave, db)),   # de fábrica, pero retiradas por el superadmin
            "capacidades": efectivas,
            "personas": [_persona(p, efectivas, excepciones.get(p.id, []), hoy) for p in personas.get(clave, [])],
        })
    return salida


@router.get("")
def listar_capacidades(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _exigir_gestion(current_user)
    return {
        "catalogo": [
            {
                "valor": c.value, "nombre": n, "descripcion": d,
                "grupo": _GRUPO[c.value][0], "documento": _GRUPO[c.value][1], "accion": _GRUPO[c.value][2],
            }
            for c, n, d in CATALOGO_CAPACIDADES
        ],
        "especialidades": _especialidades(db),
    }


@router.put("/{clave}")
def actualizar_capacidades(
    clave: str,
    datos: CapacidadesIn,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _exigir_gestion(current_user)

    if normalizar_especialidad(clave) != clave:
        raise HTTPException(status_code=400, detail="Especialidad no válida.")
    deseadas = set(datos.capacidades)
    desconocidas = sorted(c for c in deseadas if not es_capability_valida(c) or c not in _VISIBLES)
    if desconocidas:
        raise HTTPException(status_code=400, detail=f"Capacidad desconocida: {', '.join(desconocidas)}.")

    de_fabrica = capacidades_por_defecto(clave)
    antes = set(capacidades_efectivas_profesional(clave, db))
    reglas = {
        r.capability: r
        for r in db.query(EspecialidadCapability).filter(EspecialidadCapability.especialidad_normalizada == clave).all()
    }
    for c in ClinicalCapability:
        quiere = c.value in deseadas
        regla = reglas.get(c.value)
        if regla:
            regla.activo = quiere
        elif quiere and c.value not in de_fabrica:
            db.add(EspecialidadCapability(especialidad_normalizada=clave, capability=c.value, activo=True))
        elif not quiere and (c.value in de_fabrica or _GRUPO[c.value][2] in ("anular", "reemitir")):
            # Retira lo que la especialidad traía: la regla inactiva lo deja registrado. Anular y reemitir
            # quedan siempre explícitos para que dejen de seguir a «emitir».
            db.add(EspecialidadCapability(especialidad_normalizada=clave, capability=c.value, activo=False))

    otorgadas = sorted(deseadas - antes)
    retiradas = sorted(antes - deseadas)
    registrar_evento_auditoria(
        db, current_user, "Administrador cambió las capacidades clínicas de una especialidad",
        entidad="especialidad_capability", entidad_id=None,
        detalle=f"{clave}: +[{', '.join(otorgadas)}] -[{', '.join(retiradas)}]",
    )
    db.commit()
    return next(e for e in _especialidades(db) if e["clave"] == clave)


class ExcepcionIn(BaseModel):
    capability: str
    permitido: bool
    vence_en: Optional[date] = None
    motivo: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]] = None


class ExcepcionesIn(BaseModel):
    excepciones: list[ExcepcionIn] = Field(default_factory=list, max_length=20)


@router.put("/profesionales/{profesional_id}")
def actualizar_excepciones_de_persona(
    profesional_id: int,
    datos: ExcepcionesIn,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Reemplaza las excepciones de UNA persona. Solo se guarda lo que difiere de su especialidad."""
    _exigir_gestion(current_user)
    prof = db.get(Profesional, profesional_id)
    if prof is None:
        raise HTTPException(status_code=404, detail="Profesional no encontrado.")
    hoy = ahora_local().date()

    vistas: set[str] = set()
    for e in datos.excepciones:
        if e.capability not in _VISIBLES:
            raise HTTPException(status_code=400, detail=f"Capacidad desconocida: {e.capability}.")
        if e.capability in vistas:
            raise HTTPException(status_code=400, detail=f"Capacidad repetida: {e.capability}.")
        vistas.add(e.capability)
        if e.vence_en is not None and e.vence_en < hoy:
            raise HTTPException(status_code=400, detail="La fecha de término no puede ser anterior a hoy.")

    de_la_especialidad = set(capacidades_efectivas_profesional(prof.especialidad, db))
    antes = set(aplicar_excepciones(de_la_especialidad, excepciones_de(db, prof.id), hoy))
    # Solo cuentan las diferencias reales: autorizar lo que la especialidad ya da, o retirar lo que no da, no es excepción.
    reales = {e.capability: e for e in datos.excepciones if e.permitido != (e.capability in de_la_especialidad)}

    existentes = {r.capability: r for r in excepciones_de(db, prof.id)}
    for cap, fila in existentes.items():
        if cap not in reales:
            db.delete(fila)
    for cap, e in reales.items():
        fila = existentes.get(cap)
        if fila is None:
            fila = ProfesionalCapability(profesional_id=prof.id, capability=cap, creado_por_id=current_user["id"])
            db.add(fila)
        fila.permitido = e.permitido
        fila.vence_en = e.vence_en
        fila.motivo = e.motivo or None
        fila.creado_por_id = current_user["id"]
    db.flush()

    despues = set(aplicar_excepciones(de_la_especialidad, excepciones_de(db, prof.id), hoy))
    registrar_evento_auditoria(
        db, current_user, "Administrador cambió las excepciones clínicas de una persona",
        entidad="profesional_capability", entidad_id=prof.id,
        detalle=f"profesional {prof.id}: +[{', '.join(sorted(despues - antes))}] -[{', '.join(sorted(antes - despues))}]",
    )
    db.commit()
    return _persona(prof, sorted(de_la_especialidad), excepciones_de(db, prof.id), hoy)
