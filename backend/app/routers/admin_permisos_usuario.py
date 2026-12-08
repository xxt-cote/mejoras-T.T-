# -*- coding: utf-8 -*-
"""
SESAES — Qué puede hacer cada cuenta (solo lectura, para el superadmin).

  GET /admin/usuarios/{usuario_id}/permisos

Muestra, para cualquier usuario (estudiante, profesional, administrador o superadmin):
  - los permisos que tiene hoy, con su origen: «rol» (vienen con el rol) o «delegado» (los asignó el superadmin);
  - para administradores: perfil de acceso y alcance (toda la institución o ciertas especialidades);
  - para profesionales: las capacidades clínicas de su especialidad (receta, justificativo...).

No cambia nada: los permisos se asignan en «Configurar permisos y alcance» y las capacidades clínicas en
Configuración > Capacidades clínicas. Requiere `roles.gestionar` (hoy, solo el superadmin).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth_dependencies import get_current_user
from app.database import get_db
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.rbac.admin_authorization import obtener_acceso_administrativo_efectivo
from app.rbac.etiquetas_permisos import ETIQUETAS_PERMISOS, ORDEN_GRUPOS
from app.rbac.permissions import Permission, ROLE_DEFAULT_PERMISSIONS, has_permission
from app.rbac.roles import Role, normalizar_rol
from app.routers.admin_capacidades_clinicas import CATALOGO_CAPACIDADES
from app.services.capacidades_por_defecto import capacidades_efectivas_profesional

router = APIRouter(prefix="/admin/usuarios", tags=["admin-permisos-usuario"])

_PERFILES = {
    "administrador_general": "Administrador general",
    "administrador_especialidad": "Administrador de especialidad",
    "secretaria_general": "Secretaría general",
    "secretaria_especialidad": "Secretaría de especialidad",
}


def _permisos_ordenados(permisos, origen: str) -> list[dict]:
    filas = []
    for p in permisos:
        etiqueta, grupo = ETIQUETAS_PERMISOS[p]
        filas.append({"clave": p.value, "etiqueta": etiqueta, "grupo": grupo, "origen": origen})
    filas.sort(key=lambda f: (ORDEN_GRUPOS.index(f["grupo"]), f["etiqueta"]))
    return filas


def _capacidades_clinicas(db: Session, usuario: Usuario) -> dict | None:
    prof = db.query(Profesional).filter(Profesional.usuario_id == usuario.id).first()
    if prof is None:
        return None
    vigentes = set(capacidades_efectivas_profesional(prof.especialidad, db))
    return {
        "especialidad": prof.especialidad,
        "capacidades": [
            {"valor": c.value, "nombre": nombre, "descripcion": desc}
            for c, nombre, desc, activa in CATALOGO_CAPACIDADES
            if activa and c.value in vigentes
        ],
    }


@router.get("/{usuario_id}/permisos")
def permisos_de_usuario(
    usuario_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    if not has_permission(current_user, Permission.ROLES_GESTIONAR):
        raise HTTPException(status_code=403, detail="No tienes permiso para ver los permisos de otras cuentas.")

    usuario = db.get(Usuario, usuario_id)
    if usuario is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    rol = normalizar_rol(usuario.rol)
    salida = {
        "usuario_id": usuario.id,
        "nombre": usuario.nombre,
        "correo": usuario.correo,
        "activo": usuario.activo is not False,
        "rol": rol.value if rol else None,
        "permisos": [],
        "acceso_administrativo": None,
        "capacidades_clinicas": None,
    }
    if rol is None:
        return salida

    if rol in (Role.ADMIN, Role.SUPERADMIN):
        acceso = obtener_acceso_administrativo_efectivo(db, {"id": usuario.id, "rol": usuario.rol})
        if acceso is None:
            # Administrador sin perfil válido (o cuenta desactivada): no tiene ningún permiso hoy.
            salida["acceso_administrativo"] = {"configurado": False}
        else:
            origen = "delegado" if rol is Role.ADMIN else "rol"
            salida["permisos"] = _permisos_ordenados(acceso.permisos, origen)
            salida["acceso_administrativo"] = {
                "configurado": True,
                "perfil": acceso.perfil.value if acceso.perfil else None,
                "perfil_etiqueta": _PERFILES.get(acceso.perfil.value) if acceso.perfil else None,
                "alcance": acceso.tipo_alcance.value,
                "especialidades": [e.nombre for e in acceso.especialidades],
            }
        return salida

    salida["permisos"] = _permisos_ordenados(ROLE_DEFAULT_PERMISSIONS[rol], "rol")
    if rol is Role.PROFESIONAL:
        salida["capacidades_clinicas"] = _capacidades_clinicas(db, usuario)
    return salida
