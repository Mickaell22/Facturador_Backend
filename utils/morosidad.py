"""Cobros y riesgo de morosidad.

Regla del negocio: 50% antes de mandar el pedido y 100% cuando llega (se paga
completo antes de entregar). El atraso cuenta desde el dia siguiente a la
llegada. Sin fecha de llegada no hay atraso: los pedidos viejos sin marcar no
cuentan ni a favor ni en contra.

ponytail: reglas y no un modelo entrenado, porque hay pocos pedidos por cliente.
Si algun dia hay cientos de pedidos con llegada, aqui se cambia calcular_riesgo.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from models import PedidoCliente
from routers.pedidos import calcular_totales

ANTICIPO = Decimal("0.5")
MIN_PEDIDOS = 3          # con menos, no se opina
ULTIMOS = 10             # solo cuenta el comportamiento reciente
RIESGO_ALTO = 0.5        # fraccion de pedidos pagados tarde
RIESGO_MEDIO = 0.2

# Ecuador continental: UTC-5 fijo, sin horario de verano
ECUADOR = timezone(timedelta(hours=-5))


def hoy_local() -> date:
    return datetime.now(ECUADOR).date()


def _dia(fecha: datetime) -> date:
    return (fecha if fecha.tzinfo else fecha.replace(tzinfo=timezone.utc)).astimezone(ECUADOR).date()


def _dia_liquidado(pc: PedidoCliente, total: Decimal) -> date | None:
    """Dia en que los pagos acumulados cubrieron el total (None si aun debe)."""
    acumulado = Decimal("0")
    for p in sorted((p for p in pc.pagos if p.deleted_at is None), key=lambda p: (p.fecha, p.id)):
        acumulado += p.monto
        if acumulado >= total:
            return _dia(p.fecha)
    return None


def cobro_pendiente(pc: PedidoCliente, hoy: date) -> dict | None:
    """Lo que este cliente ya deberia haber pagado de este pedido, o None."""
    t = calcular_totales(pc)
    ped = pc.pedido
    if t.saldo <= 0:
        return None
    if ped.fecha_llegada and ped.fecha_llegada <= hoy:
        dias = (hoy - ped.fecha_llegada).days
        return {"tipo": "atrasado" if dias else "llego_hoy", "dias": dias, "monto": t.saldo}
    if ped.fecha_envio and ped.fecha_envio <= hoy:
        falta = (t.total * ANTICIPO).quantize(Decimal("0.01"), ROUND_HALF_UP) - t.total_pagado
        if falta > 0:
            return {"tipo": "anticipo", "dias": 0, "monto": falta}
    return None


def calcular_riesgo(pcs: list[PedidoCliente], hoy: date) -> dict:
    """Riesgo de un cliente segun sus ultimos pedidos que ya llegaron."""
    llegados = sorted(
        (pc for pc in pcs if pc.pedido.fecha_llegada and pc.pedido.fecha_llegada < hoy),
        key=lambda pc: pc.pedido.fecha_llegada, reverse=True,
    )
    atrasos = []  # dias tarde por pedido (0 = a tiempo)
    for pc in llegados:
        total = calcular_totales(pc).total
        if total > 0:
            fin = _dia_liquidado(pc, total) or hoy
            atrasos.append(max(0, (fin - pc.pedido.fecha_llegada).days))
    atrasos = atrasos[:ULTIMOS]
    n, tarde = len(atrasos), [d for d in atrasos if d > 0]

    if n < MIN_PEDIDOS:
        return {"nivel": "sin_historial", "motivo": f"Solo {n} pedido(s) con fecha de llegada; hacen falta {MIN_PEDIDOS}"}
    if not tarde:
        return {"nivel": "bajo", "motivo": f"Pagó a tiempo sus últimos {n} pedidos"}
    fraccion = len(tarde) / n
    nivel = "alto" if fraccion >= RIESGO_ALTO else "medio" if fraccion >= RIESGO_MEDIO else "bajo"
    promedio = round(sum(tarde) / len(tarde))
    return {"nivel": nivel, "motivo": f"Tarde en {len(tarde)} de sus últimos {n} pedidos, {promedio} día(s) en promedio"}
