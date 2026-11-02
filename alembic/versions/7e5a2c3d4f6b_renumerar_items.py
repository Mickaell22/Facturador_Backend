"""renumerar items sin huecos

Antes, borrar o mover un articulo dejaba huecos en Item.numero (#01, #03...).
Ahora la API renumera al borrar/mover; esta migracion corrige los datos viejos
dejando cada pedido-cliente con numeros seguidos 1..n (orden numero, id).

Revision ID: 7e5a2c3d4f6b
Revises: 6d4f1a2b8e9c
Create Date: 2026-11-01 00:00:00.000000

"""
from typing import Sequence, Union
from alembic import op


revision: str = '7e5a2c3d4f6b'
down_revision: Union[str, None] = '6d4f1a2b8e9c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        UPDATE items i SET numero = r.n
        FROM (
            SELECT id, ROW_NUMBER() OVER (
                PARTITION BY pedido_cliente_id ORDER BY numero NULLS LAST, id
            ) AS n
            FROM items WHERE deleted_at IS NULL
        ) r
        WHERE i.id = r.id
    """)


def downgrade() -> None:
    # Los numeros originales (con huecos) no se guardan: no hay vuelta atras.
    pass
