"""Contador de sesiones del usuario: cambiar la contraseña invalida los tokens anteriores.

Revision ID: e7f9a1b2c456
Revises: d6e8f0a1b345
"""
from alembic import op
import sqlalchemy as sa

revision = "e7f9a1b2c456"
down_revision = "d6e8f0a1b345"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("usuario") as lote:
        lote.add_column(sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    with op.batch_alter_table("usuario") as lote:
        lote.drop_column("token_version")
