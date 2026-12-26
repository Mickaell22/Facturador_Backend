"""pagos: clave por intento, para no duplicar un pago al reintentar

Revision ID: af8b5d6c7e9d
Revises: 9a7c4e5f6b8d
Create Date: 2026-12-26 00:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = 'af8b5d6c7e9d'
down_revision: Union[str, None] = '9a7c4e5f6b8d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('pagos', sa.Column('clave', sa.String(36), nullable=True))
    op.create_unique_constraint('pagos_clave_key', 'pagos', ['clave'])


def downgrade() -> None:
    op.drop_constraint('pagos_clave_key', 'pagos', type_='unique')
    op.drop_column('pagos', 'clave')
