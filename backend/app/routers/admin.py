from app.tiempo import ahora_local
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from datetime import datetime, date, timedelta
import io

from app.database import get_db
from app.security import hash_password, password_cumple_politica, PASSWORD_POLICY_MESSAGE
from app.models.cita import Cita
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.models.notificacion import Notificacion
from app.models.configuracion import ConfiguracionSistema
from app.models.auditoria import Auditoria
from app.auditoria import (
    describir_cita,
    registrar_evento_auditoria,
    registrar_evento_cita,
)
from app.models.historial_estado_profesional import HistorialEstadoProfesional
from app.models.dia_cerrado import DiaCerrado
from app.models.bloque_horario_semanal import BloqueHorarioSemanal
from app.routers.correos import simular_envio_correo
from app.schemas import (
    ProfesionalCreate, ProfesionalUpdate, ConfiguracionOut, ConfiguracionUpdate, CitaCreate,
    color_identificador_es_valido
)
from app.schemas import EstudianteCreate, EstudianteOut
from app.auth_dependencies import get_current_user
from app.rbac.dependencies import (
    require_permission,
    require_effective_permission,
)
from app.rbac.permissions import Permission
from app.busqueda import filtro_texto, igual_normalizado, normalizar_busqueda
from app.rbac.admin_authorization import (
    obtener_alcance_administrativo_efectivo,
    especialidad_permitida_por_alcance,
)
from app.rbac.roles import Role, normalizar_rol
from app.services.agenda_disponibilidad_service import (
    adquirir_lock_agenda_profesional_fecha,
    hay_solapamiento_con_cita_activa,
    SlotInvalidoError,
    canonicalizar_fecha_valida,
    validar_horario_aprobado_slot,
)
from app.services.capacidades_por_defecto import prescribe
from app.services.cita_origen_service import resolver_origen_cita
from app.services import reportes_resumen_service as reportes_svc
from app.services import reportes_export_service as reportes_export_svc



router = APIRouter(prefix="/admin", tags=["administrador"])

RUTS_EXCLUIDOS_CGR = {"16.458.880-7", "19.741.131-7"}


def _ids_profesionales_en_alcance(
    db: Session,
    alcance,
) -> list[int]:
    """
    Devuelve los IDs de profesionales visibles para un alcance limitado.

    Para alcance institucional no se utiliza este helper: el endpoint
    conserva la consulta global sin introducir un IN innecesario.

    La comparaci?n usa la misma normalizaci?n SA-8/SA-9 del resto
    de la autorizaci?n administrativa.
    """
    if alcance is None or alcance.institucional:
        return []

    return [
        profesional.id
        for profesional in db.query(Profesional).all()
        if especialidad_permitida_por_alcance(
            alcance,
            profesional.especialidad,
        )
    ]


def validar_rut(rut: str) -> bool:
    if not rut: return False
    rut_limpio = rut.replace(".", "").replace("-", "")
    if len(rut_limpio) < 2: return False
    cuerpo = rut_limpio[:-1]
    dv = rut_limpio[-1].upper()
    if not cuerpo.isdigit(): return False
    suma = 0; multi = 2
    for c in reversed(cuerpo):
        suma += int(c) * multi
        multi = 2 if multi == 7 else multi + 1
    dv_esperado = 11 - (suma % 11)
    dv_calc = "0" if dv_esperado == 11 else "K" if dv_esperado == 10 else str(dv_esperado)
    return dv == dv_calc


# SA-2: el helper local registrar_auditoria(...) se eliminó. Todo este
# router usa ahora app.auditoria.registrar_evento_auditoria, que deriva el
# actor (usuario_id, actor_rol) EXCLUSIVAMENTE de current_user y nunca
# hace commit/rollback por sí mismo — ver docstring de app/auditoria.py.


# ══════════════════════════════════════
# ESTADÍSTICAS
# ══════════════════════════════════════

@router.get("/estadisticas")
def get_estadisticas(db: Session = Depends(get_db), current_user: dict = Depends(require_effective_permission(Permission.REPORTES_VER))):
    hoy = ahora_local().date().isoformat()

    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    ids_profesionales = None

    if not alcance.institucional:
        ids_profesionales = _ids_profesionales_en_alcance(
            db,
            alcance,
        )

        if not ids_profesionales:
            return {
                "reservas_hoy": 0,
                "profesionales_activos": 0,
                "horas_disponibles": 0,
                "urgentes": 0,
            }

    reservas_query = db.query(Cita).filter(
        Cita.fecha == hoy,
        Cita.estado == "pendiente",
    )

    profesionales_query = db.query(Profesional).filter(
        Profesional.estado == "activo"
    )

    citas_hoy_query = db.query(Cita).filter(
        Cita.fecha == hoy,
        Cita.estado.in_(["pendiente", "completada"]),
    )

    urgentes_query = db.query(Cita).filter(
        Cita.urgente == True,  # noqa: E712
        Cita.estado == "pendiente",
    )

    if ids_profesionales is not None:
        reservas_query = reservas_query.filter(
            Cita.profesional_id.in_(ids_profesionales)
        )

        profesionales_query = profesionales_query.filter(
            Profesional.id.in_(ids_profesionales)
        )

        citas_hoy_query = citas_hoy_query.filter(
            Cita.profesional_id.in_(ids_profesionales)
        )

        urgentes_query = urgentes_query.filter(
            Cita.profesional_id.in_(ids_profesionales)
        )

    reservas_hoy = reservas_query.count()
    profesionales_activos = profesionales_query.count()
    citas_hoy = citas_hoy_query.count()

    horas_disponibles = max(
        0,
        (profesionales_activos * 10) - citas_hoy,
    )

    urgentes = urgentes_query.count()

    return {
        "reservas_hoy": reservas_hoy,
        "profesionales_activos": profesionales_activos,
        "horas_disponibles": horas_disponibles,
        "urgentes": urgentes,
    }


# ══════════════════════════════════════
# RESUMEN DEL DÍA
# ══════════════════════════════════════

@router.get("/resumen-dia")
def get_resumen_dia(db: Session = Depends(get_db), current_user: dict = Depends(require_effective_permission(Permission.AGENDA_VER))):
    hoy = ahora_local().date().isoformat()

    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    profs = [
        p
        for p in db.query(Profesional).all()
        if especialidad_permitida_por_alcance(
            alcance,
            p.especialidad,
        )
    ]

    result = []
    for p in profs:
        citas_hoy = db.query(Cita).filter(
            Cita.profesional_id == p.id,
            Cita.fecha == hoy,
            Cita.estado.in_(["pendiente","completada"])
        ).count()
        result.append({
            "profesional_id": p.id,
            "nombre": p.nombre,
            "tratamiento": p.tratamiento,
            "especialidad": p.especialidad,
            "color_identificador": p.color_identificador,
            "estado": p.estado or "activo",
            "citas_hoy": citas_hoy
        })
    return result


# ══════════════════════════════════════
# PRÓXIMAS CITAS — con fecha
# ══════════════════════════════════════

@router.get("/proximas-citas")
def get_proximas_citas(db: Session = Depends(get_db), current_user: dict = Depends(require_effective_permission(Permission.AGENDA_VER))):
    hoy = ahora_local().date().isoformat()

    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    query = db.query(Cita).filter(
        Cita.fecha >= hoy,
        Cita.estado == "pendiente",
    )

    if not alcance.institucional:
        ids_profesionales = _ids_profesionales_en_alcance(
            db,
            alcance,
        )

        if not ids_profesionales:
            return []

        # El alcance se aplica ANTES de order_by/limit para que el
        # limite de 20 corresponda a citas realmente visibles.
        query = query.filter(
            Cita.profesional_id.in_(ids_profesionales)
        )

    citas = (
        query
        .order_by(Cita.fecha, Cita.hora)
        .limit(20)
        .all()
    )

    result = []
    for c in citas:
        prof = db.query(Profesional).filter(Profesional.id == c.profesional_id).first()
        est  = db.query(Usuario).filter(Usuario.id == c.estudiante_id).first()
        result.append({
            "id":             c.id,
            "estudiante":     est.nombre        if est  else "—",
            "rut":            est.rut           if est  else "—",
            "especialidad":   prof.especialidad if prof else "—",
            "profesional":    prof.nombre       if prof else "—",
            "profesional_id": c.profesional_id,
            "fecha":          c.fecha,
            "hora":           c.hora,
            "urgente":        c.urgente or False,
            "estado":         c.estado
        })
    return result


# ══════════════════════════════════════
# BUSCAR ESTUDIANTE
# ══════════════════════════════════════

@router.post("/estudiantes", response_model=EstudianteOut, status_code=201)
def crear_estudiante(
    datos: EstudianteCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_effective_permission(Permission.USUARIOS_GESTIONAR)),
):
    """Alta de alumno sin SQL manual, restringida a gestión institucional."""
    alcance = obtener_alcance_administrativo_efectivo(db, current_user)
    if alcance is None or not alcance.institucional:
        raise HTTPException(status_code=403, detail="El alta de alumnos requiere alcance institucional.")
    if not password_cumple_politica(datos.password) or len(datos.password.encode("utf-8")) > 72:
        raise HTTPException(status_code=422, detail=PASSWORD_POLICY_MESSAGE)
    if datos.rut and not validar_rut(datos.rut):
        raise HTTPException(status_code=400, detail="El RUT ingresado no es válido.")
    correo = datos.correo.lower()
    if db.query(Usuario.id).filter(func.lower(Usuario.correo) == correo).first():
        raise HTTPException(status_code=409, detail="Ya existe un usuario con ese correo.")
    nuevo = Usuario(
        nombre=datos.nombre, correo=correo, password=hash_password(datos.password),
        carrera=datos.carrera, rut=datos.rut, telefono=datos.telefono,
        rol="estudiante", activo=True, debe_cambiar_password=False,
    )
    try:
        db.add(nuevo)
        db.flush()
        registrar_evento_auditoria(
            db, current_user, "Creó estudiante", entidad="usuario", entidad_id=nuevo.id,
            detalle="Alta institucional de estudiante",
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe un usuario con ese correo.")
    except Exception:
        db.rollback()
        raise
    db.refresh(nuevo)
    return nuevo


@router.get("/estudiantes")
def buscar_estudiantes(
    q: str = "",
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(Permission.USUARIOS_VER)
    ),
):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    if len(q) < 2:
        return []

    condicion = filtro_texto([Usuario.nombre], q, columnas_rut=[Usuario.rut])
    if condicion is None:  # solo espacios o caracteres de control: no es una búsqueda
        return []

    query = db.query(Usuario).filter(Usuario.rol == "estudiante", condicion)

    if not alcance.institucional:
        ids_profesionales = _ids_profesionales_en_alcance(
            db,
            alcance,
        )

        if not ids_profesionales:
            return []

        query = (
            query
            .join(
                Cita,
                Cita.estudiante_id == Usuario.id,
            )
            .filter(
                Cita.profesional_id.in_(
                    ids_profesionales
                )
            )
            .distinct()
        )

    estudiantes = (
        query
        .limit(10)
        .all()
    )

    return [
        {
            "id": e.id,
            "nombre": e.nombre or "?",
            "rut": e.rut or "?",
            "carrera": e.carrera or "?",
            "correo": e.correo,
        }
        for e in estudiantes
    ]


