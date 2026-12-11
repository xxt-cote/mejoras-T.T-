"""Retira la firma manuscrita digitalizada del profesional.

Ningún documento la dibuja (el criterio es el de las recetas: documento electrónico verificable con folio, QR y
huella), así que la tabla y la función se eliminan. Las instantáneas ya emitidas no cambian: si alguna trae un
bloque `firma` dentro de su contenido, se conserva tal cual porque forma parte de su huella.

Revision ID: f8a0b2c3d567
Revises: e7f9a1b2c456
"""
from alembic import op
import sqlalchemy as sa

revision = "f8a0b2c3d567"
down_revision = "e7f9a1b2c456"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_index(op.f("ix_firma_profesional_profesional_id"), table_name="firma_profesional")
    op.drop_index(op.f("ix_firma_profesional_id"), table_name="firma_profesional")
    op.drop_table("firma_profesional")


def downgrade():
    op.create_table(
        "firma_profesional",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("profesional_id", sa.Integer(), nullable=False),
        sa.Column("imagen", sa.Text(), nullable=False),
        sa.Column("metodo", sa.String(), nullable=False),
        sa.Column("actualizada_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.ForeignKeyConstraint(["profesional_id"], ["profesional.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_firma_profesional_id"), "firma_profesional", ["id"], unique=False)
    op.create_index(op.f("ix_firma_profesional_profesional_id"), "firma_profesional", ["profesional_id"], unique=True)
