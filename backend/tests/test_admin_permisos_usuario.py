# -*- coding: utf-8 -*-
"""GET /admin/usuarios/{id}/permisos: qué puede hacer cada cuenta, visto por el superadmin."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models.init  # noqa: F401
from app.database import Base, get_db
from app.models.acceso_administrativo import AccesoAdministrativo, AccesoAdminEspecialidad, AccesoAdminPermiso
from app.models.especialidad_capability import EspecialidadCapability
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.rbac.admin_access import normalizar_especialidad
from app.rbac.etiquetas_permisos import ETIQUETAS_PERMISOS
from app.rbac.permissions import Permission
from app.routers import admin_permisos_usuario
from app.security import create_access_token


def _usuario(db, correo, rol, activo=True):
    u = Usuario(correo=correo, nombre=correo.split("@")[0], password="hash", rol=rol, activo=activo)
    db.add(u)
    db.flush()
    return u


def _admin(db, correo, esp, permisos):
    u = _usuario(db, correo, "admin")
    a = AccesoAdministrativo(usuario_id=u.id, perfil="administrador_especialidad", tipo_alcance="especialidades")
    db.add(a)
    db.flush()
    db.add(AccesoAdminEspecialidad(acceso_admin_id=a.id, especialidad=esp,
                                   especialidad_normalizada=normalizar_especialidad(esp).normalizada))
    for p in permisos:
        db.add(AccesoAdminPermiso(acceso_admin_id=a.id, permiso=p))
    db.flush()
    return u


@pytest.fixture()
def ctx():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    ids = {
        "super": _usuario(db, "super@utem.cl", "superadmin").id,
        "admin": _admin(db, "admin@utem.cl", "Nutrición", ["agenda.ver", "ausencias.resolver"]).id,
        "gestor": _admin(db, "gestor@utem.cl", "Nutrición", ["usuarios.gestionar", "usuarios.ver"]).id,
        "sin_config": _usuario(db, "sin@utem.cl", "admin").id,
        "est": _usuario(db, "est@utem.cl", "estudiante").id,
    }
    pro = _usuario(db, "pro@utem.cl", "profesional")
    db.add(Profesional(nombre="Pro", especialidad="Medicina General", usuario_id=pro.id))
    ids["pro"] = pro.id
    db.commit()
    app = FastAPI()
    app.include_router(admin_permisos_usuario.router)
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as client:
        yield db, client, ids
    db.close()
    engine.dispose()


def _ver(client, ids, quien, objetivo):
    rol = {"super": "superadmin", "gestor": "admin"}[quien]
    h = {"Authorization": "Bearer " + create_access_token({"id": ids[quien], "rol": rol})}
    return client.get(f"/admin/usuarios/{ids[objetivo]}/permisos", headers=h)


def test_todo_permiso_del_catalogo_tiene_etiqueta_y_grupo():
    assert set(ETIQUETAS_PERMISOS) == set(Permission)


def test_el_superadmin_ve_los_permisos_de_un_administrador_delegados_y_su_alcance(ctx):
    _, client, ids = ctx
    r = _ver(client, ids, "super", "admin")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["rol"] == "admin" and d["activo"] is True
    assert {p["clave"] for p in d["permisos"]} == {"agenda.ver", "ausencias.resolver"}
    assert all(p["origen"] == "delegado" for p in d["permisos"])
    assert {p["etiqueta"] for p in d["permisos"]} == {"Ver agenda", "Resolver ausencias del personal"}
    a = d["acceso_administrativo"]
    assert a["configurado"] and a["perfil_etiqueta"] == "Administrador de especialidad"
    assert a["alcance"] == "especialidades" and a["especialidades"] == ["Nutrición"]


def test_un_administrador_sin_configurar_no_tiene_ningun_permiso(ctx):
    _, client, ids = ctx
    d = _ver(client, ids, "super", "sin_config").json()
    assert d["permisos"] == [] and d["acceso_administrativo"] == {"configurado": False}


def test_el_superadmin_ve_los_suyos_como_propios_del_rol(ctx):
    _, client, ids = ctx
    d = _ver(client, ids, "super", "super").json()
    assert {p["clave"] for p in d["permisos"]} >= {"roles.gestionar", "configuracion.gestionar", "ausencias.resolver"}
    assert all(p["origen"] == "rol" for p in d["permisos"])
    assert d["acceso_administrativo"]["alcance"] == "institucional"


def test_un_estudiante_muestra_sus_tres_permisos_de_autoservicio(ctx):
    _, client, ids = ctx
    d = _ver(client, ids, "super", "est").json()
    assert {p["clave"] for p in d["permisos"]} == {"citas.gestionar_propias", "perfil.ver_propio", "documentos.ver_propios"}
    assert d["acceso_administrativo"] is None and d["capacidades_clinicas"] is None


def test_un_profesional_muestra_permisos_del_rol_y_capacidades_de_su_especialidad(ctx):
    _, client, ids = ctx
    d = _ver(client, ids, "super", "pro").json()
    assert {p["grupo"] for p in d["permisos"]} == {"Atención clínica"}
    cap = d["capacidades_clinicas"]
    assert cap["especialidad"] == "Medicina General"
    assert {c["valor"] for c in cap["capacidades"]} == {
        "emitir_receta", "anular_receta", "reemitir_receta", "emitir_justificativo", "anular_justificativo",
        "reemitir_justificativo", "registrar_medicamento_suministrado"}


def test_las_capacidades_reflejan_lo_que_el_superadmin_retiro(ctx):
    db, client, ids = ctx
    db.add(EspecialidadCapability(especialidad_normalizada="medicina general", capability="emitir_receta", activo=False))
    db.commit()
    d = _ver(client, ids, "super", "pro").json()
    assert "emitir_receta" not in {c["valor"] for c in d["capacidades_clinicas"]["capacidades"]}


def test_los_permisos_salen_ordenados_por_grupo_y_nombre(ctx):
    _, client, ids = ctx
    d = _ver(client, ids, "super", "super").json()
    claves = [(p["grupo"], p["etiqueta"]) for p in d["permisos"]]
    assert claves == sorted(claves)


def test_un_administrador_aunque_gestione_usuarios_no_puede_ver_permisos_ajenos(ctx):
    _, client, ids = ctx
    assert _ver(client, ids, "gestor", "pro").status_code == 403


def test_usuario_inexistente_da_404_y_sin_sesion_da_401(ctx):
    _, client, ids = ctx
    h = {"Authorization": "Bearer " + create_access_token({"id": ids["super"], "rol": "superadmin"})}
    assert client.get("/admin/usuarios/99999/permisos", headers=h).status_code == 404
    assert client.get(f"/admin/usuarios/{ids['pro']}/permisos").status_code in (401, 403)


def test_una_cuenta_con_rol_desconocido_no_muestra_permisos(ctx):
    db, client, ids = ctx
    db.get(Usuario, ids["est"]).rol = "inventado"
    db.commit()
    d = _ver(client, ids, "super", "est").json()
    assert d["rol"] is None and d["permisos"] == []