@router.get("/estudiantes/listado")
def listar_estudiantes(
    q: str = "",
    carrera: str = "",
    pagina: int = 1,
    por_pagina: int = 20,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(Permission.USUARIOS_VER)
    ),
):
    """
    Listado completo de estudiantes con paginaci?n.

    Para alcances administrativos limitados, tanto la visibilidad
    del estudiante como sus m?tricas se restringen a citas con
    profesionales incluidos en el alcance efectivo.
    """
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    ids_profesionales = None

    if not alcance.institucional:
        ids_profesionales = _ids_profesionales_en_alcance(
            db,
            alcance,
        )

        if not ids_profesionales:
            return {
                "total": 0,
                "pagina": pagina,
                "por_pagina": por_pagina,
                "estudiantes": [],
            }

    query = db.query(Usuario).filter(
        Usuario.rol == "estudiante"
    )

    if ids_profesionales is not None:
        query = (
            query
            .join(
                Cita,
                Cita.estudiante_id == Usuario.id,
            )
            .filter(
                Cita.profesional_id.in_(
                    ids_profesionales
                )
            )
            .distinct()
        )

    condicion_q = filtro_texto([Usuario.nombre], q, columnas_rut=[Usuario.rut])
    if condicion_q is not None:
        query = query.filter(condicion_q)

    condicion_carrera = filtro_texto([Usuario.carrera], carrera)
    if condicion_carrera is not None:
        query = query.filter(condicion_carrera)

    total = query.count()

    estudiantes = (
        query
        .order_by(Usuario.nombre)
        .offset(
            (pagina - 1) * por_pagina
        )
        .limit(por_pagina)
        .all()
    )

    ids = [e.id for e in estudiantes]

    conteos = {}

    if ids:
        conteos_query = (
            db.query(
                Cita.estudiante_id,
                func.count(Cita.id),
            )
            .filter(
                Cita.estudiante_id.in_(ids)
            )
        )

        if ids_profesionales is not None:
            conteos_query = conteos_query.filter(
                Cita.profesional_id.in_(
                    ids_profesionales
                )
            )

        conteos = dict(
            conteos_query
            .group_by(Cita.estudiante_id)
            .all()
        )

    atendidas = {}

    if ids:
        atendidas_query = (
            db.query(
                Cita.estudiante_id,
                func.count(Cita.id),
            )
            .filter(
                Cita.estudiante_id.in_(ids),
                Cita.estado == "completada",
            )
        )

        if ids_profesionales is not None:
            atendidas_query = atendidas_query.filter(
                Cita.profesional_id.in_(
                    ids_profesionales
                )
            )

        atendidas = dict(
            atendidas_query
            .group_by(Cita.estudiante_id)
            .all()
        )

    return {
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "estudiantes": [
            {
                "id": e.id,
                "nombre": e.nombre or "?",
                "rut": e.rut or "?",
                "carrera": e.carrera or "?",
                "correo": e.correo,
                "citas_totales": conteos.get(e.id, 0),
                "citas_atendidas": atendidas.get(e.id, 0),
            }
            for e in estudiantes
        ],
    }


@router.get("/estudiantes/{estudiante_id}/perfil")
def perfil_estudiante_admin(
    estudiante_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(Permission.USUARIOS_VER)
    ),
):
    """
    Ficha administrativa de un estudiante.

    En alcance limitado, la visibilidad del estudiante y todas
    las m?tricas derivadas de citas se restringen a profesionales
    incluidos en el alcance efectivo.
    """
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    ids_profesionales = None

    if not alcance.institucional:
        ids_profesionales = _ids_profesionales_en_alcance(
            db,
            alcance,
        )

        if not ids_profesionales:
            raise HTTPException(
                status_code=404,
                detail="Estudiante no encontrado",
            )

    est = (
        db.query(Usuario)
        .filter(
            Usuario.id == estudiante_id,
            Usuario.rol == "estudiante",
        )
        .first()
    )

    if not est:
        raise HTTPException(
            status_code=404,
            detail="Estudiante no encontrado",
        )

    total_query = db.query(
        func.count(Cita.id)
    ).filter(
        Cita.estudiante_id == estudiante_id
    )

    if ids_profesionales is not None:
        total_query = total_query.filter(
            Cita.profesional_id.in_(
                ids_profesionales
            )
        )

    total = total_query.scalar() or 0

    # Para alcance limitado, una ficha administrativa solo es
    # visible si existe al menos una cita dentro del scope.
    if (
        ids_profesionales is not None
        and total == 0
    ):
        raise HTTPException(
            status_code=404,
            detail="Estudiante no encontrado",
        )

    citas_query = (
        db.query(Cita)
        .filter(
            Cita.estudiante_id == estudiante_id
        )
    )

    if ids_profesionales is not None:
        citas_query = citas_query.filter(
            Cita.profesional_id.in_(
                ids_profesionales
            )
        )

    citas = (
        citas_query
        .order_by(Cita.fecha.desc())
        .limit(10)
        .all()
    )

    ultimas = []

    for c in citas:
        prof = (
            db.query(Profesional)
            .filter(
                Profesional.id == c.profesional_id
            )
            .first()
        )

        ultimas.append({
            "id": c.id,
            "fecha": c.fecha,
            "hora": c.hora,
            "estado": c.estado,
            "especialidad": (
                prof.especialidad
                if prof
                else "?"
            ),
            "profesional": (
                prof.nombre
                if prof
                else "?"
            ),
        })

    atendidas_query = db.query(
        func.count(Cita.id)
    ).filter(
        Cita.estudiante_id == estudiante_id,
        Cita.estado == "completada",
    )

    if ids_profesionales is not None:
        atendidas_query = atendidas_query.filter(
            Cita.profesional_id.in_(
                ids_profesionales
            )
        )

    atendidas = atendidas_query.scalar() or 0

    return {
        "id": est.id,
        "nombre": est.nombre or "?",
        "rut": est.rut or "?",
        "carrera": est.carrera or "?",
        "correo": est.correo,
        "citas_totales": total,
        "citas_atendidas": atendidas,
        "ultimas_atenciones": ultimas,
    }


# ══════════════════════════════════════
# GRÁFICOS
# ══════════════════════════════════════

@router.get("/graficos/especialidad")
def get_grafico_especialidad(
    mes: int = None, anio: int = None,
    profesional_id: int = None, especialidad: str = None, carrera: str = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_effective_permission(Permission.REPORTES_VER))
):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    ids_profesionales = None

    if not alcance.institucional:
        ids_profesionales = _ids_profesionales_en_alcance(
            db,
            alcance,
        )

        if not ids_profesionales:
            return []

    query = db.query(
        Profesional.especialidad,
        func.count(Cita.id),
    )\
        .join(Cita, Cita.profesional_id == Profesional.id)\
        .join(Usuario, Cita.estudiante_id == Usuario.id)\
        .filter(Cita.estado.in_(["pendiente", "completada"]))

    if ids_profesionales is not None:
        query = query.filter(
            Cita.profesional_id.in_(ids_profesionales)
        )
    if mes and anio:
        query = query.filter(Cita.fecha.like(f"{anio}-{str(mes).zfill(2)}%"))
    elif anio:
        query = query.filter(Cita.fecha.like(f"{anio}%"))
    if profesional_id: query = query.filter(Cita.profesional_id == profesional_id)
    # Búsqueda tolerante (mayúsculas, tildes, espacios, parcial): solo para
    # COMPARAR; las etiquetas devueltas siguen siendo las originales.
    condicion_especialidad = igual_normalizado(Profesional.especialidad, especialidad)
    if condicion_especialidad is not None:
        query = query.filter(condicion_especialidad)
    condicion_carrera = filtro_texto([Usuario.carrera], carrera)
    if condicion_carrera is not None:
        query = query.filter(condicion_carrera)
    resultados = query.group_by(Profesional.especialidad).all()
    agrupados = {}
    for etiqueta, cantidad in resultados:
        clave = normalizar_busqueda(etiqueta)
        fila = agrupados.setdefault(clave, {"especialidad": etiqueta, "cantidad": 0})
        fila["cantidad"] += cantidad
    total = sum(f["cantidad"] for f in agrupados.values()) or 1
    return [{**fila, "porcentaje": round(fila["cantidad"] / total * 100)} for fila in agrupados.values()]


@router.get("/graficos/semana")
def get_grafico_semana(
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(Permission.REPORTES_VER)
    ),
):
    hoy = ahora_local().date()
    lunes = hoy - timedelta(days=hoy.weekday())
    dias = ["Lun", "Mar", "Mi?", "Jue", "Vie", "S?b", "Dom"]

    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    ids_profesionales = None

    if not alcance.institucional:
        ids_profesionales = _ids_profesionales_en_alcance(
            db,
            alcance,
        )

        if not ids_profesionales:
            return [
                {
                    "dia": dias[i],
                    "fecha": (
                        lunes + timedelta(days=i)
                    ).isoformat(),
                    "cantidad": 0,
                }
                for i in range(7)
            ]

    result = []

    for i in range(7):
        dia = lunes + timedelta(days=i)

        query = db.query(Cita).filter(
            Cita.fecha == dia.isoformat(),
            Cita.estado.in_(
                ["pendiente", "completada"]
            ),
        )

        if ids_profesionales is not None:
            query = query.filter(
                Cita.profesional_id.in_(
                    ids_profesionales
                )
            )

        cantidad = query.count()

        result.append({
            "dia": dias[i],
            "fecha": dia.isoformat(),
            "cantidad": cantidad,
        })

    return result


