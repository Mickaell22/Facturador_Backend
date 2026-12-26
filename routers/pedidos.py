from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload
from typing import List
from decimal import Decimal

from database import get_db
from models import Pedido, PedidoCliente, Cliente
from schemas import PedidoCreate, PedidoUpdate, PedidoOut, PedidoListOut, PedidoClienteOut, PedidoClienteComisionUpdate, MoverClienteRequest
from utils.bitacora import bitacora, diferencias, dinero, num_pedido, texto
from utils.facturacion import items_a_facturar

router = APIRouter(prefix="/pedidos", tags=["pedidos"])


def calcular_totales(pc: PedidoCliente) -> PedidoClienteOut:
    comision_unit = Decimal(str(pc.comision_por_item if pc.comision_por_item is not None else pc.cliente.comision_por_item))
    items_activos = [i for i in pc.items if i.deleted_at is None]
    items_facturables = items_a_facturar(items_activos)
    pagos_activos = [p for p in pc.pagos if p.deleted_at is None]

    subtotal = sum(Decimal(str(i.precio or 0)) for i in items_facturables)
    comision = Decimal(len(items_facturables)) * comision_unit
    total = subtotal + comision
    total_pagado = sum(Decimal(str(p.monto)) for p in pagos_activos)
    saldo = total - total_pagado

    estado_pago = "PAGADO" if saldo <= 0 else "PENDIENTE"

    return PedidoClienteOut(
        id=pc.id,
        cliente_id=pc.cliente_id,
        cliente_nombre=pc.cliente.nombre,
        cliente_comision=comision_unit,
        estado_pago=estado_pago,
        token_publico=pc.token_publico,
        items=items_activos,
        pagos=pagos_activos,
        subtotal=subtotal,
        comision=comision,
        total=total,
        total_pagado=total_pagado,
        saldo=saldo,
    )


@router.get("", response_model=List[PedidoListOut])
def listar_pedidos(db: Session = Depends(get_db)):
    pedidos = (
        db.query(Pedido)
        .options(
            joinedload(Pedido.pedido_clientes).joinedload(PedidoCliente.cliente),
            joinedload(Pedido.pedido_clientes).joinedload(PedidoCliente.items),
            joinedload(Pedido.pedido_clientes).joinedload(PedidoCliente.pagos),
        )
        .filter(Pedido.deleted_at.is_(None))
        .order_by(Pedido.fecha.desc())
        .all()
    )
    result = []
    for p in pedidos:
        pcs_activos = [pc for pc in p.pedido_clientes if pc.deleted_at is None]
        total_clientes = len(pcs_activos)
        clientes_nombres = [pc.cliente.nombre for pc in pcs_activos if pc.cliente]

        total_pendientes = 0
        total_items = 0
        total_por_cobrar = Decimal("0")
        total_cobrado = Decimal("0")
        for pc in pcs_activos:
            total_items += len([i for i in pc.items if i.deleted_at is None])
            totales = calcular_totales(pc)
            if totales.saldo > 0:
                total_pendientes += 1
                total_por_cobrar += totales.saldo
            total_cobrado += totales.total_pagado

        result.append(PedidoListOut(
            id=p.id,
            numero=p.numero,
            fecha=p.fecha,
            notas=p.notas,
            total_clientes=total_clientes,
            total_pendientes=total_pendientes,
            total_items=total_items,
            clientes_nombres=clientes_nombres,
            total_por_cobrar=total_por_cobrar,
            total_cobrado=total_cobrado,
        ))
    return result


@router.get("/{pedido_id}", response_model=PedidoOut)
def obtener_pedido(pedido_id: int, db: Session = Depends(get_db)):
    pedido = (
        db.query(Pedido)
        .options(
            joinedload(Pedido.pedido_clientes).joinedload(PedidoCliente.cliente),
            joinedload(Pedido.pedido_clientes).joinedload(PedidoCliente.items),
            joinedload(Pedido.pedido_clientes).joinedload(PedidoCliente.pagos),
        )
        .filter(Pedido.id == pedido_id, Pedido.deleted_at.is_(None))
        .first()
    )
    if not pedido:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")

    pcs_activos = [pc for pc in pedido.pedido_clientes if pc.deleted_at is None]
    clientes_out = [calcular_totales(pc) for pc in pcs_activos]

    return PedidoOut(
        id=pedido.id,
        numero=pedido.numero,
        fecha=pedido.fecha,
        notas=pedido.notas,
        fecha_envio=pedido.fecha_envio,
        fecha_llegada=pedido.fecha_llegada,
        created_at=pedido.created_at,
        clientes=clientes_out,
    )


# El numero que se ve: los pedidos viejos sin numero muestran su id
_NUMERO_VISIBLE = func.coalesce(Pedido.numero, Pedido.id)


