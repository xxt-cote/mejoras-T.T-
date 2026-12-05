"""
Contrato entre el catálogo de permisos del backend y el del frontend.

El frontend rechaza el contexto administrativo COMPLETO si recibe un permiso que su catálogo no
conoce (incidente FE-A1 con agenda.sobrecupo, repetido con ausencias.resolver): el menú del
superadmin queda reducido a Inicio y Mi perfil. Este test falla en el backend, antes de
llegar a producción, si los dos catálogos se desalinean.
"""
import re
from pathlib import Path

import pytest

from app.rbac.permissions import ROLE_DEFAULT_PERMISSIONS, Permission, Role

MODELO_FRONTEND = Path(__file__).resolve().parents[2] / "frontend/src/app/shared/auth/permission.model.ts"

pytestmark = pytest.mark.skipif(
    not MODELO_FRONTEND.exists(),
    reason="El repositorio no incluye el frontend (p. ej. imagen Docker solo del backend).",
)


def _arreglo(nombre: str) -> str:
    fuente = MODELO_FRONTEND.read_text(encoding="utf-8")
    m = re.search(rf"{nombre}\s*(?::[^=]+)?=\s*\[(.*?)\]\s*(?:as const)?\s*;", fuente, re.S)
    assert m, f"No se encontró {nombre} en permission.model.ts"
    return m.group(1)


def _permisos_en(bloque: str) -> list[str]:
    sin_comentarios = re.sub(r"//[^\n]*", "", bloque)
    return re.findall(r"'([a-z_]+(?:\.[a-z_]+)+)'", sin_comentarios)


def test_el_frontend_conoce_exactamente_los_permisos_del_backend():
    frontend = _permisos_en(_arreglo("PERMISSION_VALUES"))
    backend = {p.value for p in Permission}
    assert len(frontend) == len(set(frontend)), "Hay permisos repetidos en permission.model.ts"
    assert set(frontend) - backend == set(), f"El frontend declara permisos que el backend no tiene: {set(frontend) - backend}"
    assert backend - set(frontend) == set(), (
        f"Faltan en frontend/src/app/shared/auth/permission.model.ts: {sorted(backend - set(frontend))}. "
        "Sin ellos el frontend rechaza el contexto administrativo completo."
    )


def test_los_permisos_por_defecto_del_profesional_y_del_estudiante_coinciden():
    fuente = MODELO_FRONTEND.read_text(encoding="utf-8")
    for rol in (Role.PROFESIONAL, Role.ESTUDIANTE):
        m = re.search(rf"\b{rol.value}\s*:\s*\[(.*?)\]", fuente.split("ROLE_DEFAULT_PERMISSIONS", 1)[1], re.S)
        assert m, f"No se encontró el rol {rol.value} en ROLE_DEFAULT_PERMISSIONS del frontend"
        assert set(_permisos_en(m.group(1))) == {p.value for p in ROLE_DEFAULT_PERMISSIONS[rol]}, (
            f"Los permisos por defecto de {rol.value} difieren entre backend y frontend"
        )


EDITOR_ACCESO = (Path(__file__).resolve().parents[2]
                 / "frontend/src/app/dashboard-admin/administradores/acceso/admin-acceso-administrativo.ts")


@pytest.mark.skipif(not EDITOR_ACCESO.exists(), reason="El repositorio no incluye el frontend.")
def test_todo_permiso_que_el_superadmin_puede_otorgar_tiene_etiqueta_legible():
    """Sin etiqueta, la pantalla «Permisos delegados» muestra la clave técnica (p. ej. «ausencias.resolver»)."""
    from app.rbac.admin_access import PERMISOS_ADMIN_OPERATIVOS

    fuente = EDITOR_ACCESO.read_text(encoding="utf-8")
    bloque = re.search(r"permisoVisual\(permiso: Permission\).*?return etiquetas\[permiso\]", fuente, re.S)
    assert bloque, "No se encontró permisoVisual() en el editor de acceso administrativo"
    con_etiqueta = set(re.findall(r"'([a-z_]+\.[a-z_]+)'\s*:", bloque.group(0)))
    sin_etiqueta = {p.value for p in PERMISOS_ADMIN_OPERATIVOS} - con_etiqueta
    assert not sin_etiqueta, (
        f"Estos permisos se pueden otorgar pero la pantalla los muestra con su clave técnica: {sorted(sin_etiqueta)}. "
        "Agrégalos a permisoVisual() en admin-acceso-administrativo.ts."
    )
