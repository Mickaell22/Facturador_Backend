# Self-check de cobros y riesgo. Corre con: python -m tests.test_morosidad
from datetime import datetime, timedelta, timezone

from tests.test_items_lote import Session, c
from models import Pago
from utils.morosidad import hoy_local

hoy = hoy_local()
dia = lambda n: str(hoy + timedelta(days=n))
cli = c.post("/clientes", json={"nombre": "Nicol", "comision_por_item": 0}).json()["id"]


def pedido(envio=None, llegada=None, pagos=()):
    """Pedido de $100 para Nicol; pagos = [(monto, dia relativo a hoy)]"""
    ped = c.post("/pedidos", json={"fecha": dia(-60)}).json()["id"]
    pc = c.post(f"/pedidos/{ped}/clientes/{cli}").json()["id"]
    c.post(f"/pedido-clientes/{pc}/items", json={"numero": 1, "precio": 100})
    s = Session()
    for monto, n in pagos:
        # mediodia en Ecuador
        s.add(Pago(pedido_cliente_id=pc, monto=monto,
                   fecha=datetime(hoy.year, hoy.month, hoy.day, 17, tzinfo=timezone.utc) + timedelta(days=n)))
    s.commit()
    r = c.put(f"/pedidos/{ped}", json={"fecha_envio": envio, "fecha_llegada": llegada})
    assert r.status_code == 200, r.text
    return ped


def cobro(ped):
    x = [k for k in c.get("/stats/cobros").json() if k["pedido_id"] == ped]
    return (x[0]["tipo"], x[0]["dias"], x[0]["monto"]) if x else None


riesgo = lambda: c.get(f"/stats/clientes/{cli}").json()["riesgo"]["nivel"]

assert cobro(pedido()) is None                                        # sin marcar: no se cobra aun
assert cobro(pedido(envio=dia(-5))) == ("anticipo", 0, 50)
assert cobro(pedido(envio=dia(-5), pagos=[(20, -6)])) == ("anticipo", 0, 30)
assert cobro(pedido(envio=dia(-5), pagos=[(50, -6)])) is None         # anticipo justo
assert cobro(pedido(envio=dia(-5), llegada=dia(0), pagos=[(50, -6)])) == ("llego_hoy", 0, 50)
assert riesgo() == "sin_historial"

pedido(dia(-30), dia(-20), [(50, -31), (50, -20)])                    # pago el dia que llego: a tiempo
pedido(dia(-30), dia(-20), [(100, -31)])
pedido(dia(-30), dia(-20), [(50, -31), (50, -21)])
assert riesgo() == "bajo"
debe = pedido(dia(-30), dia(-7), [(50, -31)])                         # 1 de 4 tarde
assert cobro(debe) == ("atrasado", 7, 50)
assert c.get("/stats/cobros").json()[0]["pedido_id"] == debe          # el mas atrasado primero
assert riesgo() == "medio"
pedido(dia(-30), dia(-20), [(50, -31), (50, -10)])
pedido(dia(-30), dia(-20), [(50, -31), (50, -10)])                    # 3 de 6 tarde
assert riesgo() == "alto"
c.delete(f"/pedidos/{debe}")
assert cobro(debe) is None and riesgo() == "medio"                    # 2 de 5: los eliminados no cuentan

ped = pedido()
assert c.put(f"/pedidos/{ped}", json={"fecha_envio": dia(0), "fecha_llegada": dia(-1)}).status_code == 400
c.put(f"/pedidos/{ped}", json={"fecha_envio": dia(0)})
c.put(f"/pedidos/{ped}", json={"notas": "x"})                         # editar otra cosa no borra las marcas
assert c.get(f"/pedidos/{ped}").json()["fecha_envio"] == dia(0)
# Lo interno nunca sale en los enlaces publicos
tok = c.get(f"/stats/clientes/{cli}").json()["cliente"]["token_publico"]
assert "riesgo" not in c.get(f"/public/cliente/{tok}").text
print("ok morosidad")
