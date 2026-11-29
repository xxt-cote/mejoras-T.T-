# -*- coding: utf-8 -*-
"""
SESAES — Reglas legales de vacaciones (feriado) y permisos del personal.

Módulo PURO: no toca la base de datos, no lee el reloj y no conoce el
calendario de feriados (se lo entregan por parámetro). Así cada regla se puede
revisar y probar de forma aislada, y el calendario de feriados nacionales queda
como DATO administrable, no como código.

Base legal vigente a noviembre de 2026 (verificar con la Unidad de Personas
antes de aplicar a casos reales; este módulo no reemplaza asesoría jurídica):

  Código del Trabajo (CT)
    · art. 67   feriado anual de 15 días hábiles tras más de un año de servicio
    · art. 68   feriado progresivo: con 10 años de trabajo (para uno o más
                empleadores; solo se hacen valer hasta 10 años de empleadores
                anteriores), un día adicional por cada tres nuevos años
    · art. 69   el sábado se considera siempre inhábil para el feriado
    · art. 70   feriado continuo; el exceso sobre 10 días hábiles se puede
                fraccionar de común acuerdo
    · art. 66   permiso por fallecimiento (Ley 21.441; fuero Ley 21.797,
                publicada el 07-02-2026)
    · art. 66 bis  permiso para exámenes preventivos (Ley 20.769)
    · art. 195  permiso por nacimiento o adopción
    · art. 207 bis  permiso por matrimonio o acuerdo de unión civil (Ley 20.764)

  Estatuto Administrativo (EA, Ley 18.834)
    · arts. 102 a 107  feriado de 15 / 20 / 25 días hábiles según años de
                       servicio (menos de 15 / 15 a menos de 20 / 20 o más);
                       el sábado no es día hábil (art. 103 inc. 2)
    · art. 104 bis     los permisos del art. 66 del CT también rigen
    · art. 109         permiso con goce por motivos particulares: hasta 6 días
                       hábiles por año calendario (fraccionable en días o
                       medios días)
    · art. 110         permiso sin goce: hasta 6 meses por año calendario

El régimen aplicable a cada persona (CT, EA u honorarios) depende de su vínculo
con la institución. El sistema NO lo adivina: lo declara la ficha laboral.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from typing import Collection, Optional


class Regimen(str, Enum):
    CODIGO_TRABAJO = "codigo_trabajo"
    ESTATUTO_ADMINISTRATIVO = "estatuto_administrativo"
    HONORARIOS = "honorarios"  # sin feriado ni permisos legales de dependiente


class TipoAusencia(str, Enum):
    FERIADO_LEGAL = "feriado_legal"
    PERMISO_ADMINISTRATIVO = "permiso_administrativo"
    PERMISO_SIN_GOCE = "permiso_sin_goce"
    FALLECIMIENTO_HIJO = "fallecimiento_hijo"
    FALLECIMIENTO_CONYUGE = "fallecimiento_conyuge"
    FALLECIMIENTO_HIJO_EN_GESTACION = "fallecimiento_hijo_en_gestacion"
    FALLECIMIENTO_PADRE_MADRE_HERMANO = "fallecimiento_padre_madre_hermano"
    NACIMIENTO_ADOPCION = "nacimiento_adopcion"
    MATRIMONIO_AUC = "matrimonio_auc"
    EXAMEN_PREVENTIVO = "examen_preventivo"


HABILES = "habiles"
CORRIDOS = "corridos"
MEDIO_DIA = "medio_dia"

_DEPENDIENTES = frozenset({Regimen.CODIGO_TRABAJO, Regimen.ESTATUTO_ADMINISTRATIVO})


@dataclass(frozen=True)
class ReglaAusencia:
    tipo: TipoAusencia
    nombre: str
    base_legal: str
    unidad: str                      # HABILES | CORRIDOS | MEDIO_DIA
    dias: Optional[float]            # duración fija; None = depende de otros datos
    regimenes: frozenset
    con_goce: bool = True
    adicional_al_feriado: bool = False
    tope_anual: Optional[float] = None
    requiere_respaldo: bool = False  # certificado u otro documento
    desde_el_hecho: bool = False     # se hace efectivo desde el día del hecho
    nota: str = ""


CATALOGO: dict[TipoAusencia, ReglaAusencia] = {
    r.tipo: r
    for r in (
        ReglaAusencia(
            TipoAusencia.FERIADO_LEGAL, "Feriado legal (vacaciones)",
            "CT arts. 67-70 / EA arts. 102-107", HABILES, None,
            _DEPENDIENTES,
            nota="El derecho es irrenunciable (CT art. 5). La institución puede "
                 "acordar la FECHA según necesidades del servicio, no negar el "
                 "descanso. Preferentemente en primavera o verano.",
        ),
        ReglaAusencia(
            TipoAusencia.PERMISO_ADMINISTRATIVO, "Permiso administrativo (motivos particulares)",
            "EA art. 109", HABILES, None,
            frozenset({Regimen.ESTATUTO_ADMINISTRATIVO}),
            tope_anual=6,
            nota="Hasta 6 días hábiles por año calendario, fraccionables en días "
                 "o medios días.",
        ),
        ReglaAusencia(
            TipoAusencia.PERMISO_SIN_GOCE, "Permiso sin goce de remuneraciones",
            "EA art. 110", CORRIDOS, None,
            frozenset({Regimen.ESTATUTO_ADMINISTRATIVO}),
            con_goce=False,
            nota="Tope legal: hasta 6 meses por año calendario. Lo concede la "
                 "autoridad; el sistema solo registra la solicitud.",
        ),
        ReglaAusencia(
            TipoAusencia.FALLECIMIENTO_HIJO, "Fallecimiento de un hijo",
            "CT art. 66 (Ley 21.441)", CORRIDOS, 10, _DEPENDIENTES,
            adicional_al_feriado=True, requiere_respaldo=True, desde_el_hecho=True,
            nota="No compensable en dinero. Fuero laboral de un mes desde el "
                 "fallecimiento (Ley 21.797, 2026).",
        ),
        ReglaAusencia(
            TipoAusencia.FALLECIMIENTO_CONYUGE, "Fallecimiento del cónyuge o conviviente civil",
            "CT art. 66 (Ley 21.441)", CORRIDOS, 7, _DEPENDIENTES,
            adicional_al_feriado=True, requiere_respaldo=True, desde_el_hecho=True,
            nota="No compensable en dinero. Fuero laboral de un mes desde el "
                 "fallecimiento (Ley 21.797, 2026).",
        ),
        ReglaAusencia(
            TipoAusencia.FALLECIMIENTO_HIJO_EN_GESTACION, "Fallecimiento de un hijo en gestación",
            "CT art. 66 (Ley 21.441)", HABILES, 7, _DEPENDIENTES,
            adicional_al_feriado=True, requiere_respaldo=True, desde_el_hecho=True,
            nota="No compensable en dinero.",
        ),
        ReglaAusencia(
            TipoAusencia.FALLECIMIENTO_PADRE_MADRE_HERMANO, "Fallecimiento del padre, la madre o un hermano",
            "CT art. 66 (Ley 21.441)", HABILES, 4, _DEPENDIENTES,
            adicional_al_feriado=True, requiere_respaldo=True, desde_el_hecho=True,
            nota="No compensable en dinero.",
        ),
        ReglaAusencia(
            TipoAusencia.NACIMIENTO_ADOPCION, "Nacimiento o adopción (permiso del padre)",
            "CT art. 195", HABILES, 5, _DEPENDIENTES,
            con_goce=True, requiere_respaldo=True,
            nota="Se puede usar desde el parto o distribuido dentro del primer mes.",
        ),
        ReglaAusencia(
            TipoAusencia.MATRIMONIO_AUC, "Matrimonio o acuerdo de unión civil",
            "CT art. 207 bis (Ley 20.764)", HABILES, 5, _DEPENDIENTES,
            adicional_al_feriado=True, requiere_respaldo=True,
            nota="Cinco días hábiles continuos, adicionales al feriado anual.",
        ),
        ReglaAusencia(
            TipoAusencia.EXAMEN_PREVENTIVO, "Examen preventivo de salud",
            "CT art. 66 bis (Ley 20.769)", MEDIO_DIA, 0.5, _DEPENDIENTES,
            tope_anual=0.5, requiere_respaldo=True,
            nota="Medio día laboral por año calendario. Hay proyectos de ley que "
                 "buscan ampliarlo: no son ley vigente.",
        ),
    )
}


def regla_de(tipo: TipoAusencia) -> ReglaAusencia:
    return CATALOGO[tipo]


def tipos_para(regimen: Regimen) -> list[ReglaAusencia]:
    """Tipos de ausencia que la ley contempla para ese régimen (honorarios: ninguno)."""
    return [r for r in CATALOGO.values() if regimen in r.regimenes]


# ── Calendario ────────────────────────────────────────────────────────────

def es_dia_habil(d: date, feriados: Collection[date], *, sabado_habil: bool = False) -> bool:
    """
    Día hábil para feriado y permisos: lunes a viernes que no sea feriado.
    El sábado es inhábil salvo que se indique lo contrario (jornada con sábado
    pactada); el domingo nunca es hábil.
    """
    if d in feriados:
        return False
    dia = d.weekday()  # lunes=0 ... domingo=6
    if dia == 6:
        return False
    if dia == 5:
        return sabado_habil
    return True


def contar_dias_habiles(
    desde: date, hasta: date, feriados: Collection[date], *, sabado_habil: bool = False,
) -> int:
    if hasta < desde:
        return 0
    total, d = 0, desde
    while d <= hasta:
        if es_dia_habil(d, feriados, sabado_habil=sabado_habil):
            total += 1
        d += timedelta(days=1)
    return total


def fecha_termino(
    regla: ReglaAusencia, desde: date, dias: float, feriados: Collection[date],
    *, sabado_habil: bool = False,
) -> date:
    """Último día de una ausencia de `dias` que parte en `desde` (para autocompletar 'hasta')."""
    if dias <= 0:
        raise ValueError("La cantidad de días debe ser mayor que cero.")
    if regla.unidad == MEDIO_DIA:
        return desde
    if regla.unidad == CORRIDOS:
        return desde + timedelta(days=int(dias) - 1)
    restantes, d = int(dias), desde
    # El primer día hábil puede no ser `desde`: se avanza hasta consumirlos todos.
    while True:
        if es_dia_habil(d, feriados, sabado_habil=sabado_habil):
            restantes -= 1
            if restantes == 0:
                return d
        d += timedelta(days=1)


# ── Antigüedad y feriado ──────────────────────────────────────────────────

def anios_completos(desde: date, hasta: date) -> int:
    """Años cumplidos entre dos fechas (aniversario exacto)."""
    if hasta < desde:
        return 0
    n = hasta.year - desde.year
    if (hasta.month, hasta.day) < (desde.month, desde.day):
        n -= 1
    return max(n, 0)


def dias_feriado_progresivo_ct(anios_en_institucion: int, anios_previos: int = 0) -> int:
    """
    CT art. 68: con 10 años de trabajo (para uno o más empleadores) hay un día
    adicional por cada tres nuevos años. De los años con empleadores anteriores
    solo se reconocen hasta 10.
    """
    total = min(max(anios_previos, 0), 10) + max(anios_en_institucion, 0)
    return max(0, (total - 10) // 3)


def dias_feriado_anual(regimen: Regimen, *, anios_servicio: int, anios_previos: int = 0) -> int:
    """
    Días hábiles de feriado que corresponden por año.

    · CT: 0 antes de cumplir un año de servicio; luego 15 + progresivo.
      `anios_servicio` = años cumplidos en la institución.
    · EA: 15 / 20 / 25 según años de servicio TOTALES en la administración.
    · Honorarios: 0 (no hay feriado legal; rige lo pactado en el convenio).
    """
    if regimen is Regimen.CODIGO_TRABAJO:
        if anios_servicio < 1:
            return 0
        return 15 + dias_feriado_progresivo_ct(anios_servicio, anios_previos)
    if regimen is Regimen.ESTATUTO_ADMINISTRATIVO:
        if anios_servicio >= 20:
            return 25
        if anios_servicio >= 15:
            return 20
        return 15
    return 0


# ── Evaluación de una solicitud ───────────────────────────────────────────

@dataclass
class ResultadoEvaluacion:
    valida: bool
    dias: float
    errores: list[str] = field(default_factory=list)
    advertencias: list[str] = field(default_factory=list)
    regla: Optional[ReglaAusencia] = None


def evaluar_solicitud(
    regimen: Regimen,
    tipo: TipoAusencia,
    desde: date,
    hasta: date,
    *,
    feriados: Collection[date] = (),
    hoy: Optional[date] = None,
    saldo_feriado: Optional[float] = None,
    usado_en_el_anio: float = 0,
    fecha_del_hecho: Optional[date] = None,
    medio_dia: bool = False,
    sabado_habil: bool = False,
) -> ResultadoEvaluacion:
    """
    Valida una solicitud contra la ley. Solo es ERROR lo que la ley o el catálogo
    prohíben con claridad; lo que depende de criterio (fechas pasadas, inicio
    distinto del hecho, respaldo pendiente) es ADVERTENCIA para quien resuelve,
    para no bloquear por error un derecho.
    """
    regla = CATALOGO.get(tipo)
    res = ResultadoEvaluacion(valida=False, dias=0, regla=regla)
    if regla is None:
        res.errores.append("Tipo de ausencia desconocido.")
        return res
    if regimen not in regla.regimenes:
        res.errores.append(
            f"«{regla.nombre}» no corresponde al régimen de la persona "
            f"({regimen.value}). Ver {regla.base_legal}."
        )
        return res
    if hasta < desde:
        res.errores.append("La fecha de término no puede ser anterior a la de inicio.")
        return res

    if regla.unidad == MEDIO_DIA or (tipo is TipoAusencia.PERMISO_ADMINISTRATIVO and medio_dia):
        if desde != hasta:
            res.errores.append("Un permiso de medio día debe ser de un solo día.")
            return res
        if not es_dia_habil(desde, feriados, sabado_habil=sabado_habil):
            res.errores.append("El día solicitado no es hábil.")
            return res
        dias = 0.5
    elif regla.unidad == CORRIDOS:
        dias = float((hasta - desde).days + 1)
    else:
        dias = float(contar_dias_habiles(desde, hasta, feriados, sabado_habil=sabado_habil))
        if dias == 0:
            res.errores.append("El período no incluye ningún día hábil.")
            return res
    res.dias = dias

    if regla.dias is not None and dias > regla.dias:
        res.errores.append(
            f"«{regla.nombre}» otorga como máximo {regla.dias:g} días {regla.unidad}; "
            f"se solicitaron {dias:g}."
        )
    if regla.tope_anual is not None and usado_en_el_anio + dias > regla.tope_anual:
        res.errores.append(
            f"Excede el tope anual de {regla.tope_anual:g} días "
            f"(ya usados: {usado_en_el_anio:g}; solicitados: {dias:g})."
        )
    if tipo is TipoAusencia.FERIADO_LEGAL and saldo_feriado is not None and dias > saldo_feriado:
        res.errores.append(
            f"Excede el saldo de feriado disponible ({saldo_feriado:g} días hábiles)."
        )

    if regla.desde_el_hecho:
        if fecha_del_hecho is None:
            res.errores.append("Indica la fecha del hecho que origina el permiso.")
        elif desde != fecha_del_hecho:
            res.advertencias.append(
                "La ley indica que este permiso se hace efectivo desde el día del "
                "hecho; el inicio solicitado es distinto."
            )
    if hoy is not None and desde < hoy and tipo in (
        TipoAusencia.FERIADO_LEGAL, TipoAusencia.PERMISO_ADMINISTRATIVO, TipoAusencia.PERMISO_SIN_GOCE,
    ):
        res.advertencias.append("La solicitud comienza en una fecha pasada.")
    if regla.requiere_respaldo:
        res.advertencias.append("Corresponde acreditar el hecho con el certificado respectivo.")

    res.valida = not res.errores
    return res
