# Self-check de carga en lote y renumeracion. Corre con: python -m tests.test_items_lote
# Usa SQLite en memoria y salta la auth; no toca la base real.
import os
for k in ("DATABASE_URL", "CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET",
          "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI", "JWT_SECRET",
          "ALLOWED_EMAIL", "FRONTEND_URL"):
    # URL falsa: el engine real nunca se conecta, get_db se reemplaza abajo
    os.environ.setdefault(k, "postgresql://x@localhost/x" if k == "DATABASE_URL" else "x")

from datetime import date
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from database import Base, get_db
from models import Cliente, Pedido, PedidoCliente
from routers.auth import get_current_user

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine, autoflush=False)
main.app.dependency_overrides[get_db] = lambda: (yield Session())
main.app.dependency_overrides[get_current_user] = lambda: "test"
c = TestClient(main.app)

db = Session()
pc = PedidoCliente(pedido=Pedido(fecha=date.today()), cliente=Cliente(nombre="Ana"))
otro = PedidoCliente(pedido=pc.pedido, cliente=Cliente(nombre="Beto"))
db.add_all([pc, otro]); db.commit()

def numeros(pc_id):
    return [i["numero"] for i in c.get(f"/pedido-clientes/{pc_id}/items").json()]

r = c.post(f"/pedido-clientes/{pc.id}/items/lote", json={"items": [
    {"articulo": "a", "precio": 1}, {"articulo": "b", "precio": 2, "numero": 99},
    {"articulo": "c", "precio": 3}, {"articulo": "d", "precio": 4}]})
assert r.status_code == 201, r.text
ids = [i["id"] for i in r.json()]
assert numeros(pc.id) == [1, 2, 3, 4]
assert c.post(f"/pedido-clientes/{pc.id}/items/lote", json={"items": []}).status_code == 422

assert c.delete(f"/pedido-clientes/{pc.id}/items/{ids[1]}").status_code == 204
assert numeros(pc.id) == [1, 2, 3]
assert c.post(f"/pedido-clientes/{pc.id}/items/mover",
              json={"item_ids": [ids[0]], "destino_pc_id": otro.id}).status_code == 200
assert numeros(pc.id) == [1, 2] and numeros(otro.id) == [1]

# La relacion pc.items (factura, Excel, detalle) sale ordenada por numero
from models import Item
s = Session()
for n in (3, 1, 2):
    s.add(Item(pedido_cliente_id=otro.id, numero=n + 10, precio=1))
s.commit()
s.expire_all()
assert [i.numero for i in s.get(PedidoCliente, otro.id).items] == [1, 11, 12, 13]
print("ok")
