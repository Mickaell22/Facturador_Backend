"""pedidos: fecha_envio y fecha_llegada

Revision ID: 9a7c4e5f6b8d
Revises: 8f6b3d4e5a7c
Create Date: 2026-12-11 00:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = '9a7c4e5f6b8d'
down_revision: Union[str, None] = '8f6b3d4e5a7c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('pedidos', sa.Column('fecha_envio', sa.Date(), nullable=True))
    op.add_column('pedidos', sa.Column('fecha_llegada', sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column('pedidos', 'fecha_llegada')
    op.drop_column('pedidos', 'fecha_envio')