# ══════════════════════════════════════
# GESTIÓN DE PROFESIONALES
# ══════════════════════════════════════

@router.get("/profesionales")
def get_profesionales_admin(db: Session = Depends(get_db), current_user: dict = Depends(require_effective_permission(Permission.PROFESIONALES_VER))):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    profesionales = [
        p
        for p in db.query(Profesional).all()
        if especialidad_permitida_por_alcance(
            alcance,
            p.especialidad,
        )
    ]

    # Agenda semanal por bloques aprobada, en UNA sola consulta para todos
    # los profesionales del alcance (no una por profesional). La agenda
    # administrativa la necesita para dibujar la colación donde el
    # profesional realmente la dejó aprobada: un profesional puede no tener
    # ningún bloque de colación (entonces NO se dibuja ninguna), y el rango
    # tampoco tiene por qué coincidir con hora_almuerzo_* (que es la
    # colación de la jornada simple, no la de la agenda por bloques).
    ids = [p.id for p in profesionales]
    bloques_por_profesional: dict[int, list[dict]] = {pid: [] for pid in ids}
    if ids:
        filas_bloques = (
            db.query(BloqueHorarioSemanal)
            .filter(BloqueHorarioSemanal.profesional_id.in_(ids))
            .order_by(
                BloqueHorarioSemanal.profesional_id,
                BloqueHorarioSemanal.dia_semana,
                BloqueHorarioSemanal.hora_inicio,
            )
            .all()
        )
        for b in filas_bloques:
            bloques_por_profesional.setdefault(b.profesional_id, []).append({
                "dia_semana": b.dia_semana,
                "hora_inicio": b.hora_inicio,
                "hora_fin": b.hora_fin,
                "tipo": b.tipo,
            })

    usuarios_contacto = {u.id: u for u in db.query(Usuario).filter(Usuario.id.in_([p.usuario_id for p in profesionales if p.usuario_id])).all()}

    return [
        {
            "id": p.id, "nombre": p.nombre, "tratamiento": p.tratamiento,
            "especialidad": p.especialidad,
            "iniciales": p.iniciales, "descripcion": p.descripcion,
            "duracion_min": p.duracion_min, "estado": p.estado or "activo",
            "correo": p.correo or getattr(usuarios_contacto.get(p.usuario_id), "correo", None), "rut": p.rut, "registro_profesional": p.registro_profesional, "usuario_id": p.usuario_id,
            "foto_url": p.foto_url, "color_identificador": p.color_identificador,
            # Jornada y colación vigentes: la agenda administrativa las muestra
            # (franja de colación y hora de salida). Sin estos campos la
            # pantalla no puede saber si el profesional tiene colación.
            "horario_inicio": p.horario_inicio, "horario_fin": p.horario_fin,
            "hora_almuerzo_inicio": p.hora_almuerzo_inicio,
            "hora_almuerzo_fin": p.hora_almuerzo_fin,
            # Agenda semanal por bloques aprobada (vacía si el profesional
            # usa su jornada simple). Fuente real de la colación y de los
            # días de atención en la agenda administrativa.
            "bloques_semanales": bloques_por_profesional.get(p.id, []),
        }
        for p in profesionales
    ]


def _exigir_superadmin_si_cambia_prescripcion(
    db: Session, current_user: dict, actual: Optional[str], nueva: Optional[str], *, profesional_id: Optional[int] = None,
) -> None:
    """
    La capacidad de recetar sale de la especialidad (capacidades_por_defecto). Por eso asignar o quitar una
    especialidad que prescribe equivale a otorgar o retirar esa capacidad y no puede hacerla un ADMIN con
    solo `profesionales.gestionar`: queda reservado al superadmin (el token ya fue validado por get_current_user).
    Cambiar entre especialidades que dejan igual la capacidad de prescribir sí lo puede hacer un ADMIN.
    """
    if prescribe(actual) == prescribe(nueva):
        return
    if normalizar_rol(current_user.get("rol")) is Role.SUPERADMIN:
        return
    registrar_evento_auditoria(
        db, current_user, "Denegó asignar una especialidad que prescribe", resultado="denegado",
        entidad="profesional", entidad_id=profesional_id,
        detalle=f"de={actual or '—'}; a={nueva or '—'}",
    )
    db.commit()
    raise HTTPException(
        status_code=403,
        detail="Solo el superadmin puede asignar o quitar una especialidad que habilita recetar.",
    )


@router.post("/profesionales")
def crear_profesional(
    datos: ProfesionalCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(
            Permission.PROFESIONALES_GESTIONAR
        )
    ),
):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    if not especialidad_permitida_por_alcance(
        alcance,
        datos.especialidad,
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "No tienes permiso para gestionar "
                "profesionales de esta especialidad."
            ),
        )

    if datos.rut and not validar_rut(datos.rut):
        raise HTTPException(
            status_code=400,
            detail="El RUT ingresado no es v?lido",
        )

    if not color_identificador_es_valido(
        datos.color_identificador
    ):
        raise HTTPException(
            status_code=400,
            detail="Color identificador no permitido",
        )

    _exigir_superadmin_si_cambia_prescripcion(db, current_user, None, datos.especialidad)

    if not password_cumple_politica(datos.password) or len(datos.password.encode("utf-8")) > 72:
        raise HTTPException(status_code=422, detail=PASSWORD_POLICY_MESSAGE + " Máximo 72 bytes UTF-8.")

    iniciales = datos.iniciales

    if not iniciales and datos.nombre:
        iniciales = _iniciales_de(datos.nombre)

    nuevo_usuario = Usuario(
        correo=datos.correo,
        password=hash_password(
            datos.password
        ),
        rol="profesional",
        nombre=datos.nombre,
        activo=True,
    )

    db.add(nuevo_usuario)

    # Obtener nuevo_usuario.id SIN commit, para poder crear
    # Profesional con el FK correcto.
    db.flush()

    nuevo_prof = Profesional(
        nombre=datos.nombre,
        tratamiento=datos.tratamiento,
        especialidad=datos.especialidad,
        iniciales=iniciales,
        descripcion=datos.descripcion or "",
        duracion_min=datos.duracion_min or 45,
        correo=datos.correo,
        rut=datos.rut,
        registro_profesional=datos.registro_profesional or None,
        estado="activo",
        usuario_id=nuevo_usuario.id,
        color_identificador=datos.color_identificador,
    )

    db.add(nuevo_prof)

    # Obtener nuevo_prof.id SIN commit para la auditor?a.
    db.flush()

    registrar_evento_auditoria(
        db,
        current_user,
        "Agreg? profesional",
        entidad="profesional",
        entidad_id=nuevo_prof.id,
        detalle=(
            f"{datos.nombre} ? "
            f"{datos.especialidad}"
        ),
    )

    # ?NICO commit: Usuario + Profesional + auditor?a,
    # misma transacci?n.
    db.commit()

    db.refresh(nuevo_prof)

    return nuevo_prof


@router.patch("/profesionales/{prof_id}")
def actualizar_profesional(
    prof_id: int,
    datos: ProfesionalUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(
            Permission.PROFESIONALES_GESTIONAR
        )
    ),
):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    prof = (
        db.query(Profesional)
        .filter(
            Profesional.id == prof_id
        )
        .first()
    )

    if (
        not prof
        or not especialidad_permitida_por_alcance(
            alcance,
            prof.especialidad,
        )
    ):
        # No revelar profesionales pertenecientes
        # a otra especialidad administrativa.
        raise HTTPException(
            status_code=404,
            detail="Profesional no encontrado",
        )

    if (
        datos.especialidad is not None
        and not especialidad_permitida_por_alcance(
            alcance,
            datos.especialidad,
        )
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "No tienes permiso para mover al profesional "
                "a esta especialidad."
            ),
        )

    if datos.rut and not validar_rut(datos.rut):
        raise HTTPException(
            status_code=400,
            detail="El RUT ingresado no es v?lido",
        )

    if (
        "color_identificador" in datos.model_fields_set
        and not color_identificador_es_valido(
            datos.color_identificador
        )
    ):
        raise HTTPException(
            status_code=400,
            detail="Color identificador no permitido",
        )

    if datos.especialidad is not None:
        _exigir_superadmin_si_cambia_prescripcion(
            db, current_user, prof.especialidad, datos.especialidad, profesional_id=prof.id,
        )

    usuario_contacto = db.query(Usuario).filter(Usuario.id == prof.usuario_id).first() if prof.usuario_id else None
    if datos.correo is not None:
        correo_ocupado = db.query(Usuario.id).filter(
            func.lower(Usuario.correo) == datos.correo,
            Usuario.id != prof.usuario_id,
        ).first()
        profesional_correo_ocupado = db.query(Profesional.id).filter(
            func.lower(Profesional.correo) == datos.correo,
            Profesional.id != prof.id,
        ).first()
        if correo_ocupado or profesional_correo_ocupado:
            raise HTTPException(status_code=409, detail="Ya existe un usuario o profesional con ese correo.")

    if datos.nombre is not None:
        prof.nombre = datos.nombre

    # tratamiento y color_identificador distinguen entre
    # "no enviado" y "enviado expl?citamente como null".
    if "tratamiento" in datos.model_fields_set:
        prof.tratamiento = datos.tratamiento

    if "color_identificador" in datos.model_fields_set:
        prof.color_identificador = datos.color_identificador

    if datos.especialidad is not None:
        prof.especialidad = datos.especialidad

    if datos.iniciales is not None:
        prof.iniciales = datos.iniciales

    if datos.descripcion is not None:
        prof.descripcion = datos.descripcion

    if datos.duracion_min is not None:
        prof.duracion_min = datos.duracion_min

    if datos.correo is not None:
        prof.correo = datos.correo
        if usuario_contacto:
            usuario_contacto.correo = datos.correo

    if datos.rut is not None:
        prof.rut = datos.rut
        if usuario_contacto:
            usuario_contacto.rut = datos.rut

    if datos.registro_profesional is not None:
        prof.registro_profesional = datos.registro_profesional or None  # "" lo quita

    if datos.estado is not None:
        prof.estado = datos.estado

    if datos.nombre and prof.usuario_id:
        usuario = (
            db.query(Usuario)
            .filter(
                Usuario.id == prof.usuario_id
            )
            .first()
        )

        if usuario:
            usuario.nombre = datos.nombre

    registrar_evento_auditoria(
        db,
        current_user,
        "Edit? profesional",
        entidad="profesional",
        entidad_id=prof_id,
        detalle=prof.nombre,
    )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="El correo ya está en uso.")
    db.refresh(prof)

    return prof


