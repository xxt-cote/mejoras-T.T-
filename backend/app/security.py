import bcrypt
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
import jwt

_HASH_PREFIXES = ("$2a$", "$2b$", "$2y$")

PASSWORD_POLICY_MESSAGE = (
    "La nueva contraseña debe tener al menos 8 caracteres, "
    "una mayúscula, una minúscula, un número y un carácter especial, "
    "sin espacios."
)


def evaluar_politica_password(password) -> dict[str, bool]:
    """
    Evalúa la política única de contraseñas SESAES.

    Mantener esta función como fuente de verdad del backend. El frontend
    replica estas reglas únicamente para dar feedback inmediato; el backend
    siempre vuelve a validarlas antes de persistir un cambio.
    """
    value = password if isinstance(password, str) else ""
    checks = {
        "minimo8": len(value) >= 8,
        "mayuscula": any(c.isupper() for c in value),
        "minuscula": any(c.islower() for c in value),
        "numero": any(c.isdigit() for c in value),
        "especial": any((not c.isalnum()) and (not c.isspace()) for c in value),
        "sin_espacios": not any(c.isspace() for c in value),
    }
    return checks


def password_cumple_politica(password) -> bool:
    """True solo cuando la contraseña cumple todas las reglas SESAES."""
    return all(evaluar_politica_password(password).values())

# ══════════════════════════════════════════════════════════
# JWT
# ══════════════════════════════════════════════════════════
# La clave se lee desde la variable de entorno JWT_SECRET_KEY y es
# OBLIGATORIA: si falta, está vacía o es uno de los valores de ejemplo, el
# backend se niega a arrancar. Antes existía un valor por defecto público en
# el código: si se olvidaba la variable en producción, cualquiera podía
# fabricar un token válido (incluso de SUPERADMIN).
#
# Generar una clave:  python -c "import secrets; print(secrets.token_hex(32))"
_LARGO_MINIMO_CLAVE_JWT = 32
_CARACTERES_DISTINTOS_MINIMOS = 12

# Fragmentos típicos de claves de ejemplo o de relleno (se comparan en minúsculas). Los archivos
# .env.example traen textos como "REEMPLAZAR_..." y no deben poder usarse tal cual.
_FRAGMENTOS_DE_CLAVE_DE_EJEMPLO = (
    "reemplaz", "cambiar", "changeme", "change-me", "change_me", "password", "contrasena", "contraseña",
    "example", "ejemplo", "dev-only", "inseguro", "insecure", "default", "placeholder", "secretkey",
    "secret-key", "secret_key", "tu-clave", "your-key", "your_key", "your-secret", "yoursecret",
)


def _problema_de_clave_jwt(clave: str) -> str | None:
    """Devuelve por qué la clave no sirve para firmar sesiones, o None si es aceptable."""
    if not clave:
        return "está vacía"
    if len(clave) < _LARGO_MINIMO_CLAVE_JWT:
        return f"es demasiado corta (mínimo {_LARGO_MINIMO_CLAVE_JWT} caracteres)"
    minuscula = clave.lower()
    if any(f in minuscula for f in _FRAGMENTOS_DE_CLAVE_DE_EJEMPLO):
        return "parece un valor de ejemplo o de relleno"
    if len(set(clave)) < _CARACTERES_DISTINTOS_MINIMOS:
        return "es demasiado repetitiva (muy pocos caracteres distintos)"
    return None


def _leer_jwt_secret_key() -> str:
    clave = os.getenv("JWT_SECRET_KEY", "").strip()
    problema = _problema_de_clave_jwt(clave)
    if problema:
        raise RuntimeError(
            f"JWT_SECRET_KEY no es válida: {problema}. Defínela en backend/.env con una clave larga y aleatoria: "
            'python -c "import secrets; print(secrets.token_hex(32))"'
        )
    return clave


JWT_SECRET_KEY = _leer_jwt_secret_key()
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "720"))  # 12 horas


def create_access_token(data: dict) -> str:
    """
    Genera un JWT firmado con los datos mínimos necesarios para identificar
    al usuario en cada petición (id, rol, correo). No incluir datos sensibles
    acá: el payload de un JWT es legible por cualquiera (no está cifrado,
    solo firmado), solo garantiza que no fue alterado.
    """
    to_encode = data.copy()
    expira = datetime.now(timezone.utc) + timedelta(minutes=JWT_EXPIRE_MINUTES)
    to_encode.update({"exp": expira})
    return jwt.encode(to_encode, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def token_de_usuario(usuario) -> str:
    """Token de sesión de la cuenta, con el contador vigente (`tv`) para poder invalidarlo después."""
    return create_access_token({
        "id": usuario.id,
        "rol": usuario.rol,
        "correo": usuario.correo,
        "tv": int(usuario.token_version or 0),
    })


def invalidar_sesiones(usuario) -> None:
    """Deja sin efecto todos los tokens ya emitidos de la cuenta. Llamar al cambiar o restablecer la contraseña."""
    usuario.token_version = int(usuario.token_version or 0) + 1


def decode_access_token(token: str) -> dict:
    """
    Valida la firma y expiración del token y devuelve su payload.
    Lanza jwt.PyJWTError si el token es inválido, fue alterado, o expiró.
    """
    return jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])


def hash_password(password: str) -> str:
    """Genera el hash bcrypt de una contraseña en texto plano."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def is_legacy_plaintext(stored_password: str) -> bool:
    """
    True si la contraseña guardada todavía es texto plano (usuarios creados
    antes de esta migración a bcrypt), False si ya es un hash bcrypt.
    """
    return not (stored_password and stored_password.startswith(_HASH_PREFIXES))


# Hash bcrypt de una contraseña inventada, con el mismo costo que los reales. El login lo verifica cuando el
# correo no existe, para que responder "no existe" no sea más rápido que responder "clave incorrecta".
_HASH_DE_RELLENO = bcrypt.hashpw(secrets.token_bytes(16).hex().encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def gastar_tiempo_de_verificacion(plain_password: str) -> None:
    """Hace el mismo trabajo que verificar una contraseña real, sin ningún resultado útil."""
    try:
        bcrypt.checkpw((plain_password or "").encode("utf-8")[:72], _HASH_DE_RELLENO.encode("utf-8"))
    except ValueError:
        pass


def verify_password(plain_password: str, stored_password: str) -> bool:
    """
    Verifica una contraseña contra lo guardado en la base de datos.
    Soporta tanto hashes bcrypt (usuarios ya migrados) como texto plano
    (usuarios antiguos, hasta que inicien sesión y se migren automáticamente).
    """
    if not stored_password or not plain_password:
        return False
    if is_legacy_plaintext(stored_password):
        return hmac.compare_digest(stored_password.encode("utf-8"), plain_password.encode("utf-8"))
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), stored_password.encode("utf-8"))
    except ValueError:
        return False
