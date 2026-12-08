"""N° de registro profesional (Superintendencia de Salud) para la receta.

Revision ID: d6e8f0a1b345
Revises: c5d7e9f1a234
"""
from alembic import op
import sqlalchemy as sa

revision = "d6e8f0a1b345"
down_revision = "c5d7e9f1a234"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("profesional") as lote:
        lote.add_column(sa.Column("registro_profesional", sa.String(10), nullable=True))


def downgrade():
    with op.batch_alter_table("profesional") as lote:
        lote.drop_column("registro_profesional")