@router.delete("/profesionales/{prof_id}")
def eliminar_profesional(
    prof_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(
            Permission.PROFESIONALES_GESTIONAR
        )
    ),
):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    prof = (
        db.query(Profesional)
        .filter(
            Profesional.id == prof_id
        )
        .first()
    )

    if (
        not prof
        or not especialidad_permitida_por_alcance(
            alcance,
            prof.especialidad,
        )
    ):
        # No revelar profesionales pertenecientes
        # a otra especialidad administrativa.
        raise HTTPException(
            status_code=404,
            detail="Profesional no encontrado",
        )

    citas = (
        db.query(Cita)
        .filter(
            Cita.profesional_id == prof_id,
            Cita.estado == "pendiente",
        )
        .all()
    )

    for cita in citas:
        est = (
            db.query(Usuario)
            .filter(
                Usuario.id == cita.estudiante_id
            )
            .first()
        )

        cita.estado = "cancelada"
        cita.cancelada_por_admin = True
        cita.motivo_cancelacion = (
            "Profesional eliminado del sistema"
        )

        # Registro de auditoría de la agenda: una fila POR CITA, no solo
        # el evento agregado "Eliminó profesional" de más abajo. Así el
        # historial de cada cita anulada queda consultable por
        # entidad="cita"/entidad_id, con actor y timestamp exactos.
        registrar_evento_cita(
            db, current_user, "Canceló cita",
            cita=cita,
            detalle=(
                f"{describir_cita(cita)}. Estado: pendiente → cancelada. "
                f"Motivo: profesional eliminado del sistema."
            ),
        )

        db.add(
            Notificacion(
                usuario_id=cita.estudiante_id,
                mensaje=(
                    f"Tu cita del {cita.fecha} a las "
                    f"{cita.hora} fue cancelada porque el "
                    "profesional ya no est? disponible en SESAES."
                ),
                tipo="cancelacion",
            )
        )

        simular_envio_correo(
            db,
            destinatario=(
                est.correo
                if est
                else "?"
            ),
            asunto="SESAES ? Cancelaci?n de cita",
            cuerpo=(
                f"Tu cita del {cita.fecha} a las "
                f"{cita.hora} fue cancelada."
            ),
            tipo="cancelacion",
            referencia_id=cita.id,
        )

    if prof.usuario_id:
        usuario = (
            db.query(Usuario)
            .filter(
                Usuario.id == prof.usuario_id
            )
            .first()
        )

        if usuario:
            usuario.activo = False

    nombre_prof = prof.nombre

    db.delete(prof)

    registrar_evento_auditoria(
        db,
        current_user,
        "Elimin? profesional",
        entidad="profesional",
        entidad_id=prof_id,
        detalle=(
            f"{nombre_prof} ? "
            f"{len(citas)} citas canceladas"
        ),
    )

    db.commit()

    return {
        "message": "Profesional eliminado correctamente"
    }


@router.patch("/profesionales/{prof_id}/estado")
def cambiar_estado_profesional(
    prof_id: int,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(
            Permission.PROFESIONALES_GESTIONAR
        )
    ),
):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    prof = (
        db.query(Profesional)
        .filter(
            Profesional.id == prof_id
        )
        .first()
    )

    if (
        not prof
        or not especialidad_permitida_por_alcance(
            alcance,
            prof.especialidad,
        )
    ):
        # No revelar profesionales fuera del alcance
        # administrativo efectivo.
        raise HTTPException(
            status_code=404,
            detail="Profesional no encontrado",
        )

    estado_anterior = prof.estado or "activo"
    estado_nuevo = body.get(
        "estado",
        "activo",
    )
    cancelar_citas = body.get(
        "cancelar_citas",
        False,
    )
    fecha_afectada = body.get(
        "fecha",
        ahora_local().date().isoformat(),
    )
    motivo = body.get("motivo")

    prof.estado = estado_nuevo

    db.add(
        HistorialEstadoProfesional(
            profesional_id=prof_id,
            estado_anterior=estado_anterior,
            estado_nuevo=estado_nuevo,
            motivo=motivo,
            registrado_por=None,
        )
    )

    registrar_evento_auditoria(
        db,
        current_user,
        "Cambi? estado de profesional",
        entidad="profesional",
        entidad_id=prof_id,
        detalle=(
            f"{prof.nombre}: "
            f"{estado_anterior} ? {estado_nuevo}"
        ),
    )

    # Se conserva el commit hist?rico previo a la eventual
    # cancelaci?n masiva de citas.
    db.commit()

    if cancelar_citas:
        citas = (
            db.query(Cita)
            .filter(
                Cita.profesional_id == prof_id,
                Cita.fecha == fecha_afectada,
                Cita.estado == "pendiente",
            )
            .all()
        )

        for cita in citas:
            est = (
                db.query(Usuario)
                .filter(
                    Usuario.id == cita.estudiante_id
                )
                .first()
            )

            cita.estado = "cancelada"
            cita.cancelada_por_admin = True
            cita.motivo_cancelacion = (
                f"Profesional: {estado_nuevo}"
            )

            # Registro de auditoría de la agenda: una fila POR CITA
            # anulada por el cambio de estado masivo del profesional.
            registrar_evento_cita(
                db, current_user, "Canceló cita",
                cita=cita,
                detalle=(
                    f"{describir_cita(cita)}. Estado: pendiente → cancelada. "
                    f"Motivo: profesional {estado_nuevo}."
                ),
            )

            db.add(
                Notificacion(
                    usuario_id=cita.estudiante_id,
                    mensaje=(
                        "Tu cita fue cancelada por fuerza mayor. "
                        "Puedes reagendar tu hora cuando lo desees "
                        "desde tu dashboard."
                    ),
                    tipo="cancelacion",
                )
            )

            simular_envio_correo(
                db,
                destinatario=(
                    est.correo
                    if est
                    else "?"
                ),
                asunto="SESAES ? Tu cita fue cancelada",
                cuerpo=(
                    f"Tu cita del {cita.fecha} a las "
                    f"{cita.hora} fue cancelada por fuerza mayor."
                ),
                tipo="cancelacion",
                referencia_id=cita.id,
            )

        registrar_evento_auditoria(
            db,
            current_user,
            "Cancel? citas masivas",
            entidad="profesional",
            entidad_id=prof_id,
            detalle=(
                f"{prof.nombre} ? "
                f"{len(citas)} citas el {fecha_afectada}"
            ),
        )

        db.commit()

        return {
            "message": (
                f"Estado '{estado_nuevo}'. "
                f"{len(citas)} citas canceladas."
            ),
            "citas_canceladas": len(citas),
        }

    return {
        "message": (
            f"Estado actualizado a '{estado_nuevo}'"
        )
    }


@router.get("/profesionales/{prof_id}/historial-estados")
def get_historial_estados(
    prof_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(Permission.PROFESIONALES_VER)
    ),
):
    """
    Devuelve el historial administrativo de estados de un
    profesional visible dentro del alcance efectivo.
    """
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    prof = (
        db.query(Profesional)
        .filter(
            Profesional.id == prof_id
        )
        .first()
    )

    if (
        not prof
        or not especialidad_permitida_por_alcance(
            alcance,
            prof.especialidad,
        )
    ):
        # No revelar si existe un profesional perteneciente
        # a otra especialidad administrativa.
        raise HTTPException(
            status_code=404,
            detail="Profesional no encontrado",
        )

    registros = (
        db.query(HistorialEstadoProfesional)
        .filter(
            HistorialEstadoProfesional.profesional_id == prof_id
        )
        .order_by(
            HistorialEstadoProfesional.fecha.desc()
        )
        .all()
    )

    return [
        {
            "id": r.id,
            "estado_anterior": r.estado_anterior,
            "estado_nuevo": r.estado_nuevo,
            "motivo": r.motivo,
            "fecha": (
                r.fecha.isoformat()
                if r.fecha
                else None
            ),
        }
        for r in registros
    ]


# ══════════════════════════════════════
# CITAS URGENTES
# ══════════════════════════════════════
#
# A.2 — decisión explícita: este endpoint NO pasa por
# evaluar_disponibilidad_slot() (app.services.agenda_disponibilidad_service).
# A.2 conserva la semántica actual de urgencias y no la redefine; su
# relación definitiva con disponibilidad se decidirá en la fase
# específica de urgencias/emergencias.

