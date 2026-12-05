"""
Completar una atención: integridad de la ficha clínica y límites.

Antes: no se revisaba el estado de la cita (se podía «completar» otra vez una cita completada, cancelada o con
inasistencia, sobrescribiendo medicamento y observaciones ya registrados), no se revisaba el estado del
profesional (en licencia seguía registrando atenciones) y el texto no tenía tope de tamaño.
"""
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models.init  # noqa: F401
from app.database import Base, get_db
from app.models.auditoria import Auditoria
from app.models.cita import Cita
from app.models.documento_clinico import DocumentoClinico
from app.models.profesional import Profesional
from app.models.usuario import Usuario
from app.routers import profesionales
from app.security import create_access_token

AYER = (date.today() - timedelta(days=1)).isoformat()
MANANA = (date.today() + timedelta(days=1)).isoformat()
RECETA = {"valida_hasta": "2099-12-31", "medicamentos": [{"medicamento": "Amoxicilina 500 mg cápsula", "dosis": "1 cápsula", "frecuencia": "Cada 8 horas", "periodo": "7 días", "indicacion": "Tomar con alimentos"}]}


def _usuario(db, correo, rol):
    u = Usuario(correo=correo, nombre=correo.split("@")[0], password="hash", rol=rol, activo=True)
    db.add(u)
    db.flush()
    return u


@pytest.fixture()
def ctx():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    pu = _usuario(db, "pro@utem.cl", "profesional")
    otro_u = _usuario(db, "otro@utem.cl", "profesional")
    est = _usuario(db, "est@utem.cl", "estudiante")
    est.rut, est.carrera = "19.876.543-2", "Ingeniería Civil"
    pro = Profesional(nombre="Pro", especialidad="Medicina General", iniciales="PR", estado="activo", usuario_id=pu.id, rut="12.345.678-5")
    otro = Profesional(nombre="Otro", especialidad="Medicina General", iniciales="OT", estado="activo", usuario_id=otro_u.id)
    db.add_all([pro, otro])
    db.commit()
    app = FastAPI()
    app.include_router(profesionales.router)
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as client:
        yield db, client, {"pu": pu.id, "ou": otro_u.id, "est": est.id, "pro": pro.id, "otro": otro.id}
    db.close()
    engine.dispose()


def _cita(db, ids, estado="pendiente", fecha=AYER, prof="pro", **extra):
    c = Cita(estudiante_id=ids["est"], profesional_id=ids[prof], fecha=fecha, hora="10:00", estado=estado, **extra)
    db.add(c)
    db.commit()
    return c


def completar(client, ids, cita, quien="pu", prof="pro", **cuerpo):
    h = {"Authorization": "Bearer " + create_access_token({"id": ids[quien], "rol": "profesional"})}
    return client.patch(f"/profesional/{ids[prof]}/citas/{cita.id}/completar", headers=h, json=cuerpo)


def test_el_camino_normal_completa_la_cita(ctx):
    db, client, ids = ctx
    c = _cita(db, ids)
    r = completar(client, ids, c, observaciones_atencion="Control sin novedades")
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Cita, c.id).estado == "completada"


@pytest.mark.parametrize("estado", ["cancelada", "inasistencia", "inventado", ""])
def test_una_cita_cancelada_o_en_otro_estado_nunca_se_completa_ni_emite(ctx, estado):
    db, client, ids = ctx
    c = _cita(db, ids, estado=estado, medicamento="Paracetamol 500 mg", observaciones_atencion="Original")
    for cuerpo in ({"medicamento": "OTRA COSA", "observaciones_atencion": "Sobrescrito"}, {"receta": RECETA}):
        assert completar(client, ids, c, **cuerpo).status_code == 409
    db.expire_all()
    c = db.get(Cita, c.id)
    assert (c.estado, c.medicamento, c.observaciones_atencion) == (estado, "Paracetamol 500 mg", "Original")
    assert db.query(Auditoria).count() == 0 and db.query(DocumentoClinico).count() == 0


def _completada(db, ids):
    c = _cita(db, ids, estado="completada", medicamento="Paracetamol 500 mg", observaciones_atencion="Original")
    return c


def test_una_cita_completada_no_se_vuelve_a_completar_ni_se_sobrescribe(ctx):
    db, client, ids = ctx
    c = _completada(db, ids)
    for cuerpo in ({"medicamento": "OTRA COSA"}, {"observaciones_atencion": "Sobrescrito"}, {}, {"medicamento": "Paracetamol 500 mg"}):
        assert completar(client, ids, c, **cuerpo).status_code == 409, cuerpo
    db.expire_all()
    c = db.get(Cita, c.id)
    assert (c.medicamento, c.observaciones_atencion) == ("Paracetamol 500 mg", "Original")


def test_reemitir_un_documento_en_una_cita_completada_conserva_el_registro_original(ctx):
    """Flujo previsto tras anular un documento: se envía solo la receta nueva. Antes borraba medicamento y observaciones."""
    db, client, ids = ctx
    c = _completada(db, ids)
    r = completar(client, ids, c, receta=RECETA)
    assert r.status_code == 200, r.text
    db.expire_all()
    c = db.get(Cita, c.id)
    assert (c.estado, c.medicamento, c.observaciones_atencion) == ("completada", "Paracetamol 500 mg", "Original")
    assert db.query(DocumentoClinico).filter_by(estado="vigente").count() == 1
    assert db.query(Auditoria).filter(Auditoria.accion == "Profesional completó cita").count() == 0


