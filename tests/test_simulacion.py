# Self-check de los fallos que salieron en la simulacion de uso (dic-2026).
# Corre con: python -m tests.test_simulacion
from datetime import timedelta

from tests.test_items_lote import Session, c
from models import Pedido
from utils.morosidad import hoy_local

hoy = hoy_local()
F = {"fecha": str(hoy)}
num = lambda **d: c.post("/pedidos", json={**F, **d})
ok = lambda r: (r.status_code < 300 or print(r.text)) and r.json()

# Numero de pedido: en blanco sigue al mayor, no se repite y tiene limites
assert ok(num(numero=40))["numero"] == 40
p41 = ok(num())
assert p41["numero"] == 41
r = num(numero=40)
assert r.status_code == 400 and "#040" in r.text
assert c.put(f"/pedidos/{p41['id']}", json={"numero": 40}).status_code == 400
assert ok(c.put(f"/pedidos/{p41['id']}", json={"numero": 41, "notas": "x"}))["numero"] == 41   # el suyo
assert ok(c.put(f"/pedidos/{p41['id']}", json={"numero": None}))["numero"] == 41
for malo in (0, -5, 99999999999):
    assert num(numero=malo).status_code == 422
s = Session(); viejo = Pedido(numero=None, fecha=hoy); s.add(viejo); s.commit()
assert num(numero=viejo.id).status_code == 400            # sin numero se ve con su id
c.delete(f"/pedidos/{p41['id']}")
assert ok(num(numero=41))["numero"] == 41                 # el de uno eliminado queda libre

# Clientes: mayusculas y espacios no crean otro
nicol = ok(c.post("/clientes", json={"nombre": "Nicol Peña", "comision_por_item": 0}))
r = c.post("/clientes", json={"nombre": "nicol  PEÑA"})
assert r.status_code == 400 and "Nicol Peña" in r.text
assert c.put("/clientes/1", json={"nombre": "NICOL PEÑA"}).status_code == 400
assert ok(c.put(f"/clientes/{nicol['id']}", json={"nombre": "nicol Peña"}))["nombre"] == "nicol Peña"
c.delete(f"/clientes/{nicol['id']}")
nuevo = ok(c.post("/clientes", json={"nombre": "Nicol Peña", "comision_por_item": 0}))
assert nuevo["id"] == nicol["id"] and nuevo["nombre"] == "Nicol Peña"   # reactiva al eliminado

# Articulos: el servidor numera aunque el front mande un numero viejo
ped = ok(num())["id"]
pc = ok(c.post(f"/pedidos/{ped}/clientes/{nicol['id']}"))["id"]
base = f"/pedido-clientes/{pc}"
for _ in range(2):
    ok(c.post(f"{base}/items", json={"numero": 1, "precio": 10}))
assert [i["numero"] for i in ok(c.get(f"{base}/items"))] == [1, 2]

# Pagos: el reintento devuelve el mismo; con otro monto avisa
pago = lambda **d: c.post(f"{base}/pagos", json={"permitir_exceso": False, **d})
a = ok(pago(monto=20, clave="k1"))
assert ok(pago(monto=20, clave="k1"))["id"] == a["id"]     # y no lo toma por exceso
assert pago(monto=5, clave="k1").status_code == 400
assert len(ok(c.get(f"{base}/pagos"))) == 1
r = pago(monto=5, clave="k2")
assert r.status_code == 409 and "$5.00 a su favor" in r.text
ok(c.post(f"{base}/pagos", json={"monto": 5, "clave": "k2"}))                 # aceptado
assert ok(c.get(f"/pedidos/{ped}"))["clientes"][0]["saldo"] == "-5.00"

# Fecha real del pago: es la que usa la morosidad; futura no
ayer = str(hoy - timedelta(days=1))
assert ok(c.post(f"{base}/pagos", json={"monto": 1, "fecha": ayer}))["fecha"].startswith(f"{ayer}T12:00")
assert pago(monto=1, fecha=str(hoy + timedelta(days=1))).status_code == 400
assert f"pagado el {ayer}" in c.get("/historial").json()[0]["descripcion"]
print("ok simulacion")