@router.post("/citas/urgente")
def crear_cita_urgente(cita: CitaCreate, db: Session = Depends(get_db), current_user: dict = Depends(require_effective_permission(Permission.AGENDA_GESTIONAR))):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    # A.3 (v3) — canonicalizar la fecha UNA sola vez, antes de CUALQUIER
    # query que dependa de ella, y reutilizar exactamente ese mismo
    # valor en todo el resto del flujo (DiaCerrado, lock,
    # hay_solapamiento_con_cita_activa, INSERT de Cita.fecha) — ver
    # canonicalizar_fecha_valida() en agenda_disponibilidad_service.py.
    # Una fecha no interpretable nunca se mutasilenciosamente ni se deja
    # pasar: se rechaza acá mismo con 400, antes de la consulta de
    # DiaCerrado que existía antes de esta corrección y que comparaba
    # contra el string crudo.
    try:
        fecha_canon = canonicalizar_fecha_valida(cita.fecha)
    except SlotInvalidoError as exc:
        raise HTTPException(status_code=400, detail=exc.mensaje)

    if db.query(DiaCerrado).filter(DiaCerrado.fecha == fecha_canon).first():
        raise HTTPException(status_code=400, detail="El centro permanece cerrado ese día. Elige otra fecha.")

    prof = db.query(Profesional).filter(Profesional.id == cita.profesional_id).first()
    if not prof:
        raise HTTPException(
            status_code=404,
            detail="Profesional no encontrado",
        )

    if not especialidad_permitida_por_alcance(
        alcance,
        prof.especialidad,
    ):
        # No revelar que existe un profesional fuera del
        # alcance administrativo del usuario.
        raise HTTPException(
            status_code=404,
            detail="Profesional no encontrado",
        )
    est = db.query(Usuario).filter(Usuario.id == cita.estudiante_id).first()
    if not est or est.rol != "estudiante":
        raise HTTPException(
            status_code=400,
            detail="El paciente seleccionado no corresponde a una cuenta de estudiante."
        )
    # A.3 (v3) — se guarda fecha_canon, NUNCA cita.fecha crudo: es la
    # misma forma canónica ya usada arriba para DiaCerrado (ver
    # canonicalizar_fecha_valida()); se reutiliza también abajo para el
    # lock y hay_solapamiento_con_cita_activa. Guardar el string crudo
    # aquí era precisamente el hueco que A.3 (v2) dejaba abierto.
    # A.4.1 — mismo criterio de origen que POST /citas (ver
    # app.services.cita_origen_service): current_user ya viene resuelto
    # por get_current_user() contra el estado ACTUAL de Usuario en BD.
    # A.4.1 NO cambia nada más de este endpoint: sigue sin pasar por
    # evaluar_disponibilidad_slot(), sigue sin crear CitaSobrecupo, y
    # conserva exactamente su auditoría actual ("Creó cita urgente").
    origen = resolver_origen_cita(db, current_user)

    nueva = Cita(estudiante_id=cita.estudiante_id, profesional_id=cita.profesional_id,
                 fecha=fecha_canon, hora=cita.hora, observaciones=cita.observaciones,
                 estado="pendiente", urgente=True,
                 creado_por_usuario_id=origen.creado_por_usuario_id,
                 creado_por_rol=origen.creado_por_rol,
                 creado_por_perfil=origen.creado_por_perfil)

    # A.3 — concurrencia/doble-reserva, y cierre del hueco de ocupación
    # que este endpoint tenía desde A.2 (ver diagnóstico de A.3):
    # crear_cita_urgente() deliberadamente NO llama a
    # evaluar_disponibilidad_slot() — no evalúa grilla, jornada,
    # colación ni cierre de centro, decisión histórica de A.2 que A.3
    # NO amplía (su relación definitiva con disponibilidad estructural
    # sigue pendiente de la fase específica de urgencias/emergencias).
    # Pero SÍ debe protegerse, como cualquier otro canal, de dejar dos
    # citas activas solapadas para el mismo profesional — ese es el
    # objetivo mínimo obligatorio de A.3, y hoy este endpoint podía
    # solapar una cita activa incluso SIN ninguna carrera de por medio,
    # simplemente porque nunca comprobaba ocupación.
    #
    # El lock debe adquirirse ANTES de comprobar solapamiento, y la
    # comprobación debe repetirse DENTRO de él — evaluar antes del lock
    # y confiar en que el resultado siga vigente al insertar es
    # exactamente la carrera que esto existe para cerrar (ver
    # adquirir_lock_agenda_profesional_fecha()).
    #
    # urgente=True NO es un permiso para crear una segunda cita encima
    # de otra activa: si hay solapamiento, 409 — nunca se convierte
    # automáticamente en sobrecupo (que además este endpoint ni
    # siquiera expone hoy; ver CitaCreate.sobrecupo, ignorado acá).
    adquirir_lock_agenda_profesional_fecha(
        db,
        profesional_id=cita.profesional_id,
        fecha=fecha_canon,
    )
    # Horario semanal por bloques APROBADO — bloqueo estricto: este
    # endpoint no pasa por evaluar_disponibilidad_slot() (decisión
    # histórica de A.2), así que sin esta comprobación una urgencia
    # podía caer en un día que el profesional no trabaja, fuera de sus
    # bloques o durante su colación aprobada. validar_horario_aprobado_slot()
    # aplica SOLO esa regla (no la grilla, ni cierres, ni jornada simple),
    # sin ampliar el resto de la semántica de urgencias, y devuelve el
    # motivo concreto para que el 400 lo detalle. Es un bloqueo absoluto:
    # ni Admin ni Super Admin lo pueden forzar con sobrecupo.
    mensaje_horario = validar_horario_aprobado_slot(
        db,
        profesional=prof,
        fecha=fecha_canon,
        hora=cita.hora,
    )
    if mensaje_horario:
        raise HTTPException(status_code=400, detail=mensaje_horario)
    # A.3 (v2) — fecha/hora no interpretables deben rechazarse con 400
    # ANTES de decidir si hay solapamiento: nunca "no hay solapamiento"
    # por defecto (fail-open), porque este endpoint no pasa por
    # evaluar_disponibilidad_slot() y no tiene otra red de validación
    # de formato. Ver SlotInvalidoError en agenda_disponibilidad_service.py.
    # (v3) — `fecha` ya se canonicalizó y validó arriba con
    # canonicalizar_fecha_valida(); este try/except queda por si
    # `hora` es la que resulta inválida (fecha ya no puede fallar acá).
    try:
        hay_conflicto = hay_solapamiento_con_cita_activa(
            db,
            profesional=prof,
            fecha=fecha_canon,
            hora=cita.hora,
        )
    except SlotInvalidoError as exc:
        raise HTTPException(status_code=400, detail=exc.mensaje)

    if hay_conflicto:
        raise HTTPException(
            status_code=409,
            detail="Esa hora ya está reservada por otra cita activa. Elige otra hora.",
        )

    db.add(nueva)
    try:
        # SA-2 — transaccionalidad: flush() envía el INSERT de `nueva` a la
        # base de datos SIN hacer commit todavía. Esto basta para obtener
        # nueva.id (necesario para el correo y la auditoría) y para que
        # cualquier IntegrityError real de este INSERT (p. ej. violación de
        # FK) se detecte antes de continuar, sin partir la transacción en
        # dos commits separados.
        #
        # A.3 — este except sigue sin ser (nunca lo fue) la protección
        # contra doble reserva: Cita no tiene, ni tuvo nunca, ningún
        # UniqueConstraint/Index único sobre profesional_id + fecha +
        # hora (confirmado en el diagnóstico de A.3; el aviso explícito
        # que existía antes en este mismo bloque ya lo señalaba
        # correctamente). La protección real contra doble
        # reserva/concurrencia es, desde A.3,
        # adquirir_lock_agenda_profesional_fecha() +
        # hay_solapamiento_con_cita_activa() evaluados DENTRO de ese
        # lock, arriba. Este bloque se conserva solo como red de
        # seguridad genérica ante cualquier otra violación de
        # integridad real (p. ej. FK), no como mecanismo de
        # concurrencia.
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Esa hora acaba de ser reservada por otra persona. Por favor elige otra."
        )

    simular_envio_correo(db, destinatario=est.correo if est else "—",
        asunto="SESAES — Cita urgente agendada",
        cuerpo=f"Se agendó una cita URGENTE para el {cita.fecha} a las {cita.hora} con {prof.nombre}.",
        tipo="urgente", referencia_id=nueva.id)

    registrar_evento_auditoria(
        db, current_user, "Creó cita urgente",
        entidad="cita", entidad_id=nueva.id,
        detalle=f"Estudiante: {est.nombre if est else cita.estudiante_id} — {prof.nombre} ({cita.fecha} {cita.hora})",
    )

    db.commit()  # ÚNICO commit: Cita + log de correo (correo_log) + auditoría, misma transacción
    db.refresh(nueva)
    return {"id": nueva.id, "profesional": prof.nombre, "especialidad": prof.especialidad,
            "fecha": nueva.fecha, "hora": nueva.hora, "urgente": True, "estado": nueva.estado}


@router.patch("/citas/{cita_id}/cancelar")
def cancelar_cita_admin(
    cita_id: int,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(Permission.AGENDA_GESTIONAR)
    ),
):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    cita = (
        db.query(Cita)
        .filter(
            Cita.id == cita_id
        )
        .first()
    )

    if not cita:
        raise HTTPException(
            status_code=404,
            detail="Cita no encontrada",
        )

    prof = (
        db.query(Profesional)
        .filter(
            Profesional.id == cita.profesional_id
        )
        .first()
    )

    if (
        not prof
        or not especialidad_permitida_por_alcance(
            alcance,
            prof.especialidad,
        )
    ):
        # No revelar la existencia de citas pertenecientes
        # a profesionales fuera del alcance administrativo.
        raise HTTPException(
            status_code=404,
            detail="Cita no encontrada",
        )

    est = (
        db.query(Usuario)
        .filter(
            Usuario.id == cita.estudiante_id
        )
        .first()
    )

    motivo = body.get(
        "motivo",
        "Cancelada por administrador",
    )

    cita.estado = "cancelada"
    cita.cancelada_por_admin = True
    cita.motivo_cancelacion = motivo

    db.add(
        Notificacion(
            usuario_id=cita.estudiante_id,
            mensaje=(
                "Tu cita fue cancelada por fuerza mayor. "
                "Puedes reagendar tu hora cuando lo desees "
                "desde tu dashboard."
            ),
            tipo="cancelacion",
        )
    )

    simular_envio_correo(
        db,
        destinatario=(
            est.correo
            if est
            else "?"
        ),
        asunto="SESAES ? Tu cita fue cancelada",
        cuerpo=(
            f"Tu cita del {cita.fecha} a las {cita.hora} "
            f"con {prof.nombre} fue cancelada."
        ),
        tipo="cancelacion",
        referencia_id=cita_id,
    )

    registrar_evento_auditoria(
        db,
        current_user,
        "Cancel? cita",
        entidad="cita",
        entidad_id=cita_id,
        detalle=(
            f"Estudiante: "
            f"{est.nombre if est else '?'} ? "
            f"{prof.nombre} ? "
            f"{cita.fecha} {cita.hora}"
        ),
    )

    db.commit()

    return {
        "message": "Cita cancelada y estudiante notificado"
    }


