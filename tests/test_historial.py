# Self-check del historial de cambios. Corre con: python -m tests.test_historial
# Reusa la app de test_items_lote (SQLite en memoria, sin auth, sin BD real).
from tests.test_items_lote import c


def ultimos(n, **params):
    return [h["descripcion"] for h in c.get("/historial", params=params).json()[:n]]


ped = c.post("/pedidos", json={"numero": 39, "fecha": "2026-12-11"}).json()["id"]
ped2 = c.post("/pedidos", json={"numero": 40, "fecha": "2026-12-11"}).json()["id"]
nicol = c.post("/clientes", json={"nombre": "Nicol", "comision_por_item": 2}).json()["id"]
pc = c.post(f"/pedidos/{ped}/clientes/{nicol}").json()["id"]
assert ultimos(2, pedido_id=ped) == ["Agregó a Nicol al pedido #039", "Creó el pedido #039"]

base = f"/pedido-clientes/{pc}"
item = c.post(f"{base}/items", json={"numero": 1, "articulo": "Falda", "precio": 13.67}).json()["id"]
assert ultimos(1) == ["Agregó «Falda» ($13.67) a Nicol"]
c.post(f"{base}/items/lote", json={"items": [{"articulo": n, "precio": 1} for n in "abcd"]})
assert ultimos(1) == ["Cargó 4 artículos: «a», «b», «c» y 1 más a Nicol"]

c.put(f"{base}/items/{item}", json={"precio": 10, "articulo": "Falda"})
assert ultimos(1) == ["Editó «Falda» de Nicol (precio: $13.67 → $10.00)"]
c.put(f"{base}/items/{item}", json={"activo": False})
assert ultimos(1) == ["Desactivó «Falda» de Nicol"]

# Guardar sin cambiar nada, o fallar, no deja rastro
antes = len(c.get("/historial").json())
c.put(f"{base}/items/{item}", json={"precio": 10, "activo": False})
c.put(f"/clientes/{nicol}", json={"nombre": "Nicol", "comision_por_item": 2})
assert c.post(f"/pedidos/{ped}/clientes/{nicol}").status_code == 400
assert c.put(f"/clientes/{nicol}", json={"nombre": "Ana"}).status_code == 400  # ocupado
assert len(c.get("/historial").json()) == antes

pago = c.post(f"{base}/pagos", json={"monto": 5}).json()["id"]
assert ultimos(1) == ["Registró un pago de $5.00 (transferencia) de Nicol"]
c.delete(f"{base}/pagos/{pago}")
assert ultimos(1) == ["Eliminó un pago de $5.00 (transferencia) de Nicol"]
c.put(f"/pedidos/{ped}", json={"notas": "urgente"})
assert ultimos(1) == ["Editó el pedido #039 (notas: vacío → urgente)"]

# Mover queda en el historial de los dos pedidos
assert c.post(f"/pedidos/{ped}/clientes/{nicol}/mover", json={"destino_pedido_id": ped2}).status_code == 200
assert ultimos(1, pedido_id=ped) == ["Movió a Nicol al pedido #040"]
assert ultimos(1, pedido_id=ped2) == ["Recibió a Nicol desde el pedido #039"]

# El historial sobrevive al pedido eliminado; y pagina sin repetir
c.delete(f"/pedidos/{ped}")
assert ultimos(1, pedido_id=ped) == ["Eliminó el pedido #039"]
p1 = c.get("/historial", params={"limite": 3}).json()
p2 = c.get("/historial", params={"limite": 3, "antes_de": p1[-1]["id"]}).json()
assert len(p2) == 3 and p2[0]["id"] < p1[-1]["id"]
assert p1[0]["usuario"] == "test"
print("ok historial")
