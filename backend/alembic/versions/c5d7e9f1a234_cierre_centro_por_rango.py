"""Cierre del centro por rango de fechas.

Revision ID: c5d7e9f1a234
Revises: b4c6d8e0f123
"""
from alembic import op
import sqlalchemy as sa

revision = "c5d7e9f1a234"
down_revision = "b4c6d8e0f123"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "cierre_centro",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("desde", sa.Date(), nullable=False),
        sa.Column("hasta", sa.Date(), nullable=False),
        sa.Column("tipo", sa.String(16), nullable=False),
        sa.Column("motivo_publico", sa.String(200), nullable=False),
        sa.Column("motivo_interno", sa.Text(), nullable=True),
        sa.Column("estado", sa.String(12), nullable=False),
        sa.Column("creado_por_id", sa.Integer(), sa.ForeignKey("usuario.id"), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("reabierto_por_id", sa.Integer(), sa.ForeignKey("usuario.id"), nullable=True),
        sa.Column("reabierto_en", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("tipo IN ('feriado', 'receso', 'mantencion')", name="ck_cierre_centro_tipo"),
        sa.CheckConstraint("estado IN ('vigente', 'reabierto')", name="ck_cierre_centro_estado"),
        sa.CheckConstraint("hasta >= desde", name="ck_cierre_centro_fechas"),
    )
    op.create_index("ix_cierre_centro_id", "cierre_centro", ["id"])
    with op.batch_alter_table("dia_cerrado") as lote:
        lote.add_column(sa.Column("cierre_id", sa.Integer(), nullable=True))
        lote.create_foreign_key("fk_dia_cerrado_cierre_id", "cierre_centro", ["cierre_id"], ["id"])
        lote.create_index("ix_dia_cerrado_cierre_id", ["cierre_id"])


def downgrade():
    with op.batch_alter_table("dia_cerrado") as lote:
        lote.drop_index("ix_dia_cerrado_cierre_id")
        lote.drop_constraint("fk_dia_cerrado_cierre_id", type_="foreignkey")
        lote.drop_column("cierre_id")
    op.drop_index("ix_cierre_centro_id", table_name="cierre_centro")
    op.drop_table("cierre_centro")