@router.patch("/citas/{cita_id}/prioridad")
def cambiar_prioridad_cita(
    cita_id: int,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(Permission.AGENDA_GESTIONAR)
    ),
):
    """
    Cambia la prioridad administrativa de una cita existente.

    La acci?n solo puede aplicarse a citas cuyo profesional se
    encuentre dentro del alcance administrativo efectivo.
    """
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    cita = (
        db.query(Cita)
        .filter(
            Cita.id == cita_id
        )
        .first()
    )

    if not cita:
        raise HTTPException(
            status_code=404,
            detail="Cita no encontrada",
        )

    prof = (
        db.query(Profesional)
        .filter(
            Profesional.id == cita.profesional_id
        )
        .first()
    )

    if (
        not prof
        or not especialidad_permitida_por_alcance(
            alcance,
            prof.especialidad,
        )
    ):
        # No revelar la existencia ni el estado de una cita
        # perteneciente a otra especialidad.
        raise HTTPException(
            status_code=404,
            detail="Cita no encontrada",
        )

    if cita.estado in (
        "cancelada",
        "completada",
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "No se puede cambiar la prioridad de una cita "
                "cancelada o ya completada."
            ),
        )

    nuevo_valor = bool(
        body.get(
            "urgente",
            False,
        )
    )

    cita.urgente = nuevo_valor

    est = (
        db.query(Usuario)
        .filter(
            Usuario.id == cita.estudiante_id
        )
        .first()
    )

    if nuevo_valor:
        db.add(
            Notificacion(
                usuario_id=cita.estudiante_id,
                mensaje=(
                    f"Tu cita del {cita.fecha} a las "
                    f"{cita.hora} fue marcada como urgente "
                    "por administraci?n."
                ),
                tipo="urgente",
            )
        )

    registrar_evento_auditoria(
        db,
        current_user,
        (
            "Marc? cita como urgente"
            if nuevo_valor
            else "Quit? prioridad urgente a cita"
        ),
        entidad="cita",
        entidad_id=cita_id,
        detalle=(
            f"Estudiante: "
            f"{est.nombre if est else '?'} ? "
            f"{prof.nombre} ? "
            f"{cita.fecha} {cita.hora}"
        ),
    )

    db.commit()

    return {
        "id": cita.id,
        "urgente": cita.urgente,
        "estado": cita.estado,
    }


# ══════════════════════════════════════
# DÍAS CERRADOS — el centro completo no atiende ese día
# ══════════════════════════════════════
# A diferencia de un feriado "normal" (que solo se marca visualmente, sin
# bloquear el agendamiento), un día cerrado SÍ bloquea por completo el
# agendamiento para cualquier profesional, y cancela + notifica
# automáticamente cualquier cita que ya existiera para esa fecha.

@router.get("/dias-cerrados")
def listar_dias_cerrados(
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(Permission.AGENDA_VER)
    ),
):
    """
    Devuelve los d?as en que el centro completo est? cerrado.

    Esta informaci?n es institucional y no se filtra por
    especialidad: cualquier administrador con permiso de lectura
    de agenda necesita conocer los cierres que afectan al centro.
    """
    dias = (
        db.query(DiaCerrado)
        .order_by(DiaCerrado.fecha)
        .all()
    )

    return [
        {
            "id": d.id,
            "fecha": d.fecha,
            "motivo": d.motivo,
            "fecha_creacion": d.fecha_creacion,
        }
        for d in dias
    ]


@router.post("/dias-cerrados")
def crear_dia_cerrado(body: dict, db: Session = Depends(get_db), current_user: dict = Depends(require_effective_permission(Permission.AGENDA_GESTIONAR))):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if (
        alcance is None
        or not alcance.institucional
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "Esta operaci?n requiere alcance "
                "administrativo institucional."
            ),
        )

    fecha  = body.get("fecha")
    motivo = body.get("motivo") or "El centro permanecerá cerrado este día."
    if not fecha:
        raise HTTPException(status_code=400, detail="Debes indicar la fecha a cerrar.")
    # Misma forma canónica que usa la agenda: "2026-12-1" y "2026-12-01" son el mismo día. Antes se
    # guardaba el texto crudo y el cierre quedaba registrado sin cancelar ninguna cita.
    try:
        fecha = canonicalizar_fecha_valida(fecha)
    except SlotInvalidoError:
        raise HTTPException(status_code=400, detail="La fecha indicada no es válida.")

    ya_existe = db.query(DiaCerrado).filter(DiaCerrado.fecha == fecha).first()
    if ya_existe:
        raise HTTPException(status_code=400, detail="Ese día ya está marcado como cerrado.")

    dia = DiaCerrado(fecha=fecha, motivo=motivo, creado_por=current_user["id"])
    db.add(dia)

    # Cancelar y notificar TODAS las citas pendientes de ese día,
    # sin importar el profesional.
    citas_afectadas = db.query(Cita).filter(Cita.fecha == fecha, Cita.estado == "pendiente").all()
    detalle_citas_canceladas = []
    for cita in citas_afectadas:
        cita.estado = "cancelada"
        cita.cancelada_por_admin = True
        cita.motivo_cancelacion = f"El centro permanecerá cerrado el {fecha}. {motivo}"

        # Registro de auditoría de la agenda: una fila POR CITA
        # anulada por el cierre institucional del día.
        registrar_evento_cita(
            db, current_user, "Canceló cita",
            cita=cita,
            detalle=(
                f"{describir_cita(cita)}. Estado: pendiente → cancelada. "
                f"Motivo: centro cerrado ({motivo})."
            ),
        )

        est = db.query(Usuario).filter(Usuario.id == cita.estudiante_id).first()
        prof = db.query(Profesional).filter(Profesional.id == cita.profesional_id).first()

        detalle_citas_canceladas.append({
            "cita_id": cita.id,
            "estudiante": est.nombre if est else "—",
            "rut": est.rut if est else "—",
            "correo": est.correo if est else "—",
            "profesional": prof.nombre if prof else "—",
            "especialidad": prof.especialidad if prof else "—",
            "hora": cita.hora,
        })

        db.add(Notificacion(
            usuario_id=cita.estudiante_id,
            mensaje=f"Tu cita del {fecha} fue cancelada: el centro permanecerá cerrado ese día. "
                    f"Puedes reagendar cuando quieras desde tu dashboard.",
            tipo="cancelacion"
        ))
        simular_envio_correo(db,
            destinatario=est.correo if est else "—",
            asunto="SESAES — Tu cita fue cancelada (centro cerrado)",
            cuerpo=f"Tu cita del {fecha} a las {cita.hora} con {prof.nombre if prof else ''} fue cancelada "
                   f"porque el centro permanecerá cerrado ese día. Motivo: {motivo}. "
                   f"Puedes reagendar cuando quieras desde tu dashboard.",
            tipo="cancelacion", referencia_id=cita.id
        )

    registrar_evento_auditoria(db, current_user, "Cerró el centro un día completo",
                                entidad="dia_cerrado", entidad_id=None,
                                detalle=f"{fecha} — {motivo} ({len(citas_afectadas)} citas canceladas y notificadas)")
    db.commit()
    db.refresh(dia)
    return {
        "message": f"Día {fecha} cerrado correctamente.",
        "id": dia.id,
        "citas_canceladas": len(citas_afectadas),
        "detalle_citas_canceladas": detalle_citas_canceladas
    }


@router.get("/dias-cerrados/{dia_id}/citas")
def citas_canceladas_por_dia_cerrado(
    dia_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(Permission.AGENDA_VER)
    ),
):
    """
    Detalle administrativo de las citas canceladas en un d?a
    de cierre institucional.

    El cierre es informaci?n global, pero las personas y citas
    mostradas respetan el alcance administrativo efectivo.
    """
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    dia = (
        db.query(DiaCerrado)
        .filter(
            DiaCerrado.id == dia_id
        )
        .first()
    )

    if not dia:
        raise HTTPException(
            status_code=404,
            detail="D?a cerrado no encontrado",
        )

    ids_profesionales = None

    if not alcance.institucional:
        ids_profesionales = _ids_profesionales_en_alcance(
            db,
            alcance,
        )

        if not ids_profesionales:
            return []

    query = db.query(Cita).filter(
        Cita.fecha == dia.fecha,
        Cita.cancelada_por_admin == True,  # noqa: E712
    )

    if ids_profesionales is not None:
        query = query.filter(
            Cita.profesional_id.in_(
                ids_profesionales
            )
        )

    citas = query.all()

    resultado = []

    for cita in citas:
        est = (
            db.query(Usuario)
            .filter(
                Usuario.id == cita.estudiante_id
            )
            .first()
        )

        prof = (
            db.query(Profesional)
            .filter(
                Profesional.id == cita.profesional_id
            )
            .first()
        )

        resultado.append({
            "cita_id": cita.id,
            "estudiante": (
                est.nombre
                if est
                else "?"
            ),
            "rut": (
                est.rut
                if est
                else "?"
            ),
            "correo": (
                est.correo
                if est
                else "?"
            ),
            "profesional": (
                prof.nombre
                if prof
                else "?"
            ),
            "especialidad": (
                prof.especialidad
                if prof
                else "?"
            ),
            "hora": cita.hora,
        })

    return resultado


@router.delete("/dias-cerrados/{dia_id}")
def eliminar_dia_cerrado(dia_id: int, db: Session = Depends(get_db), current_user: dict = Depends(require_effective_permission(Permission.AGENDA_GESTIONAR))):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if (
        alcance is None
        or not alcance.institucional
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "Esta operaci?n requiere alcance "
                "administrativo institucional."
            ),
        )

    dia = db.query(DiaCerrado).filter(DiaCerrado.id == dia_id).first()
    if not dia:
        raise HTTPException(status_code=404, detail="Día cerrado no encontrado")
    registrar_evento_auditoria(db, current_user, "Reabrió un día previamente cerrado",
                                entidad="dia_cerrado", entidad_id=dia_id, detalle=dia.fecha)
    db.delete(dia)
    db.commit()
    return {"message": "Día reabierto correctamente. Las citas ya canceladas no se restauran automáticamente."}


# ══════════════════════════════════════
# HISTORIAL CON FILTROS — fix búsqueda
# ══════════════════════════════════════

# ══════════════════════════════════════
# REPORTES — resumen (Vista general y pestañas) y su PDF
# ══════════════════════════════════════

def _iniciales_de(nombre: str | None) -> str:
    """
    Iniciales = primer nombre + primer apellido. Con nombres compuestos el
    primer apellido cae en el punto medio de las palabras, redondeando hacia
    arriba (con cantidad impar, la palabra extra queda del lado de los
    nombres). Misma regla que inicialesDe en admin-citas.utils.ts.
    """
    partes = str(nombre or "").split()
    if not partes:
        return "?"
    if len(partes) == 1:
        return partes[0][0].upper()
    mitad = (len(partes) + 1) // 2
    return (partes[0][0] + partes[mitad][0]).upper()


