# -*- coding: utf-8 -*-
"""Pruebas del motor de reglas de vacaciones y permisos (módulo puro, sin BD)."""

from datetime import date

import pytest

from app.services.ausencias_reglas import (
    CATALOGO,
    Regimen,
    TipoAusencia,
    anios_completos,
    contar_dias_habiles,
    dias_feriado_anual,
    dias_feriado_progresivo_ct,
    es_dia_habil,
    evaluar_solicitud,
    fecha_termino,
    regla_de,
    tipos_para,
)

CT = Regimen.CODIGO_TRABAJO
EA = Regimen.ESTATUTO_ADMINISTRATIVO
HON = Regimen.HONORARIOS

# Semana de referencia: lunes 2026-11-30 ... domingo 2026-12-06.
LUN, MAR, MIE, JUE, VIE = (date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2),
                           date(2026, 12, 3), date(2026, 12, 4))
SAB, DOM = date(2026, 12, 5), date(2026, 12, 6)
LUN2 = date(2026, 12, 7)


def test_las_fechas_de_referencia_son_las_que_dicen_ser():
    assert LUN.weekday() == 0 and VIE.weekday() == 4
    assert SAB.weekday() == 5 and DOM.weekday() == 6 and LUN2.weekday() == 0


# ── Calendario ────────────────────────────────────────────────────────────
def test_sabado_y_domingo_son_inhabiles_por_defecto():
    assert es_dia_habil(VIE, ())
    assert not es_dia_habil(SAB, ())
    assert not es_dia_habil(DOM, ())


def test_sabado_habil_solo_si_se_pide_y_domingo_nunca():
    assert es_dia_habil(SAB, (), sabado_habil=True)
    assert not es_dia_habil(DOM, (), sabado_habil=True)


def test_un_feriado_no_es_dia_habil():
    assert not es_dia_habil(MIE, {MIE})


def test_contar_dias_habiles_salta_fin_de_semana_y_feriados():
    assert contar_dias_habiles(LUN, VIE, ()) == 5
    assert contar_dias_habiles(LUN, LUN2, ()) == 6          # cruza el fin de semana
    assert contar_dias_habiles(LUN, LUN2, {MIE}) == 5        # con un feriado en medio
    assert contar_dias_habiles(SAB, DOM, ()) == 0
    assert contar_dias_habiles(LUN, LUN, ()) == 1


def test_contar_dias_con_hasta_anterior_a_desde_es_cero():
    assert contar_dias_habiles(VIE, LUN, ()) == 0


def test_fecha_termino_habiles_cruza_fin_de_semana():
    regla = regla_de(TipoAusencia.FALLECIMIENTO_PADRE_MADRE_HERMANO)  # 4 hábiles
    # jue 3, vie 4, lun 7, mar 8
    assert fecha_termino(regla, JUE, 4, ()) == date(2026, 12, 8)


def test_fecha_termino_habiles_ejemplo_directo():
    regla = regla_de(TipoAusencia.MATRIMONIO_AUC)  # 5 hábiles
    assert fecha_termino(regla, LUN, 5, ()) == VIE
    assert fecha_termino(regla, MIE, 5, ()) == date(2026, 12, 8)  # mié 2, jue 3, vie 4, lun 7, mar 8
    assert fecha_termino(regla, LUN, 5, {MIE}) == LUN2


def test_fecha_termino_corridos_y_medio_dia():
    assert fecha_termino(regla_de(TipoAusencia.FALLECIMIENTO_HIJO), LUN, 10, ()) == date(2026, 12, 9)
    assert fecha_termino(regla_de(TipoAusencia.EXAMEN_PREVENTIVO), MAR, 0.5, ()) == MAR


def test_fecha_termino_rechaza_dias_no_positivos():
    with pytest.raises(ValueError):
        fecha_termino(regla_de(TipoAusencia.MATRIMONIO_AUC), LUN, 0, ())


# ── Antigüedad ────────────────────────────────────────────────────────────
def test_anios_completos_respeta_el_aniversario_exacto():
    assert anios_completos(date(2020, 6, 15), date(2026, 6, 14)) == 5
    assert anios_completos(date(2020, 6, 15), date(2026, 6, 15)) == 6
    assert anios_completos(date(2026, 1, 1), date(2025, 1, 1)) == 0


# ── Feriado Código del Trabajo ────────────────────────────────────────────
def test_ct_sin_un_anio_de_servicio_no_hay_feriado():
    assert dias_feriado_anual(CT, anios_servicio=0) == 0


def test_ct_con_un_anio_son_15_dias_habiles():
    assert dias_feriado_anual(CT, anios_servicio=1) == 15
    assert dias_feriado_anual(CT, anios_servicio=9) == 15


