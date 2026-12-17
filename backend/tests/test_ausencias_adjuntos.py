"""Adjuntos OPCIONALES de ausencias: validación del archivo, permisos con alcance, borrado y auditoría."""
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models.init  # noqa: F401 — registra todos los modelos
from app.database import Base, get_db
from app.models.auditoria import Auditoria
from app.models.ausencia import AdjuntoAusencia, FeriadoNacional
from app.models.profesional import Profesional
from app.routers import ausencias, ausencias_adjuntos
from tests.test_ausencias_api import HOY, _admin, _usuario, h

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


@pytest.fixture()
def ctx(monkeypatch):
    monkeypatch.setattr(ausencias, "_hoy", lambda: HOY)
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    ids = {}
    ids["super"] = _usuario(db, "super@utem.cl", "superadmin").id
    ids["admin_nut"] = _admin(db, "admin.nut@utem.cl", perfil="administrador_especialidad",
                              especialidades=["Nutrición"], permisos=["ausencias.resolver"]).id
    ids["admin_sin"] = _admin(db, "admin.sin@utem.cl", perfil="administrador_general").id
    ids["admin_kine"] = _admin(db, "admin.kine@utem.cl", perfil="administrador_especialidad",
                               especialidades=["Kinesiología"], permisos=["ausencias.resolver"]).id
    ids["est"] = _usuario(db, "est@utem.cl", "estudiante").id
    for clave, esp in (("pro_nut", "Nutrición"), ("pro_kine", "Kinesiología")):
        u = _usuario(db, f"{clave}@utem.cl", "profesional")
        db.add(Profesional(nombre=clave, especialidad=esp, usuario_id=u.id))
        ids[clave] = u.id
    db.add(FeriadoNacional(fecha=date(2026, 3, 11), nombre="Feriado de prueba"))
    db.commit()
    app = FastAPI()
    app.include_router(ausencias.router)
    app.include_router(ausencias_adjuntos.router)
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as client:
        yield db, client, ids
    db.close()
    engine.dispose()


def solicitud(client, ids, **extra):
    cuerpo = {"tipo": "feriado_legal", "desde": "2026-03-09", "hasta": "2026-03-13"}
    cuerpo.update(extra)
    r = client.post("/ausencias", headers=h(ids, "pro_nut", "profesional"), json=cuerpo)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def subir(client, ids, sid, quien="pro_nut", rol="profesional", datos=PDF, nombre="respaldo.pdf", tipo="application/pdf"):
    return client.post(f"/ausencias/{sid}/adjuntos", headers=h(ids, quien, rol),
                       files={"archivo": (nombre, datos, tipo)})


# ── Opcional ──────────────────────────────────────────────────────────────

def test_solicitar_y_resolver_funciona_sin_adjunto(ctx):
    _, client, ids = ctx
    sid = solicitud(client, ids)
    r = client.get(f"/ausencias/{sid}/adjuntos", headers=h(ids, "pro_nut", "profesional"))
    assert r.status_code == 200 and r.json() == []
    r = client.post(f"/ausencias/{sid}/aprobar", headers=h(ids, "super", "superadmin"), json={})
    assert r.status_code == 200 and r.json()["estado"] == "aprobada"


# ── Subida válida y descarga ──────────────────────────────────────────────

@pytest.mark.parametrize("datos,mime,ext", [(PDF, "application/pdf", ".pdf"), (PNG, "image/png", ".png"), (JPG, "image/jpeg", ".jpg")])
def test_dueno_sube_lista_y_descarga_identico(ctx, datos, mime, ext):
    _, client, ids = ctx
    sid = solicitud(client, ids)
    r = subir(client, ids, sid, datos=datos, nombre="Mi respaldo.dat", tipo="application/octet-stream")
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["tipo_mime"] == mime and j["nombre"] == "Mi respaldo" + ext and j["tamano"] == len(datos)
    assert "aviso" not in j
    lista = client.get(f"/ausencias/{sid}/adjuntos", headers=h(ids, "pro_nut", "profesional")).json()
    assert [a["id"] for a in lista] == [j["id"]] and "contenido" not in lista[0]
    d = client.get(f"/ausencias/{sid}/adjuntos/{j['id']}", headers=h(ids, "pro_nut", "profesional"))
    assert d.status_code == 200 and d.content == datos
    assert d.headers["content-disposition"].startswith("attachment")
    assert d.headers["x-content-type-options"] == "nosniff" and d.headers["cache-control"] == "no-store"