def _construir_resumen_reportes(
    db: Session,
    current_user: dict,
    *,
    fecha_inicio: str | None = None,
    fecha_fin: str | None = None,
    especialidad: str | None = None,
    carrera: str | None = None,
    profesional_id: int | None = None,
    estado: str | None = None,
    prioridad: str | None = None,
    limite_ultimas: int = 10,
) -> dict:
    """
    Única fuente del resumen: la usan el JSON y el PDF. El alcance se resuelve
    ANTES de cualquier filtro del request; los filtros solo pueden reducirlo.
    """
    alcance = obtener_alcance_administrativo_efectivo(db, current_user)
    if alcance is None:
        raise HTTPException(status_code=403, detail="No tienes acceso al alcance solicitado.")

    ids_profesionales = None
    if not alcance.institucional:
        ids_profesionales = _ids_profesionales_en_alcance(db, alcance)

    return reportes_svc.calcular_resumen(
        db, ids_profesionales,
        fecha_inicio=fecha_inicio, fecha_fin=fecha_fin,
        especialidad=especialidad, carrera=carrera, profesional_id=profesional_id,
        estado=estado, prioridad=prioridad, limite_ultimas=limite_ultimas,
    )


@router.get("/reportes/resumen")
def get_reportes_resumen(
    fecha_inicio: str | None = None,
    fecha_fin: str | None = None,
    especialidad: str | None = None,
    carrera: str | None = None,
    profesional_id: int | None = None,
    estado: str | None = None,
    prioridad: str | None = None,
    limite_ultimas: int = 10,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_effective_permission(Permission.REPORTES_VER)),
):
    return _construir_resumen_reportes(
        db, current_user,
        fecha_inicio=fecha_inicio, fecha_fin=fecha_fin, especialidad=especialidad,
        carrera=carrera, profesional_id=profesional_id, estado=estado,
        prioridad=prioridad, limite_ultimas=limite_ultimas,
    )


@router.get("/reportes/resumen/pdf")
def get_reportes_resumen_pdf(
    fecha_inicio: str | None = None,
    fecha_fin: str | None = None,
    especialidad: str | None = None,
    carrera: str | None = None,
    profesional_id: int | None = None,
    estado: str | None = None,
    prioridad: str | None = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_effective_permission(Permission.REPORTES_VER)),
):
    """PDF administrativo con los mismos números que el JSON; deja registro de auditoría."""
    resumen = _construir_resumen_reportes(
        db, current_user,
        fecha_inicio=fecha_inicio, fecha_fin=fecha_fin, especialidad=especialidad,
        carrera=carrera, profesional_id=profesional_id, estado=estado,
        prioridad=prioridad, limite_ultimas=20,
    )
    nombre_profesional = None
    if profesional_id:
        prof = db.query(Profesional.nombre).filter(Profesional.id == profesional_id).first()
        nombre_profesional = prof[0] if prof else str(profesional_id)

    contenido = reportes_svc.renderizar_pdf(
        resumen,
        {
            "Especialidad": especialidad, "Carrera": carrera, "Profesional": nombre_profesional,
            "Estado": estado, "Prioridad": prioridad,
        },
    )
    periodo = resumen["periodo"]
    registrar_evento_auditoria(
        db, current_user, "Exportó el reporte de atenciones (PDF)",
        entidad="reportes",
        detalle=f"Período {periodo['fecha_inicio']} a {periodo['fecha_fin']}",
    )
    db.commit()
    return StreamingResponse(
        io.BytesIO(contenido),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="reporte-atenciones-{periodo["fecha_fin"]}.pdf"'},
    )


@router.get("/reportes/resumen/excel")
def get_reportes_resumen_excel(
    fecha_inicio: str | None = None,
    fecha_fin: str | None = None,
    especialidad: str | None = None,
    carrera: str | None = None,
    profesional_id: int | None = None,
    estado: str | None = None,
    prioridad: str | None = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_effective_permission(Permission.REPORTES_VER)),
):
    """
    Excel (.xlsx real, OpenPyXL) con el mismo resumen que el JSON y el PDF:
    atenciones, citas por estado, profesionales con su tasa de inasistencia,
    evolución semanal, inasistencias por fecha y últimas atenciones.

    No recalcula nada: consume `_construir_resumen_reportes`, la única
    fuente de verdad de los indicadores. Registra auditoría con el actor
    derivado de current_user.
    """
    resumen = _construir_resumen_reportes(
        db, current_user,
        fecha_inicio=fecha_inicio, fecha_fin=fecha_fin,
        especialidad=especialidad, carrera=carrera,
        profesional_id=profesional_id, estado=estado, prioridad=prioridad,
        limite_ultimas=reportes_svc.MAX_ULTIMAS,
    )
    nombre_profesional = None
    if profesional_id:
        prof = db.query(Profesional.nombre).filter(Profesional.id == profesional_id).first()
        nombre_profesional = prof[0] if prof else str(profesional_id)

    contenido = reportes_export_svc.renderizar_excel(
        resumen,
        {
            "Especialidad": especialidad,
            "Carrera": carrera,
            "Profesional": nombre_profesional,
            "Estado": estado,
            "Prioridad": prioridad,
        },
    )
    periodo = resumen["periodo"]
    registrar_evento_auditoria(
        db, current_user,
        "Exportó el reporte de atenciones e inasistencias (Excel)",
        entidad="reportes",
        detalle=f"Período {periodo['fecha_inicio']} a {periodo['fecha_fin']}",
    )
    db.commit()
    return StreamingResponse(
        io.BytesIO(contenido),
        media_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
        headers={
            "Content-Disposition": (
                'attachment; filename="reporte-atenciones-inasistencias-'
                f'{periodo["fecha_fin"]}.xlsx"'
            )
        },
    )


@router.get("/historial")
def get_historial_admin(
    estudiante: str = None,
    fecha_inicio: str = None,
    fecha_fin: str = None,
    especialidad: str = None,
    estado: str = None,
    profesional_id: int = None,
    carrera: str = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_effective_permission(Permission.REPORTES_VER)
    ),
):
    alcance = obtener_alcance_administrativo_efectivo(
        db,
        current_user,
    )

    if alcance is None:
        raise HTTPException(
            status_code=403,
            detail="No tienes acceso al alcance solicitado.",
        )

    ids_profesionales = None

    if not alcance.institucional:
        ids_profesionales = _ids_profesionales_en_alcance(
            db,
            alcance,
        )

        if not ids_profesionales:
            return []

    query = (
        db.query(Cita)
        .join(
            Profesional,
            Cita.profesional_id == Profesional.id,
        )
        .join(
            Usuario,
            Cita.estudiante_id == Usuario.id,
        )
    )

    # El alcance se aplica antes de cualquier filtro solicitado.
    # Los filtros del request solo pueden reducir este conjunto.
    if ids_profesionales is not None:
        query = query.filter(
            Cita.profesional_id.in_(
                ids_profesionales
            )
        )

    # Búsqueda tolerante (mayúsculas, tildes, espacios, parcial, palabras en
    # cualquier orden; RUT con o sin puntos/guion). Solo COMPARA: los datos
    # devueltos y exportados son los originales.
    condicion_estudiante = filtro_texto(
        [Usuario.nombre], estudiante, columnas_rut=[Usuario.rut]
    )
    if condicion_estudiante is not None:
        query = query.filter(condicion_estudiante)

    if fecha_inicio:
        query = query.filter(
            Cita.fecha >= fecha_inicio
        )

    if fecha_fin:
        query = query.filter(
            Cita.fecha <= fecha_fin
        )

    condicion_especialidad = igual_normalizado(Profesional.especialidad, especialidad)
    if condicion_especialidad is not None:
        query = query.filter(condicion_especialidad)

    if estado:
        query = query.filter(
            Cita.estado == estado
        )

    if profesional_id:
        query = query.filter(
            Cita.profesional_id == profesional_id
        )

    condicion_carrera = filtro_texto([Usuario.carrera], carrera)
    if condicion_carrera is not None:
        query = query.filter(condicion_carrera)

    citas = (
        query
        .order_by(Cita.fecha.desc())
        .all()
    )

    result = []

    for c in citas:
        prof = (
            db.query(Profesional)
            .filter(
                Profesional.id == c.profesional_id
            )
            .first()
        )

        est = (
            db.query(Usuario)
            .filter(
                Usuario.id == c.estudiante_id
            )
            .first()
        )

        result.append({
            "id": c.id,
            "estudiante": (
                est.nombre
                if est
                else "?"
            ),
            "rut": (
                est.rut
                if est
                else "?"
            ),
            "carrera": (
                est.carrera
                if est
                else "?"
            ),
            "especialidad": (
                prof.especialidad
                if prof
                else "?"
            ),
            "profesional": (
                prof.nombre
                if prof
                else "?"
            ),
            "iniciales": (
                prof.iniciales
                if prof
                else "??"
            ),
            "fecha": c.fecha,
            "hora": c.hora,
            "estado": c.estado,
            "urgente": c.urgente or False,
            "tiene_pdf": c.estado == "completada",
        })

    return result


# ══════════════════════════════════════
# NOTIFICACIONES DEL ADMIN
# ══════════════════════════════════════