def test_ct_progresivo_un_dia_por_cada_tres_anios_sobre_diez():
    assert dias_feriado_progresivo_ct(10) == 0
    assert dias_feriado_progresivo_ct(12) == 0
    assert dias_feriado_progresivo_ct(13) == 1
    assert dias_feriado_progresivo_ct(16) == 2
    assert dias_feriado_anual(CT, anios_servicio=13) == 16


def test_ct_progresivo_reconoce_hasta_diez_anios_de_empleadores_anteriores():
    # 12 años previos cuentan solo 10; con 3 años aquí son 13 en total -> +1.
    assert dias_feriado_progresivo_ct(3, anios_previos=12) == 1
    # 5 previos + 8 aquí = 13 -> +1.
    assert dias_feriado_progresivo_ct(8, anios_previos=5) == 1
    # Con menos de 10 años en total no hay progresivo.
    assert dias_feriado_progresivo_ct(4, anios_previos=5) == 0


# ── Feriado Estatuto Administrativo ───────────────────────────────────────
@pytest.mark.parametrize("anios,esperado", [(0, 15), (14, 15), (15, 20), (19, 20), (20, 25), (35, 25)])
def test_ea_feriado_segun_anios_de_servicio(anios, esperado):
    assert dias_feriado_anual(EA, anios_servicio=anios) == esperado


def test_honorarios_no_tienen_feriado_legal():
    assert dias_feriado_anual(HON, anios_servicio=10) == 0


# ── Catálogo y aplicabilidad ──────────────────────────────────────────────
def test_honorarios_no_tienen_tipos_de_ausencia_legales():
    assert tipos_para(HON) == []


def test_permiso_administrativo_es_solo_del_estatuto_administrativo():
    tipos_ct = {r.tipo for r in tipos_para(CT)}
    tipos_ea = {r.tipo for r in tipos_para(EA)}
    assert TipoAusencia.PERMISO_ADMINISTRATIVO not in tipos_ct
    assert TipoAusencia.PERMISO_ADMINISTRATIVO in tipos_ea
    assert TipoAusencia.PERMISO_SIN_GOCE in tipos_ea and TipoAusencia.PERMISO_SIN_GOCE not in tipos_ct


def test_los_permisos_del_art_66_rigen_en_ambos_regimenes():
    for t in (TipoAusencia.FALLECIMIENTO_HIJO, TipoAusencia.FALLECIMIENTO_CONYUGE,
              TipoAusencia.FALLECIMIENTO_PADRE_MADRE_HERMANO, TipoAusencia.MATRIMONIO_AUC):
        assert CT in regla_de(t).regimenes and EA in regla_de(t).regimenes


def test_todas_las_reglas_citan_su_base_legal():
    assert all(r.base_legal for r in CATALOGO.values())
    assert set(CATALOGO) == set(TipoAusencia)


def test_duraciones_de_fallecimiento_vigentes_2026():
    assert (regla_de(TipoAusencia.FALLECIMIENTO_HIJO).dias, regla_de(TipoAusencia.FALLECIMIENTO_HIJO).unidad) == (10, "corridos")
    assert (regla_de(TipoAusencia.FALLECIMIENTO_CONYUGE).dias, regla_de(TipoAusencia.FALLECIMIENTO_CONYUGE).unidad) == (7, "corridos")
    assert (regla_de(TipoAusencia.FALLECIMIENTO_HIJO_EN_GESTACION).dias, regla_de(TipoAusencia.FALLECIMIENTO_HIJO_EN_GESTACION).unidad) == (7, "habiles")
    assert (regla_de(TipoAusencia.FALLECIMIENTO_PADRE_MADRE_HERMANO).dias, regla_de(TipoAusencia.FALLECIMIENTO_PADRE_MADRE_HERMANO).unidad) == (4, "habiles")


# ── Evaluación de solicitudes ─────────────────────────────────────────────
def test_honorarios_no_pueden_pedir_feriado_legal():
    r = evaluar_solicitud(HON, TipoAusencia.FERIADO_LEGAL, LUN, VIE)
    assert not r.valida and "no corresponde" in r.errores[0]


def test_feriado_valido_dentro_del_saldo():
    r = evaluar_solicitud(CT, TipoAusencia.FERIADO_LEGAL, LUN, VIE, saldo_feriado=10)
    assert r.valida and r.dias == 5


def test_feriado_que_excede_el_saldo_se_rechaza():
    r = evaluar_solicitud(CT, TipoAusencia.FERIADO_LEGAL, LUN, LUN2, saldo_feriado=5)
    assert not r.valida and r.dias == 6
    assert any("saldo" in e for e in r.errores)