def _numero_libre(numero: int | None, db: Session, pedido_id: int | None = None) -> int:
    """El numero pedido, si nadie mas lo usa; en blanco, el que sigue al mayor.
    ponytail: sin indice unico en la BD, dos altas en el mismo instante podrian
    repetirlo; si algun dia hay varios usuarios, agregarlo."""
    otros = db.query(Pedido).filter(Pedido.deleted_at.is_(None), Pedido.id != (pedido_id or 0))
    if numero is None:
        return (otros.with_entities(func.max(_NUMERO_VISIBLE)).scalar() or 0) + 1
    if otros.filter(_NUMERO_VISIBLE == numero).first():
        raise HTTPException(status_code=400, detail=f"Ya existe el pedido #{numero:03d}")
    return numero


@router.post("", response_model=PedidoOut, status_code=status.HTTP_201_CREATED)
def crear_pedido(data: PedidoCreate, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    pedido = Pedido(numero=_numero_libre(data.numero, db), fecha=data.fecha, notas=data.notas)
    db.add(pedido)
    db.flush()  # asigna el id
    registrar(f"Creó el pedido {num_pedido(pedido)}", pedido.id)
    db.commit()
    db.refresh(pedido)
    return PedidoOut(
        id=pedido.id,
        numero=pedido.numero,
        fecha=pedido.fecha,
        notas=pedido.notas,
        created_at=pedido.created_at,
        clientes=[],
    )


@router.put("/{pedido_id}", response_model=PedidoOut)
def actualizar_pedido(pedido_id: int, data: PedidoUpdate, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    pedido = db.query(Pedido).filter(
        Pedido.id == pedido_id, Pedido.deleted_at.is_(None)
    ).first()
    if not pedido:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")

    # exclude_unset distingue "campo no enviado" de "campo enviado como null".
    # Esto permite limpiar notas (enviar null) en vez de ignorarlas; un numero en
    # null se vuelve a asignar solo.
    cambios = data.model_dump(exclude_unset=True)
    if "fecha" in cambios and cambios["fecha"] is None:
        # fecha es obligatoria: no permitir nulearla
        del cambios["fecha"]
    if "numero" in cambios and cambios["numero"] != pedido.numero:
        cambios["numero"] = _numero_libre(cambios["numero"], db, pedido_id)
    envio = cambios.get("fecha_envio", pedido.fecha_envio)
    llegada = cambios.get("fecha_llegada", pedido.fecha_llegada)
    if envio and llegada and llegada < envio:
        raise HTTPException(status_code=400, detail="La fecha de llegada no puede ser anterior a la de envío")
    etiqueta = num_pedido(pedido)
    dif = diferencias(pedido, cambios, {
        "numero": ("número", texto), "fecha": ("fecha", texto), "notas": ("notas", texto),
        "fecha_envio": ("enviado", texto), "fecha_llegada": ("llegó", texto),
    })
    if dif:
        registrar(f"Editó el pedido {etiqueta} ({dif})", pedido_id)
    for campo, valor in cambios.items():
        setattr(pedido, campo, valor)

    db.commit()
    db.refresh(pedido)
    return obtener_pedido(pedido_id, db)


@router.delete("/{pedido_id}", status_code=status.HTTP_204_NO_CONTENT)
def eliminar_pedido(pedido_id: int, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    pedido = db.query(Pedido).filter(
        Pedido.id == pedido_id, Pedido.deleted_at.is_(None)
    ).first()
    if not pedido:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")
    now = datetime.now(timezone.utc)
    pedido.deleted_at = now
    registrar(f"Eliminó el pedido {num_pedido(pedido)}", pedido_id)
    # Marcar en cascada pedido_clientes, items y pagos
    for pc in pedido.pedido_clientes:
        if pc.deleted_at is None:
            pc.deleted_at = now
            for item in pc.items:
                if item.deleted_at is None:
                    item.deleted_at = now
            for pago in pc.pagos:
                if pago.deleted_at is None:
                    pago.deleted_at = now
    db.commit()


@router.post("/{pedido_id}/clientes/{cliente_id}", response_model=PedidoClienteOut, status_code=status.HTTP_201_CREATED)
def agregar_cliente_a_pedido(pedido_id: int, cliente_id: int, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    pedido = db.query(Pedido).filter(
        Pedido.id == pedido_id, Pedido.deleted_at.is_(None)
    ).first()
    if not pedido:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")

    cliente = db.query(Cliente).filter(
        Cliente.id == cliente_id, Cliente.deleted_at.is_(None)
    ).first()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    existente = db.query(PedidoCliente).filter(
        PedidoCliente.pedido_id == pedido_id,
        PedidoCliente.cliente_id == cliente_id,
        PedidoCliente.deleted_at.is_(None),
    ).first()
    if existente:
        raise HTTPException(status_code=400, detail="El cliente ya está en este pedido")

    pc = PedidoCliente(
        pedido_id=pedido_id,
        cliente_id=cliente_id,
        comision_por_item=cliente.comision_por_item,
    )
    db.add(pc)
    registrar(f"Agregó a {cliente.nombre} al pedido {num_pedido(pedido)}", pedido_id, cliente_id)
    db.commit()
    db.refresh(pc)
    return calcular_totales(pc)


@router.patch("/{pedido_id}/clientes/{cliente_id}/comision", response_model=PedidoClienteOut)
def actualizar_comision(pedido_id: int, cliente_id: int, data: PedidoClienteComisionUpdate, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    pc = db.query(PedidoCliente).filter(
        PedidoCliente.pedido_id == pedido_id,
        PedidoCliente.cliente_id == cliente_id,
        PedidoCliente.deleted_at.is_(None),
    ).first()
    if not pc:
        raise HTTPException(status_code=404, detail="Relacion no encontrada")
    dif = diferencias(pc, data.model_dump(), {"comision_por_item": ("comisión", dinero)})
    if dif:
        registrar(f"Cambió la comisión de {pc.cliente.nombre} ({dif})", pedido_id, cliente_id)
    pc.comision_por_item = data.comision_por_item
    db.commit()
    db.refresh(pc)
    return calcular_totales(pc)


@router.delete("/{pedido_id}/clientes/{cliente_id}", status_code=status.HTTP_204_NO_CONTENT)
def quitar_cliente_de_pedido(pedido_id: int, cliente_id: int, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    pc = db.query(PedidoCliente).filter(
        PedidoCliente.pedido_id == pedido_id,
        PedidoCliente.cliente_id == cliente_id,
        PedidoCliente.deleted_at.is_(None),
    ).first()
    if not pc:
        raise HTTPException(status_code=404, detail="Relación no encontrada")
    registrar(f"Quitó a {pc.cliente.nombre} del pedido {num_pedido(pc.pedido)}", pedido_id, cliente_id)
    now = datetime.now(timezone.utc)
    pc.deleted_at = now
    for item in pc.items:
        if item.deleted_at is None:
            item.deleted_at = now
    for pago in pc.pagos:
        if pago.deleted_at is None:
            pago.deleted_at = now
    db.commit()


@router.post("/{pedido_id}/clientes/{cliente_id}/mover", response_model=PedidoClienteOut)
def mover_cliente_a_pedido(pedido_id: int, cliente_id: int, data: MoverClienteRequest, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    if data.destino_pedido_id == pedido_id:
        raise HTTPException(status_code=400, detail="El pedido destino debe ser diferente al actual")

    pc_origen = (
        db.query(PedidoCliente)
        .options(
            selectinload(PedidoCliente.items),
            selectinload(PedidoCliente.pagos),
            selectinload(PedidoCliente.cliente),
        )
        .filter(
            PedidoCliente.pedido_id == pedido_id,
            PedidoCliente.cliente_id == cliente_id,
            PedidoCliente.deleted_at.is_(None),
        )
        .first()
    )
    if not pc_origen:
        raise HTTPException(status_code=404, detail="Cliente no encontrado en este pedido")

    pedido_destino = db.query(Pedido).filter(
        Pedido.id == data.destino_pedido_id,
        Pedido.deleted_at.is_(None),
    ).first()
    if not pedido_destino:
        raise HTTPException(status_code=404, detail="Pedido destino no encontrado")

    existente = db.query(PedidoCliente).filter(
        PedidoCliente.pedido_id == data.destino_pedido_id,
        PedidoCliente.cliente_id == cliente_id,
        PedidoCliente.deleted_at.is_(None),
    ).first()
    if existente:
        raise HTTPException(status_code=400, detail="El cliente ya está en el pedido destino")

    pc_nuevo = PedidoCliente(
        pedido_id=data.destino_pedido_id,
        cliente_id=cliente_id,
        comision_por_item=pc_origen.comision_por_item,
    )
    db.add(pc_nuevo)
    db.flush()

    # Se reasignan (no se copian): asi cada pago conserva su fecha original y
    # no quedan duplicados borrados que inflen estadisticas.
    # Via relacion (no FK suelta) para que el ORM saque cada uno de pc_origen;
    # list() porque el backref modifica la coleccion mientras se recorre.
    for item in list(pc_origen.items):
        if item.deleted_at is None:
            item.pedido_cliente = pc_nuevo
    for pago in list(pc_origen.pagos):
        if pago.deleted_at is None:
            pago.pedido_cliente = pc_nuevo

    pc_origen.deleted_at = datetime.now(timezone.utc)
    # Una fila en cada pedido: el historial de ambos debe mostrar el movimiento
    nombre, origen, destino = pc_origen.cliente.nombre, num_pedido(pc_origen.pedido), num_pedido(pedido_destino)
    registrar(f"Movió a {nombre} al pedido {destino}", pedido_id, cliente_id)
    registrar(f"Recibió a {nombre} desde el pedido {origen}", pedido_destino.id, cliente_id)
    db.commit()

    pc_nuevo = (
        db.query(PedidoCliente)
        .options(
            selectinload(PedidoCliente.items),
            selectinload(PedidoCliente.pagos),
            selectinload(PedidoCliente.cliente),
        )
        .filter(PedidoCliente.id == pc_nuevo.id)
        .first()
    )
    return calcular_totales(pc_nuevo)