def test_reemitir_repitiendo_exactamente_lo_guardado_es_aceptado_pero_con_otro_valor_no(ctx):
    db, client, ids = ctx
    c = _completada(db, ids)
    assert completar(client, ids, c, receta=RECETA, medicamento="OTRA COSA").status_code == 409
    assert completar(client, ids, c, receta=RECETA, medicamento="Paracetamol 500 mg", observaciones_atencion="Original").status_code == 200


def test_no_se_emite_dos_veces_un_documento_vigente(ctx):
    db, client, ids = ctx
    c = _completada(db, ids)
    assert completar(client, ids, c, receta=RECETA).status_code == 200
    assert completar(client, ids, c, receta=RECETA).status_code in (400, 409)
    assert db.query(DocumentoClinico).filter_by(estado="vigente").count() == 1


def test_un_profesional_no_activo_tampoco_reemite_documentos(ctx):
    db, client, ids = ctx
    c = _completada(db, ids)
    db.get(Profesional, ids["pro"]).estado = "licencia"
    db.commit()
    assert completar(client, ids, c, receta=RECETA).status_code == 403


@pytest.mark.parametrize("estado", ["licencia", "inasistencia", "inactivo", "suspendido"])
def test_un_profesional_que_no_esta_activo_no_registra_atenciones(ctx, estado):
    db, client, ids = ctx
    db.get(Profesional, ids["pro"]).estado = estado
    c = _cita(db, ids)
    db.commit()
    r = completar(client, ids, c, observaciones_atencion="x")
    assert r.status_code == 403, r.text
    db.expire_all()
    assert db.get(Cita, c.id).estado == "pendiente"


@pytest.mark.parametrize("estado", ["activo", None])
def test_activo_o_sin_estado_historico_si_puede(ctx, estado):
    db, client, ids = ctx
    db.get(Profesional, ids["pro"]).estado = estado   # filas antiguas pueden no tener estado: se tratan como activas
    c = _cita(db, ids)
    db.commit()
    assert completar(client, ids, c, observaciones_atencion="x").status_code == 200


def test_no_se_completa_la_cita_de_otro_profesional_ni_una_futura(ctx):
    db, client, ids = ctx
    ajena = _cita(db, ids, prof="otro")
    assert completar(client, ids, ajena).status_code == 404
    futura = _cita(db, ids, fecha=MANANA)
    assert completar(client, ids, futura).status_code == 400
    assert completar(client, ids, _cita(db, ids), quien="ou").status_code == 403  # ownership: otro usuario con mi id de profesional


@pytest.mark.parametrize("campo,largo,esperado", [
    ("observaciones_atencion", 5000, 200), ("observaciones_atencion", 5001, 422), ("observaciones_atencion", 2_000_000, 422),
    ("medicamento", 500, 200), ("medicamento", 501, 422), ("medicamento", 100_000, 422),
])
def test_los_textos_tienen_un_tope_de_tamano(ctx, campo, largo, esperado):
    db, client, ids = ctx
    c = _cita(db, ids)
    r = completar(client, ids, c, **{campo: "a" * largo})
    assert r.status_code == esperado, (campo, largo, r.status_code)
    db.expire_all()
    if esperado == 422:
        assert db.get(Cita, c.id).estado == "pendiente"


@pytest.mark.parametrize("cuerpo", [{"medicamento": 5}, {"observaciones_atencion": ["x"]}, {"medicamento": {"a": 1}}, {"receta": "texto"}])
def test_tipos_equivocados_responden_422_no_500(ctx, cuerpo):
    db, client, ids = ctx
    assert completar(client, ids, _cita(db, ids), **cuerpo).status_code == 422


# ── El formulario del frontend respeta los mismos topes que el esquema ────

def test_el_formulario_de_completar_atencion_limita_igual_que_el_backend():
    """Sin maxlength, pegar un texto largo solo daba un 422 genérico al enviar."""
    import re
    from pathlib import Path

    from app.schemas import CompletarCitaBody

    html = Path(__file__).resolve().parents[2] / "frontend/src/app/dashboard-profesional/completar-atencion/completar-atencion.html"
    if not html.exists():
        pytest.skip("El repositorio no incluye el frontend.")
    fuente = html.read_text(encoding="utf-8")

    def tope_backend(campo):
        meta = CompletarCitaBody.model_fields[campo].metadata
        return next(m.max_length for m in meta if hasattr(m, "max_length"))

    for id_html, campo in (("ca-med-sum", "medicamento"), ("ca-obs", "observaciones_atencion")):
        etiqueta = re.search(rf'<(?:input|textarea)[^>]*id="{id_html}"[^>]*>', fuente)
        assert etiqueta, f"No se encontró #{id_html} en el formulario"
        maxlength = re.search(r'\bmaxlength="(\d+)"', etiqueta.group(0))
        assert maxlength, f"#{id_html} no limita su largo (el backend acepta hasta {tope_backend(campo)})"
        assert int(maxlength.group(1)) <= tope_backend(campo), f"#{id_html} deja escribir más de lo que acepta el backend"