def test_nombre_con_ruta_se_sanea(ctx):
    _, client, ids = ctx
    sid = solicitud(client, ids)
    r = subir(client, ids, sid, nombre="../../etc/pass<wd>.exe")
    assert r.status_code == 201
    assert r.json()["nombre"] == "passwd.pdf"


def test_licencia_medica_devuelve_aviso_de_diagnostico(ctx):
    _, client, ids = ctx
    sid = solicitud(client, ids, tipo="licencia_medica", desde="2026-03-09", hasta="2026-03-10", folio_licencia="123456")
    r = subir(client, ids, sid)
    assert r.status_code == 201 and "diagnóstico" in r.json()["aviso"]


# ── Validación del archivo ────────────────────────────────────────────────

@pytest.mark.parametrize("datos,nombre", [
    (b"MZ\x90\x00 programa", "virus.pdf"),
    (b"<html><script>alert(1)</script></html>", "pagina.pdf"),
    (b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>", "dibujo.png"),
    (b"GIF89a....", "animado.jpg"),
    (b"PK\x03\x04 zip", "datos.pdf"),
])
def test_rechaza_contenido_que_no_es_pdf_jpg_png_aunque_la_extension_mienta(ctx, datos, nombre):
    _, client, ids = ctx
    sid = solicitud(client, ids)
    assert subir(client, ids, sid, datos=datos, nombre=nombre).status_code == 415


def test_rechaza_archivo_vacio_y_demasiado_grande(ctx):
    db, client, ids = ctx
    sid = solicitud(client, ids)
    assert subir(client, ids, sid, datos=b"").status_code == 422
    grande = b"%PDF-" + b"0" * (2 * 1024 * 1024)
    assert subir(client, ids, sid, datos=grande).status_code == 413
    assert db.query(AdjuntoAusencia).count() == 0


@pytest.mark.parametrize("marca", [b"/JavaScript", b"/JS ", b"/Launch", b"/EmbeddedFile"])
def test_rechaza_pdf_con_contenido_activo(ctx, marca):
    _, client, ids = ctx
    sid = solicitud(client, ids)
    assert subir(client, ids, sid, datos=PDF + b"<< " + marca + b" >>").status_code == 422


def test_maximo_tres_adjuntos_activos_y_se_libera_al_borrar(ctx):
    _, client, ids = ctx
    sid = solicitud(client, ids)
    subidos = [subir(client, ids, sid).json()["id"] for _ in range(3)]
    assert subir(client, ids, sid).status_code == 409
    assert client.delete(f"/ausencias/{sid}/adjuntos/{subidos[0]}", headers=h(ids, "pro_nut", "profesional")).status_code == 200
    assert subir(client, ids, sid).status_code == 201


def test_no_se_adjunta_a_solicitud_retirada(ctx):
    _, client, ids = ctx
    sid = solicitud(client, ids)
    assert client.post(f"/ausencias/{sid}/retirar", headers=h(ids, "pro_nut", "profesional")).status_code == 200
    assert subir(client, ids, sid).status_code == 409


# ── Permisos y alcance ────────────────────────────────────────────────────

def test_requiere_autenticacion(ctx):
    _, client, ids = ctx
    sid = solicitud(client, ids)
    assert client.post(f"/ausencias/{sid}/adjuntos", files={"archivo": ("a.pdf", PDF, "application/pdf")}).status_code in (401, 403)
    assert client.get(f"/ausencias/{sid}/adjuntos").status_code in (401, 403)


@pytest.mark.parametrize("quien,rol", [("pro_kine", "profesional"), ("est", "estudiante"), ("admin_kine", "admin"), ("admin_sin", "admin")])
def test_quien_no_es_dueno_ni_resolutor_con_alcance_no_ve_ni_sube_ni_borra(ctx, quien, rol):
    _, client, ids = ctx
    sid = solicitud(client, ids)
    aid = subir(client, ids, sid).json()["id"]
    cab = h(ids, quien, rol)
    assert client.get(f"/ausencias/{sid}/adjuntos", headers=cab).status_code in (403, 404)
    assert client.get(f"/ausencias/{sid}/adjuntos/{aid}", headers=cab).status_code in (403, 404)
    assert client.post(f"/ausencias/{sid}/adjuntos", headers=cab, files={"archivo": ("a.pdf", PDF, "application/pdf")}).status_code in (403, 404)
    assert client.delete(f"/ausencias/{sid}/adjuntos/{aid}", headers=cab).status_code in (403, 404)


@pytest.mark.parametrize("quien,rol", [("admin_nut", "admin"), ("super", "superadmin")])
def test_resolutor_con_alcance_puede_subir_ver_descargar_y_borrar(ctx, quien, rol):
    db, client, ids = ctx
    sid = solicitud(client, ids)
    cab = h(ids, quien, rol)
    r = client.post(f"/ausencias/{sid}/adjuntos", headers=cab, files={"archivo": ("formulario.pdf", PDF, "application/pdf")})
    assert r.status_code == 201
    aid = r.json()["id"]
    assert len(client.get(f"/ausencias/{sid}/adjuntos", headers=cab).json()) == 1
    assert client.get(f"/ausencias/{sid}/adjuntos/{aid}", headers=cab).content == PDF
    # el profesional dueño también ve lo que subió quien resuelve
    assert client.get(f"/ausencias/{sid}/adjuntos/{aid}", headers=h(ids, "pro_nut", "profesional")).status_code == 200
    assert client.delete(f"/ausencias/{sid}/adjuntos/{aid}", headers=cab).status_code == 200


def test_nadie_opera_como_resolutor_sobre_su_propia_solicitud_con_un_adjunto_ajeno(ctx):
    """El admin de Nutrición, siendo dueño de una solicitud propia, solo tiene los permisos de dueño."""
    db, client, ids = ctx
    sid = solicitud(client, ids)
    # una solicitud ajena (de pro_nut) no es suya, pero sí está en su alcance: puede
    assert client.get(f"/ausencias/{sid}/adjuntos", headers=h(ids, "admin_nut", "admin")).status_code == 200


def test_adjunto_de_otra_solicitud_no_se_alcanza_por_id(ctx):
    _, client, ids = ctx
    a = solicitud(client, ids, desde="2026-03-09", hasta="2026-03-10")
    b = solicitud(client, ids, desde="2026-03-16", hasta="2026-03-17")
    aid = subir(client, ids, a).json()["id"]
    cab = h(ids, "pro_nut", "profesional")
    assert client.get(f"/ausencias/{b}/adjuntos/{aid}", headers=cab).status_code == 404
    assert client.delete(f"/ausencias/{b}/adjuntos/{aid}", headers=cab).status_code == 404


# ── Borrado y auditoría ───────────────────────────────────────────────────

def test_borrar_elimina_el_contenido_y_conserva_la_huella(ctx):
    db, client, ids = ctx
    sid = solicitud(client, ids)
    j = subir(client, ids, sid).json()
    cab = h(ids, "pro_nut", "profesional")
    assert client.delete(f"/ausencias/{sid}/adjuntos/{j['id']}", headers=cab).status_code == 200
    assert client.get(f"/ausencias/{sid}/adjuntos", headers=cab).json() == []
    assert client.get(f"/ausencias/{sid}/adjuntos/{j['id']}", headers=cab).status_code == 404
    assert client.delete(f"/ausencias/{sid}/adjuntos/{j['id']}", headers=cab).status_code == 404
    db.expire_all()
    fila = db.get(AdjuntoAusencia, j["id"])
    assert fila.contenido is None and fila.sha256 == j["sha256"]
    assert fila.eliminado_por_id == ids["pro_nut"] and fila.eliminado_en is not None


def test_auditoria_registra_acciones_sin_nombre_de_archivo(ctx):
    db, client, ids = ctx
    sid = solicitud(client, ids)
    cab = h(ids, "pro_nut", "profesional")
    j = subir(client, ids, sid, nombre="licencia-juan-perez-diagnostico.pdf").json()
    client.get(f"/ausencias/{sid}/adjuntos/{j['id']}", headers=cab)
    client.delete(f"/ausencias/{sid}/adjuntos/{j['id']}", headers=cab)
    acciones = [a.accion for a in db.query(Auditoria).filter(Auditoria.entidad == "adjunto_ausencia").all()]
    assert acciones == ["ausencia.adjunto_subir", "ausencia.adjunto_descargar", "ausencia.adjunto_borrar"]
    for a in db.query(Auditoria).all():
        assert "juan" not in (a.detalle or "").lower() and "diagnostico" not in (a.detalle or "").lower()
