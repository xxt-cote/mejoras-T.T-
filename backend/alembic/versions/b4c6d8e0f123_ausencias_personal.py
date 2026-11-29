"""Ausencias del personal: ficha laboral, feriados, solicitudes y permiso ausencias.resolver.

Revision ID: b4c6d8e0f123
Revises: 8d2e4f6a901b
"""
from alembic import op
import sqlalchemy as sa

revision = "b4c6d8e0f123"
down_revision = "8d2e4f6a901b"
branch_labels = None
depends_on = None

_PERMISOS_ANTES = (
    "'usuarios.ver', 'usuarios.gestionar', 'profesionales.ver', 'profesionales.gestionar', "
    "'agenda.ver', 'agenda.gestionar', 'agenda.sobrecupo', 'reportes.ver'"
)
_PERMISOS_AHORA = _PERMISOS_ANTES + ", 'ausencias.resolver'"


def _cambiar_constraint_permiso(lista: str) -> None:
    with op.batch_alter_table("acceso_admin_permiso") as lote:
        lote.drop_constraint("ck_acceso_admin_permiso_valido", type_="check")
        lote.create_check_constraint("ck_acceso_admin_permiso_valido", f"permiso IN ({lista})")


def upgrade():
    _cambiar_constraint_permiso(_PERMISOS_AHORA)

    op.create_table(
        "ficha_laboral",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("usuario_id", sa.Integer(), sa.ForeignKey("usuario.id"), nullable=False),
        sa.Column("regimen", sa.String(32), nullable=True),
        sa.Column("fecha_ingreso", sa.Date(), nullable=True),
        sa.Column("anios_previos", sa.Integer(), nullable=False),
        sa.Column("jornada_con_sabado", sa.Boolean(), nullable=False),
        sa.Column("actualizada_por_id", sa.Integer(), sa.ForeignKey("usuario.id"), nullable=True),
        sa.Column("actualizada_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.CheckConstraint(
            "regimen IS NULL OR regimen IN ('codigo_trabajo', 'estatuto_administrativo', 'honorarios')",
            name="ck_ficha_laboral_regimen",
        ),
    )
    op.create_index("ix_ficha_laboral_id", "ficha_laboral", ["id"])
    op.create_index("ix_ficha_laboral_usuario_id", "ficha_laboral", ["usuario_id"], unique=True)

    op.create_table(
        "feriado_nacional",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("fecha", sa.Date(), nullable=False),
        sa.Column("nombre", sa.String(120), nullable=False),
    )
    op.create_index("ix_feriado_nacional_id", "feriado_nacional", ["id"])
    op.create_index("ix_feriado_nacional_fecha", "feriado_nacional", ["fecha"], unique=True)

    op.create_table(
        "solicitud_ausencia",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("usuario_id", sa.Integer(), sa.ForeignKey("usuario.id"), nullable=False),
        sa.Column("tipo", sa.String(48), nullable=False),
        sa.Column("desde", sa.Date(), nullable=False),
        sa.Column("hasta", sa.Date(), nullable=False),
        sa.Column("dias", sa.Float(), nullable=False),
        sa.Column("medio_dia", sa.Boolean(), nullable=False),
        sa.Column("fecha_del_hecho", sa.Date(), nullable=True),
        sa.Column("folio_licencia", sa.String(40), nullable=True),
        sa.Column("motivo", sa.Text(), nullable=True),
        sa.Column("estado", sa.String(16), nullable=False),
        sa.Column("regimen_aplicado", sa.String(32), nullable=True),
        sa.Column("advertencias", sa.JSON(), nullable=False),
        sa.Column("creado_por_id", sa.Integer(), sa.ForeignKey("usuario.id"), nullable=False),
        sa.Column("fecha_solicitud", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("resuelto_por_id", sa.Integer(), sa.ForeignKey("usuario.id"), nullable=True),
        sa.Column("fecha_resolucion", sa.DateTime(timezone=True), nullable=True),
        sa.Column("motivo_resolucion", sa.Text(), nullable=True),
        sa.Column("confirmada_por_id", sa.Integer(), sa.ForeignKey("usuario.id"), nullable=True),
        sa.Column("confirmada_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("anulado_por_id", sa.Integer(), sa.ForeignKey("usuario.id"), nullable=True),
        sa.Column("anulado_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("motivo_anulacion", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "estado IN ('pendiente', 'aprobada', 'rechazada', 'retirada', 'anulada')",
            name="ck_solicitud_ausencia_estado",
        ),
        sa.CheckConstraint("hasta >= desde", name="ck_solicitud_ausencia_fechas"),
    )
    op.create_index("ix_solicitud_ausencia_id", "solicitud_ausencia", ["id"])
    op.create_index("ix_solicitud_ausencia_usuario_id", "solicitud_ausencia", ["usuario_id"])
    op.create_index("ix_solicitud_ausencia_estado", "solicitud_ausencia", ["estado"])


def downgrade():
    op.drop_index("ix_solicitud_ausencia_estado", table_name="solicitud_ausencia")
    op.drop_index("ix_solicitud_ausencia_usuario_id", table_name="solicitud_ausencia")
    op.drop_index("ix_solicitud_ausencia_id", table_name="solicitud_ausencia")
    op.drop_table("solicitud_ausencia")
    op.drop_index("ix_feriado_nacional_fecha", table_name="feriado_nacional")
    op.drop_index("ix_feriado_nacional_id", table_name="feriado_nacional")
    op.drop_table("feriado_nacional")
    op.drop_index("ix_ficha_laboral_usuario_id", table_name="ficha_laboral")
    op.drop_index("ix_ficha_laboral_id", table_name="ficha_laboral")
    op.drop_table("ficha_laboral")
    # Una cuenta con el permiso nuevo violaría el constraint anterior: se retira antes.
    op.execute("DELETE FROM acceso_admin_permiso WHERE permiso = 'ausencias.resolver'")
    _cambiar_constraint_permiso(_PERMISOS_ANTES)