@router.get("/notificaciones")
def get_notificaciones_admin(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Devuelve ?nicamente las notificaciones de la cuenta
    autenticada que est? usando el dashboard administrativo.

    Es una operaci?n self-service: no requiere permisos para
    consultar o gestionar cuentas de terceros y no depende del
    alcance administrativo por especialidad.
    """
    usuario_id = current_user["id"]

    notifs = (
        db.query(Notificacion)
        .filter(
            Notificacion.usuario_id == usuario_id
        )
        .order_by(
            Notificacion.fecha_creacion.desc()
        )
        .limit(100)
        .all()
    )

    return [
        {
            "id": n.id,
            "mensaje": n.mensaje,
            "tipo": n.tipo,
            "leida": n.leida,
            "fecha_creacion": (
                n.fecha_creacion.isoformat()
                if n.fecha_creacion
                else None
            ),
        }
        for n in notifs
    ]


# ══════════════════════════════════════
# EXPORTACIÓN CGR
# ══════════════════════════════════════
# Solo se incluyen atenciones "completada" — un reporte de este tipo
# debe reflejar atenciones que realmente ocurrieron, no citas agendadas
# (pendiente) que todavía no se realizan.

# ── Exportaciones CGR ────────────────────────────────────────────────
# Las REGLAS (qué filas entran, exclusiones, orden y valores vacíos) viven
# en _filas_cgr_atenciones / _filas_cgr_alumnos y las consumen TANTO el
# texto tabulado histórico (/exportar/cgr, /exportar/alumnos) COMO los
# endpoints JSON (/exportar/cgr/datos, /exportar/alumnos/datos) con los que
# el frontend arma el .xlsx. Así ambos formatos entregan exactamente las
# mismas filas y ninguna regla se duplica en Angular.

COLUMNAS_CGR_ATENCIONES = [
    "Nombre Completo", "RUT", "Tipo de Atención", "Fecha", "Hora",
    "Medicamento Suministrado", "Profesional que Atendió",
]
COLUMNAS_CGR_ALUMNOS = ["Nombre Completo", "RUT", "Carrera", "Correo"]

SIN_DATO = "—"                 # valor realmente ausente
NO_APLICA = "No aplica"        # medicamento no suministrado


def _o_guion(valor):
    """Un valor ausente (None o vacío) se muestra como "—"; el resto, tal cual."""
    return SIN_DATO if valor is None or valor == "" else valor


def _celda_tsv(valor) -> str:
    """
    Valor de UNA celda de una exportación tabulada. Un campo nunca puede
    partir la fila ni desplazar columnas: solo se reemplazan las tabulaciones
    y saltos de línea (separadores del formato) por un espacio. El resto del
    texto (tildes, ñ, mayúsculas, espacios) se conserva tal cual.
    """
    if valor is None:
        return ""
    return str(valor).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def _filas_cgr_atenciones(db: Session, anio: int, fecha_fin: str = None) -> list:
    """
    Atenciones CGR: solo citas completadas del año (prefijo de fecha),
    `fecha_fin` inclusiva, sin los RUT excluidos, ordenadas de forma
    ascendente por fecha y hora. Una fila (lista de 7 valores, en el orden de
    COLUMNAS_CGR_ATENCIONES) por atención. Una sola consulta con JOIN.
    """
    query = (
        db.query(Cita, Usuario, Profesional)
        .join(Profesional, Cita.profesional_id == Profesional.id)
        .join(Usuario, Cita.estudiante_id == Usuario.id)
        .filter(Cita.fecha.like(f"{anio}%"), Cita.estado == "completada")
    )
    if fecha_fin:
        query = query.filter(Cita.fecha <= fecha_fin)

    filas = []
    for cita, est, prof in query.order_by(Cita.fecha, Cita.hora, Cita.id).all():
        if est.rut in RUTS_EXCLUIDOS_CGR:
            continue
        filas.append([
            _o_guion(est.nombre),
            _o_guion(est.rut),
            _o_guion(prof.especialidad),
            _o_guion(cita.fecha),
            _o_guion(cita.hora),
            cita.medicamento or NO_APLICA,
            _o_guion(prof.nombre),
        ])
    return filas


def _filas_cgr_alumnos(db: Session) -> list:
    """Listado de alumnos ordenado por nombre, sin los RUT excluidos."""
    estudiantes = (
        db.query(Usuario)
        .filter(Usuario.rol == "estudiante")
        .order_by(Usuario.nombre, Usuario.id)
        .all()
    )
    return [
        [_o_guion(e.nombre), _o_guion(e.rut), _o_guion(e.carrera), _o_guion(e.correo)]
        for e in estudiantes
        if e.rut not in RUTS_EXCLUIDOS_CGR
    ]


def _respuesta_tsv(columnas: list, filas: list, nombre_archivo: str) -> StreamingResponse:
    lineas = ["\t".join(columnas)] + ["\t".join(_celda_tsv(v) for v in fila) for fila in filas]
    return StreamingResponse(
        io.BytesIO("\n".join(lineas).encode("utf-8-sig")),
        media_type="text/tab-separated-values",
        headers={"Content-Disposition": f"attachment; filename={nombre_archivo}"},
    )


@router.get("/exportar/cgr")
def exportar_cgr(anio: int, fecha_fin: str = None, db: Session = Depends(get_db), current_user: dict = Depends(require_permission(Permission.REPORTES_CGR_EXPORTAR))):
    nombre_archivo = f"cgr_atenciones_{anio}" + (f"_hasta_{fecha_fin}" if fecha_fin else "") + ".xls"
    return _respuesta_tsv(COLUMNAS_CGR_ATENCIONES, _filas_cgr_atenciones(db, anio, fecha_fin), nombre_archivo)


@router.get("/exportar/alumnos")
def exportar_listado_alumnos(db: Session = Depends(get_db), current_user: dict = Depends(require_permission(Permission.REPORTES_CGR_EXPORTAR))):
    return _respuesta_tsv(COLUMNAS_CGR_ALUMNOS, _filas_cgr_alumnos(db), "listado_alumnos.xls")


# Datos JSON de las mismas exportaciones: el frontend arma el .xlsx a partir
# de ellos (decisión B2: el backend no genera .xlsx ni agrega dependencias).
# Mismo permiso que el texto tabulado; los valores viajan SIN normalizar ni
# sanear (tildes, ñ y mayúsculas originales); la fecha y la hora van tal como
# están guardadas (AAAA-MM-DD y HH:MM) en columnas separadas.
@router.get("/exportar/cgr/datos")
def exportar_cgr_datos(anio: int, fecha_fin: str = None, db: Session = Depends(get_db), current_user: dict = Depends(require_permission(Permission.REPORTES_CGR_EXPORTAR))):
    filas = _filas_cgr_atenciones(db, anio, fecha_fin)
    return {"columnas": list(COLUMNAS_CGR_ATENCIONES), "filas": filas, "total": len(filas)}


@router.get("/exportar/alumnos/datos")
def exportar_listado_alumnos_datos(db: Session = Depends(get_db), current_user: dict = Depends(require_permission(Permission.REPORTES_CGR_EXPORTAR))):
    filas = _filas_cgr_alumnos(db)
    return {"columnas": list(COLUMNAS_CGR_ALUMNOS), "filas": filas, "total": len(filas)}


# ══════════════════════════════════════
# AUDITORÍA — con fix de filtro por fecha
# ══════════════════════════════════════

LIMITE_MAXIMO_AUDITORIA = 200


@router.get("/auditoria")
def get_auditoria(
    fecha_inicio: str = None,
    fecha_fin: str = None,
    entidad: str = None,
    entidad_id: int = None,
    limit: int = LIMITE_MAXIMO_AUDITORIA,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission(Permission.AUDITORIA_VER)),
):
    # Inicio SUPERADMIN: `limit` opcional (default y tope = 200, el valor
    # histórico) y `actor_nombre` aditivo, resuelto con un único LEFT JOIN
    # (sin consultar Usuario fila por fila). Los campos previos no cambian.
    #
    # Filtros `entidad`/`entidad_id` (ADITIVOS): permiten reconstruir el
    # historial completo de un registro concreto. Para la agenda médica,
    # `?entidad=cita&entidad_id=<id>` devuelve todas las acciones sobre
    # esa cita (creación, cambios de prioridad/estado y anulación) con
    # el actor y el timestamp exacto de cada una.
    limite = max(1, min(int(limit), LIMITE_MAXIMO_AUDITORIA))
    query = (
        db.query(Auditoria, Usuario.nombre)
        .outerjoin(Usuario, Usuario.id == Auditoria.usuario_id)
        .order_by(Auditoria.fecha.desc(), Auditoria.id.desc())
    )
    if fecha_inicio:
        query = query.filter(Auditoria.fecha >= datetime.strptime(fecha_inicio, "%Y-%m-%d"))
    if fecha_fin:
        query = query.filter(Auditoria.fecha <= datetime.strptime(fecha_fin, "%Y-%m-%d").replace(hour=23, minute=59, second=59))
    if entidad:
        query = query.filter(Auditoria.entidad == entidad)
    if entidad_id is not None:
        query = query.filter(Auditoria.entidad_id == entidad_id)
    registros = query.limit(limite).all()
    return [
        {"id": r.id, "usuario_id": r.usuario_id, "actor_rol": r.actor_rol,
         "actor_nombre": actor_nombre,
         "accion": r.accion, "resultado": r.resultado, "detalle": r.detalle,
         "entidad": r.entidad, "entidad_id": r.entidad_id,
         "fecha": r.fecha.isoformat() if r.fecha else None}
        for r, actor_nombre in registros
    ]


# SA-5: la auditoría es append-only a nivel de aplicación. No existen
# endpoints DELETE/PATCH/PUT para /admin/auditoria. Una eventual retención
# institucional futura deberá resolverse como proceso administrativo
# separado, fuera de esta API.


# ══════════════════════════════════════
# CONFIGURACIÓN
# ══════════════════════════════════════

@router.get("/configuracion", response_model=ConfiguracionOut)
def get_configuracion(db: Session = Depends(get_db), current_user: dict = Depends(require_permission(Permission.CONFIGURACION_GESTIONAR))):
    config = db.query(ConfiguracionSistema).first()
    if not config:
        # La tabla nunca se siembra en init_db.py — se crea con los
        # valores por defecto del modelo la primera vez que se consulta,
        # en vez de forzar al admin a chocar con un 404 en su primera visita.
        config = ConfiguracionSistema()
        db.add(config); db.commit(); db.refresh(config)
    return config


@router.patch("/configuracion", response_model=ConfiguracionOut)
def actualizar_configuracion(datos: ConfiguracionUpdate, db: Session = Depends(get_db), current_user: dict = Depends(require_permission(Permission.CONFIGURACION_GESTIONAR))):
    config = db.query(ConfiguracionSistema).first()
    if not config:
        config = ConfiguracionSistema()
        db.add(config); db.commit(); db.refresh(config)
    if datos.duracion_turno_min         is not None: config.duracion_turno_min         = datos.duracion_turno_min
    if datos.agendamiento_por_pacientes is not None: config.agendamiento_por_pacientes = datos.agendamiento_por_pacientes
    if datos.cancelacion_instantanea    is not None: config.cancelacion_instantanea    = datos.cancelacion_instantanea
    if datos.sobreturnos_habilitados    is not None: config.sobreturnos_habilitados    = datos.sobreturnos_habilitados
    if datos.cupos_por_turno            is not None: config.cupos_por_turno            = datos.cupos_por_turno
    db.commit(); db.refresh(config)
    return config
