"""tabla cambios (historial de quien hizo que)

Revision ID: 8f6b3d4e5a7c
Revises: 7e5a2c3d4f6b
Create Date: 2026-12-11 00:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = '8f6b3d4e5a7c'
down_revision: Union[str, None] = '7e5a2c3d4f6b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'cambios',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('fecha', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('usuario', sa.String(255), nullable=False),
        sa.Column('descripcion', sa.Text(), nullable=False),
        sa.Column('pedido_id', sa.Integer(), sa.ForeignKey('pedidos.id', ondelete='SET NULL'), nullable=True),
        sa.Column('cliente_id', sa.Integer(), sa.ForeignKey('clientes.id', ondelete='SET NULL'), nullable=True),
    )
    op.create_index('ix_cambios_pedido_id', 'cambios', ['pedido_id'])


def downgrade() -> None:
    op.drop_index('ix_cambios_pedido_id', table_name='cambios')
    op.drop_table('cambios')
