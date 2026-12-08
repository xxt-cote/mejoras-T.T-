# -*- coding: utf-8 -*-
"""Sesiones que se cierran al cambiar la contraseña, tiempo del login y validación de JWT_SECRET_KEY."""

from __future__ import annotations

import secrets

import pytest

from app import security
from app.models.usuario import Usuario
from app.security import create_access_token, hash_password
from tests.test_seguridad_cuenta import CLAVE, CLAVE_NUEVA, _login, _pedir_token, ctx  # noqa: F401


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _llamada_protegida(c, token: str) -> int:
    # Solo exige un usuario profesional autenticado (rol "profesional" de Ana).
    return c["client"].get("/profesional/capacidades-clinicas", headers=_auth(token)).status_code


# ═════════════════════ Sesiones tras cambiar o restablecer la contraseña ═════════════════════
def test_restablecer_la_clave_cierra_las_sesiones_abiertas(ctx):
    antes = _login(ctx).json()["access_token"]
    assert _llamada_protegida(ctx, antes) == 200
    token = _pedir_token(ctx)
    assert ctx["client"].post("/restablecer-password", json={"token": token, "nueva_password": CLAVE_NUEVA}).status_code == 200
    assert _llamada_protegida(ctx, antes) == 401
    despues = _login(ctx, password=CLAVE_NUEVA).json()["access_token"]
    assert _llamada_protegida(ctx, despues) == 200


def test_cambiar_la_clave_cierra_las_demas_sesiones_y_entrega_un_token_nuevo(ctx):
    ctx["db"].add(Usuario(id=4, correo="est@utem.cl", password=hash_password(CLAVE), rol="estudiante", nombre="Est", activo=True))
    ctx["db"].commit()
    celular = _login(ctx, "est@utem.cl").json()["access_token"]
    notebook = _login(ctx, "est@utem.cl").json()["access_token"]
    r = ctx["client"].patch("/estudiante/4/cambiar-password", headers=_auth(notebook),
                            json={"contrasena_actual": CLAVE, "contrasena_nueva": CLAVE_NUEVA})
    assert r.status_code == 200, r.text
    nuevo = r.json()["access_token"]
    cambio = {"contrasena_actual": CLAVE_NUEVA, "contrasena_nueva": "Otra#Clave3x"}
    assert ctx["client"].patch("/estudiante/4/cambiar-password", headers=_auth(celular), json=cambio).status_code == 401
    assert ctx["client"].patch("/estudiante/4/cambiar-password", headers=_auth(notebook), json=cambio).status_code == 401
    assert ctx["client"].patch("/estudiante/4/cambiar-password", headers=_auth(nuevo), json=cambio).status_code == 200


def test_un_token_anterior_al_control_sigue_valiendo_mientras_no_cambie_la_clave(ctx):
    sin_contador = create_access_token({"id": 1, "rol": "profesional", "correo": "ana@utem.cl"})
    assert _llamada_protegida(ctx, sin_contador) == 200


@pytest.mark.parametrize("tv", [5, -1, "x", None])
def test_un_contador_que_no_coincide_se_rechaza(ctx, tv):
    falso = create_access_token({"id": 1, "rol": "profesional", "correo": "ana@utem.cl", "tv": tv})
    assert _llamada_protegida(ctx, falso) == 401


# ═════════════════════ Tiempo del login ═════════════════════
def _contar_verificaciones_bcrypt(monkeypatch) -> list:
    llamadas: list = []
    original = security.bcrypt.checkpw
    monkeypatch.setattr(security.bcrypt, "checkpw", lambda a, b: (llamadas.append(1) or original(a, b)))
    return llamadas


def test_un_correo_inexistente_hace_el_mismo_trabajo_que_una_clave_incorrecta(ctx, monkeypatch):
    llamadas = _contar_verificaciones_bcrypt(monkeypatch)
    assert _login(ctx, "no-existe@utem.cl", "Cualquiera#1a").status_code == 401
    inexistente = len(llamadas)
    llamadas.clear()
    assert _login(ctx, "ana@utem.cl", "Incorrecta#1a").status_code == 401
    assert inexistente == len(llamadas) == 1


# ═════════════════════ JWT_SECRET_KEY ═════════════════════
@pytest.mark.parametrize("clave", [
    "",
    "corta-pero-aleatoria-9fK2",
    "REEMPLAZAR_POR_UN_SECRETO_ALEATORIO_LARGO",       # el texto de backend/.env.example
    "REEMPLAZAR_SECRETO_JWT" + "x" * 20,               # el de .env.docker.example, alargado
    "dev-only-inseguro-cambiar-en-produccion",
    "CAMBIAR_POR_UNA_CLAVE_LARGA_Y_ALEATORIA",
    "a" * 64,
    "ab" * 32,
    "12345678901234567890123456789012",
    "ChangeMe-" * 5,
    "mi-password-super-secreta-pero-larga-123",
])
def test_se_rechazan_claves_triviales_o_de_ejemplo(clave, monkeypatch):
    assert security._problema_de_clave_jwt(clave) is not None
    monkeypatch.setenv("JWT_SECRET_KEY", clave)
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY no es válida"):
        security._leer_jwt_secret_key()


def test_una_clave_aleatoria_se_acepta(monkeypatch):
    clave = secrets.token_hex(32)
    assert security._problema_de_clave_jwt(clave) is None
    monkeypatch.setenv("JWT_SECRET_KEY", clave)
    assert security._leer_jwt_secret_key() == clave


def test_el_mensaje_explica_el_motivo_y_como_generar_una(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "corta")
    with pytest.raises(RuntimeError) as e:
        security._leer_jwt_secret_key()
    assert "demasiado corta" in str(e.value) and "token_hex(32)" in str(e.value)
