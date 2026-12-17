"""Adjuntos opcionales de solicitudes de ausencia.

Un respaldo (PDF, JPG o PNG) que el profesional o quien resuelve puede subir, sin que sea
requisito. El contenido queda en la base; al borrarlo se elimina y se conservan los metadatos.

Revision ID: a9c1d3e5f678
Revises: f8a0b2c3d567
"""
from alembic import op
import sqlalchemy as sa

revision = "a9c1d3e5f678"
down_revision = "f8a0b2c3d567"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "adjunto_ausencia",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("solicitud_id", sa.Integer(), nullable=False),
        sa.Column("nombre", sa.String(length=120), nullable=False),
        sa.Column("tipo_mime", sa.String(length=40), nullable=False),
        sa.Column("tamano", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("contenido", sa.LargeBinary(), nullable=True),
        sa.Column("subido_por_id", sa.Integer(), nullable=False),
        sa.Column("subido_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("eliminado_por_id", sa.Integer(), nullable=True),
        sa.Column("eliminado_en", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("tamano > 0", name="ck_adjunto_ausencia_tamano"),
        sa.ForeignKeyConstraint(["solicitud_id"], ["solicitud_ausencia.id"]),
        sa.ForeignKeyConstraint(["subido_por_id"], ["usuario.id"]),
        sa.ForeignKeyConstraint(["eliminado_por_id"], ["usuario.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_adjunto_ausencia_id", "adjunto_ausencia", ["id"])
    op.create_index("ix_adjunto_ausencia_solicitud_id", "adjunto_ausencia", ["solicitud_id"])


def downgrade():
    op.drop_index("ix_adjunto_ausencia_solicitud_id", table_name="adjunto_ausencia")
    op.drop_index("ix_adjunto_ausencia_id", table_name="adjunto_ausencia")
    op.drop_table("adjunto_ausencia")
