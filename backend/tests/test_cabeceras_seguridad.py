"""Las cabeceras de seguridad de nginx (docker) deben cubrir las mismas que vercel.json (producción)."""
import json
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
NGINX = RAIZ / "frontend" / "nginx.conf"
VERCEL = RAIZ / "vercel.json"

pytestmark = pytest.mark.skipif(not (NGINX.exists() and VERCEL.exists()), reason="se ejecuta desde el repositorio completo")


def _de_nginx() -> dict[str, str]:
    texto = NGINX.read_text(encoding="utf-8")
    return {
        m.group(1).lower(): m.group(2).strip('"')
        for m in re.finditer(r"^\s*add_header\s+(\S+)\s+(.*?)\s+always;\s*$", texto, re.MULTILINE)
    }


def _de_vercel() -> dict[str, str]:
    cabeceras = json.loads(VERCEL.read_text(encoding="utf-8"))["headers"][0]["headers"]
    return {h["key"].lower(): h["value"] for h in cabeceras}


def test_nginx_declara_todas_las_cabeceras_de_vercel_salvo_las_obsoletas():
    faltan = set(_de_vercel()) - set(_de_nginx()) - {"x-xss-protection"}   # obsoleta: los navegadores ya la ignoran
    assert not faltan, f"nginx no declara: {sorted(faltan)}"


def test_ningun_location_pisa_las_cabeceras_heredadas():
    texto = NGINX.read_text(encoding="utf-8")
    for bloque in re.findall(r"location[^{]*\{([^}]*)\}", texto):
        assert "add_header" not in bloque


def test_la_politica_de_contenido_bloquea_scripts_externos_y_framing():
    csp = _de_nginx()["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "default-src 'self'" in csp
    assert "unsafe-eval" not in csp and "script-src 'self' 'unsafe-inline'" not in csp


def test_x_frame_options_y_permisos_restrictivos():
    h = _de_nginx()
    assert h["x-frame-options"].strip() == "DENY"
    assert "camera=()" in h["permissions-policy"] and "microphone=()" in h["permissions-policy"]
    assert "max-age=" in h["strict-transport-security"]
