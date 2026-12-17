# -*- coding: utf-8 -*-
"""
SESAES — Capacidades clínicas que trae CADA ESPECIALIDAD de fábrica.

Un profesional no necesita que el superadmin le "dé permiso" para hacer lo
propio de su profesión: un médico receta, emite justificativos y registra el
medicamento que suministra desde el primer día. Las reglas por especialidad en
base de datos (EspecialidadCapability, SA-11.2) quedan solo para AUTORIZACIONES
ADICIONALES y supervisadas — por ejemplo, enfermería, que no trae nada de
fábrica y requiere que un administrador lo autorice.

No todos los profesionales recetan: lo que se concede depende de la
especialidad. La regla mira la PRIMERA palabra con significado del nombre
normalizado (sin tildes ni mayúsculas, ignorando rellenos iniciales como
"Especialista en"), para cubrir variantes como "Medicina General" o
"Médico Cirujano", y descarta cargos que no son la profesión aunque la
mencionen: "Paramédico", "Higienista Dental", "Secretaría Dental",
"Estudiante en práctica – Medicina" o "Medicina Alternativa" no reciben nada.
Buscar fragmentos en CUALQUIER parte del texto (como hacía la versión
anterior) concedía receta a esos cargos. Una especialidad que no calza con
ninguna regla no recibe nada (fail-closed); para otorgarle algo, el superadmin
usa las autorizaciones adicionales.

Cambiar a un profesional hacia o desde una especialidad que prescribe es una
decisión del superadmin (ver admin.py), porque equivale a otorgar o quitar la
capacidad de recetar.

Lo de fábrica es solo el punto de partida: el superadmin puede retirar de una especialidad algo que
trae (queda registrado como regla inactiva en EspecialidadCapability) o agregarle lo que no trae, desde
Configuración > Capacidades clínicas. Para cambiar el punto de partida de TODAS las instalaciones, se edita
la tabla de reglas de este archivo.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.models.especialidad_capability import EspecialidadCapability
from app.rbac.clinical_capabilities import ClinicalCapability, normalizar_especialidad
from app.services.clinical_capabilities_service import resolver_capacidades_efectivas

_COMPLETAS = frozenset({
    ClinicalCapability.REGISTRAR_MEDICAMENTO_SUMINISTRADO.value,
    ClinicalCapability.EMITIR_RECETA.value,
    ClinicalCapability.ANULAR_RECETA.value,
    ClinicalCapability.REEMITIR_RECETA.value,
    ClinicalCapability.EMITIR_JUSTIFICATIVO.value,
    ClinicalCapability.ANULAR_JUSTIFICATIVO.value,
    ClinicalCapability.REEMITIR_JUSTIFICATIVO.value,
})
_SOLO_JUSTIFICATIVO = frozenset({
    ClinicalCapability.EMITIR_JUSTIFICATIVO.value,
    ClinicalCapability.ANULAR_JUSTIFICATIVO.value,
    ClinicalCapability.REEMITIR_JUSTIFICATIVO.value,
})

# Quien emite un tipo de documento parte pudiendo anularlo y reemitirlo. Esto solo se aplica mientras
# la especialidad no tenga una regla propia para esa acción (instalaciones anteriores a esta pantalla):
# en cuanto el superadmin la guarda, queda explícita y deja de seguirse a "emitir".
_ACCIONES_DE_DOCUMENTO = {
    ClinicalCapability.EMITIR_RECETA.value: (
        ClinicalCapability.ANULAR_RECETA.value, ClinicalCapability.REEMITIR_RECETA.value),
    ClinicalCapability.EMITIR_JUSTIFICATIVO.value: (
        ClinicalCapability.ANULAR_JUSTIFICATIVO.value, ClinicalCapability.REEMITIR_JUSTIFICATIVO.value),
}

# Capacidades que equivalen a prescribir: asignarlas o quitarlas es decisión del superadmin.
CAPACIDADES_DE_PRESCRIPCION = frozenset({
    ClinicalCapability.EMITIR_RECETA.value,
    ClinicalCapability.REGISTRAR_MEDICAMENTO_SUMINISTRADO.value,
})

_RE_PALABRA = re.compile(r"[a-z0-9]+")

# Palabras que no forman parte de la profesión y se ignoran al comienzo: "Especialista en Medicina Interna".
_RELLENO_INICIAL = frozenset({"especialista", "en", "de", "del", "la", "el", "los", "las", "y"})

# Si CUALQUIER palabra del nombre empieza así, el cargo no es la profesión (apoyo, administrativo,
# en formación o medicina no regulada) y no recibe nada de fábrica.
_EXCLUSIONES = (
    "paramedic", "higienist", "asistente", "auxiliar", "tecnic", "secretar", "administrativ",
    "estudiante", "alumn", "practicante", "alternativ", "complementari", "natur", "veterinari",
)

# (comienzos del nombre normalizado, capacidades que trae). Cada comienzo se compara con el INICIO del nombre.
_REGLAS: tuple[tuple[tuple[str, ...], frozenset[str]], ...] = (
    # Prescriben medicamentos.
    (("medicina", "medico", "odontolog", "dentista", "cirujano dentista", "otorrino", "psiquiatr", "pediatr",
      "ginecolog", "dermatolog", "traumatolog", "cardiolog", "oftalmolog", "urolog",
      "neurolog", "gastroenterolog", "endocrinolog", "reumatolog", "geriatr"), _COMPLETAS),
    # No prescriben, pero sí certifican su atención.
    (("psicolog", "kinesiolog", "nutri", "fonoaudiolog", "terapia ocupacional",
      "podolog", "matron", "trabajo social"), _SOLO_JUSTIFICATIVO),
    # Enfermería y cualquier otra especialidad: nada de fábrica.
)


def capacidades_por_defecto(especialidad: str | None) -> frozenset[str]:
    clave = normalizar_especialidad(especialidad)
    if not clave:
        return frozenset()
    palabras = _RE_PALABRA.findall(clave)
    while palabras and palabras[0] in _RELLENO_INICIAL:
        palabras.pop(0)
    if not palabras:
        return frozenset()
    if any(p.startswith(ex) for p in palabras for ex in _EXCLUSIONES):
        return frozenset()
    nombre = " ".join(palabras)
    for comienzos, capacidades in _REGLAS:
        if any(nombre.startswith(c) for c in comienzos):
            return capacidades
    return frozenset()


def prescribe(especialidad: str | None) -> bool:
    """True si la especialidad trae de fábrica la capacidad de recetar o registrar medicamento."""
    return bool(capacidades_por_defecto(especialidad) & CAPACIDADES_DE_PRESCRIPCION)


def capacidades_retiradas(especialidad: str | None, db: Session) -> frozenset[str]:
    """De lo que la especialidad trae de fábrica, lo que el superadmin le retiró (regla inactiva)."""
    clave = normalizar_especialidad(especialidad)
    de_fabrica = capacidades_por_defecto(clave)
    if not clave or not de_fabrica:
        return frozenset()
    filas = db.query(EspecialidadCapability.capability).filter(
        EspecialidadCapability.especialidad_normalizada == clave,
        EspecialidadCapability.activo.is_(False),
        EspecialidadCapability.capability.in_(de_fabrica),
    ).all()
    return frozenset(c for (c,) in filas)


def capacidades_efectivas_profesional(especialidad: str | None, db: Session) -> list[str]:
    """Lo que trae la especialidad de fábrica, menos lo retirado, más las autorizaciones adicionales vigentes."""
    vigentes_de_fabrica = capacidades_por_defecto(especialidad) - capacidades_retiradas(especialidad, db)
    efectivas = set(vigentes_de_fabrica) | set(resolver_capacidades_efectivas(especialidad, db))
    clave = normalizar_especialidad(especialidad)
    if clave:
        explicitas = {c for (c,) in db.query(EspecialidadCapability.capability).filter(
            EspecialidadCapability.especialidad_normalizada == clave).all()}
        for emitir, acciones in _ACCIONES_DE_DOCUMENTO.items():
            if emitir in efectivas:
                efectivas.update(a for a in acciones if a not in explicitas)
    return sorted(efectivas)
