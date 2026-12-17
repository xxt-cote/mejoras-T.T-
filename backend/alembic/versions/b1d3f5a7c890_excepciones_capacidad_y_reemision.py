"""Excepciones de capacidad clínica por persona y reemisión de documentos.

- profesional_capability: diferencias de una persona respecto de su especialidad (solo superadmin).
- documento_clinico.reemplaza_folio: folio del documento anulado al que reemplaza una reemisión.

Revision ID: b1d3f5a7c890
Revises: a9c1d3e5f678
"""
from alembic import op
import sqlalchemy as sa

revision = "b1d3f5a7c890"
down_revision = "a9c1d3e5f678"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "profesional_capability",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("profesional_id", sa.Integer(), nullable=False),
        sa.Column("capability", sa.String(), nullable=False),
        sa.Column("permitido", sa.Boolean(), nullable=False),
        sa.Column("vence_en", sa.Date(), nullable=True),
        sa.Column("motivo", sa.String(length=200), nullable=True),
        sa.Column("creado_por_id", sa.Integer(), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["profesional_id"], ["profesional.id"]),
        sa.ForeignKeyConstraint(["creado_por_id"], ["usuario.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("profesional_id", "capability", name="uq_profesional_capability"),
    )
    op.create_index("ix_profesional_capability_id", "profesional_capability", ["id"])
    op.create_index("ix_profesional_capability_profesional_id", "profesional_capability", ["profesional_id"])
    op.add_column("documento_clinico", sa.Column("reemplaza_folio", sa.String(), nullable=True))


def downgrade():
    op.drop_column("documento_clinico", "reemplaza_folio")
    op.drop_index("ix_profesional_capability_profesional_id", table_name="profesional_capability")
    op.drop_index("ix_profesional_capability_id", table_name="profesional_capability")
    op.drop_table("profesional_capability")
