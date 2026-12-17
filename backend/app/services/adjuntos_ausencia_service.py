# -*- coding: utf-8 -*-
"""Validación de los adjuntos opcionales de ausencias.

No es un antivirus: comprueba el contenido REAL (cabecera del archivo, no la extensión ni el
Content-Type que declara el cliente), el tamaño y un conjunto de marcas de contenido activo en PDF.
"""

from __future__ import annotations

import re
from typing import Optional

MAX_BYTES = 2 * 1024 * 1024
MAX_ACTIVOS_POR_SOLICITUD = 3

# tipo_mime -> (cabecera, extensión)
TIPOS = {
    "application/pdf": (b"%PDF-", ".pdf"),
    "image/png": (b"\x89PNG\r\n\x1a\n", ".png"),
    "image/jpeg": (b"\xff\xd8\xff", ".jpg"),
}

# Contenido activo habitual en PDF. Heurística: reduce el riesgo, no lo elimina.
_PDF_ACTIVO = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia)\b")

AVISO_LICENCIA = (
    "Una licencia médica puede contener el diagnóstico. Si puedes, sube solo el comprobante o "
    "volante de reposo sin diagnóstico: SESAES no necesita ese dato."
)


def detectar_tipo(contenido: bytes) -> Optional[str]:
    for mime, (cabecera, _) in TIPOS.items():
        if contenido.startswith(cabecera):
            return mime
    return None


def tiene_contenido_activo(mime: str, contenido: bytes) -> bool:
    return mime == "application/pdf" and bool(_PDF_ACTIVO.search(contenido))


def nombre_seguro(nombre: Optional[str], mime: str) -> str:
    """Solo el nombre base, sin rutas ni caracteres raros, con la extensión del tipo detectado."""
    base = (nombre or "").replace("\\", "/").split("/")[-1]
    base = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", base)
    base = re.sub(r"[^\w\- ]", "", base, flags=re.UNICODE).strip()
    base = re.sub(r"\s+", " ", base)[:90] or "documento"
    return base + TIPOS[mime][1]
