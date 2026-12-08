# -*- coding: utf-8 -*-
"""
Texto para mostrar cada permiso en pantalla: nombre legible y grupo.

Es solo presentación: no concede nada. Hay una prueba que exige una etiqueta por cada permiso del catálogo,
así que agregar un permiso nuevo sin describirlo hace fallar el CI.
"""

from __future__ import annotations

from app.rbac.permissions import Permission

GRUPO_ADMINISTRACION = "Administración"
GRUPO_ATENCION = "Atención clínica"
GRUPO_AUTOSERVICIO = "Cuenta propia"

ORDEN_GRUPOS = (GRUPO_ADMINISTRACION, GRUPO_ATENCION, GRUPO_AUTOSERVICIO)

ETIQUETAS_PERMISOS: dict[Permission, tuple[str, str]] = {
    Permission.USUARIOS_VER: ("Ver usuarios y estudiantes", GRUPO_ADMINISTRACION),
    Permission.USUARIOS_GESTIONAR: ("Gestionar usuarios", GRUPO_ADMINISTRACION),
    Permission.PROFESIONALES_VER: ("Ver profesionales", GRUPO_ADMINISTRACION),
    Permission.PROFESIONALES_GESTIONAR: ("Gestionar profesionales", GRUPO_ADMINISTRACION),
    Permission.AGENDA_VER: ("Ver agenda", GRUPO_ADMINISTRACION),
    Permission.AGENDA_GESTIONAR: ("Gestionar agenda", GRUPO_ADMINISTRACION),
    Permission.AGENDA_SOBRECUPO: ("Autorizar sobrecupos", GRUPO_ADMINISTRACION),
    Permission.CONFIGURACION_GESTIONAR: ("Gestionar la configuración del sistema", GRUPO_ADMINISTRACION),
    Permission.REPORTES_VER: ("Ver reportes", GRUPO_ADMINISTRACION),
    Permission.REPORTES_CGR_EXPORTAR: ("Exportar datos para la CGR", GRUPO_ADMINISTRACION),
    Permission.AUDITORIA_VER: ("Ver el registro de actividad", GRUPO_ADMINISTRACION),
    Permission.ROLES_GESTIONAR: ("Gestionar roles y permisos", GRUPO_ADMINISTRACION),
    Permission.AUSENCIAS_RESOLVER: ("Resolver ausencias del personal", GRUPO_ADMINISTRACION),
    Permission.ATENCIONES_VER_ASIGNADAS: ("Ver sus atenciones asignadas", GRUPO_ATENCION),
    Permission.ATENCIONES_REGISTRAR: ("Registrar atenciones", GRUPO_ATENCION),
    Permission.FICHA_VER_ASIGNADA: ("Ver la ficha de sus pacientes", GRUPO_ATENCION),
    Permission.FICHA_EDITAR_ASIGNADA: ("Editar la ficha de sus pacientes", GRUPO_ATENCION),
    Permission.AGENDA_VER_PROFESIONAL: ("Ver su propia agenda", GRUPO_ATENCION),
    Permission.AGENDA_GESTIONAR_PROPIA: ("Gestionar su propia agenda", GRUPO_ATENCION),
    Permission.AUSENCIAS_SOLICITAR_PROPIAS: ("Solicitar sus propias ausencias", GRUPO_ATENCION),
    Permission.CITAS_GESTIONAR_PROPIAS: ("Pedir y gestionar sus citas", GRUPO_AUTOSERVICIO),
    Permission.PERFIL_VER_PROPIO: ("Ver su perfil", GRUPO_AUTOSERVICIO),
    Permission.DOCUMENTOS_VER_PROPIOS: ("Ver sus documentos (recetas y justificativos)", GRUPO_AUTOSERVICIO),
}