def test_periodo_sin_dias_habiles_se_rechaza():
    r = evaluar_solicitud(CT, TipoAusencia.FERIADO_LEGAL, SAB, DOM)
    assert not r.valida and "ningún día hábil" in r.errores[0]


def test_fecha_de_termino_anterior_se_rechaza():
    r = evaluar_solicitud(CT, TipoAusencia.FERIADO_LEGAL, VIE, LUN)
    assert not r.valida


def test_permiso_administrativo_respeta_el_tope_de_seis_dias_al_anio():
    ok = evaluar_solicitud(EA, TipoAusencia.PERMISO_ADMINISTRATIVO, LUN, MIE, usado_en_el_anio=3)
    assert ok.valida and ok.dias == 3
    mal = evaluar_solicitud(EA, TipoAusencia.PERMISO_ADMINISTRATIVO, LUN, MIE, usado_en_el_anio=4)
    assert not mal.valida and any("tope anual" in e for e in mal.errores)


def test_permiso_administrativo_de_medio_dia():
    r = evaluar_solicitud(EA, TipoAusencia.PERMISO_ADMINISTRATIVO, MAR, MAR, medio_dia=True)
    assert r.valida and r.dias == 0.5
    mal = evaluar_solicitud(EA, TipoAusencia.PERMISO_ADMINISTRATIVO, MAR, MIE, medio_dia=True)
    assert not mal.valida


def test_permiso_administrativo_no_aplica_a_codigo_del_trabajo():
    assert not evaluar_solicitud(CT, TipoAusencia.PERMISO_ADMINISTRATIVO, LUN, LUN).valida


def test_fallecimiento_de_hijo_acepta_10_corridos_y_rechaza_11():
    ok = evaluar_solicitud(CT, TipoAusencia.FALLECIMIENTO_HIJO, LUN, date(2026, 12, 9), fecha_del_hecho=LUN)
    assert ok.valida and ok.dias == 10
    mal = evaluar_solicitud(CT, TipoAusencia.FALLECIMIENTO_HIJO, LUN, date(2026, 12, 10), fecha_del_hecho=LUN)
    assert not mal.valida and mal.dias == 11


def test_fallecimiento_exige_fecha_del_hecho():
    r = evaluar_solicitud(CT, TipoAusencia.FALLECIMIENTO_CONYUGE, LUN, LUN)
    assert not r.valida and any("fecha del hecho" in e for e in r.errores)


def test_fallecimiento_con_inicio_distinto_al_hecho_es_advertencia_no_error():
    r = evaluar_solicitud(CT, TipoAusencia.FALLECIMIENTO_PADRE_MADRE_HERMANO, MAR, VIE, fecha_del_hecho=LUN)
    assert r.valida
    assert any("desde el día del hecho" in a for a in r.advertencias)


def test_fallecimiento_de_hermano_son_cuatro_habiles():
    ok = evaluar_solicitud(EA, TipoAusencia.FALLECIMIENTO_PADRE_MADRE_HERMANO, LUN, JUE, fecha_del_hecho=LUN)
    assert ok.valida and ok.dias == 4
    mal = evaluar_solicitud(EA, TipoAusencia.FALLECIMIENTO_PADRE_MADRE_HERMANO, LUN, VIE, fecha_del_hecho=LUN)
    assert not mal.valida


def test_matrimonio_cinco_habiles_y_respaldo_como_advertencia():
    r = evaluar_solicitud(CT, TipoAusencia.MATRIMONIO_AUC, LUN, VIE)
    assert r.valida and r.dias == 5
    assert any("certificado" in a for a in r.advertencias)


def test_examen_preventivo_es_medio_dia_una_vez_al_anio():
    ok = evaluar_solicitud(CT, TipoAusencia.EXAMEN_PREVENTIVO, MAR, MAR)
    assert ok.valida and ok.dias == 0.5
    repetido = evaluar_solicitud(CT, TipoAusencia.EXAMEN_PREVENTIVO, MAR, MAR, usado_en_el_anio=0.5)
    assert not repetido.valida


def test_fecha_pasada_en_feriado_es_solo_advertencia():
    r = evaluar_solicitud(CT, TipoAusencia.FERIADO_LEGAL, LUN, MAR, hoy=VIE, saldo_feriado=10)
    assert r.valida and any("fecha pasada" in a for a in r.advertencias)


def test_los_feriados_nacionales_se_descuentan_en_la_solicitud():
    r = evaluar_solicitud(CT, TipoAusencia.FERIADO_LEGAL, LUN, VIE, feriados={MIE}, saldo_feriado=10)
    assert r.valida and r.dias == 4


def test_tipo_desconocido_no_revienta():
    r = evaluar_solicitud(CT, "inventado", LUN, LUN)  # type: ignore[arg-type]
    assert not r.valida
