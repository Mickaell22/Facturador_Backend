from datetime import datetime, time, timezone

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, status
from sqlalchemy.orm import Session
from typing import List

from database import get_db
from models import Pago, PedidoCliente
from schemas import PagoCreate, PagoOut
from routers.pedidos import calcular_totales
from utils.bitacora import bitacora, dinero
from utils.cloudinary_helper import leer_imagen, upload_image
from utils.morosidad import ECUADOR, hoy_local

router = APIRouter(prefix="/pedido-clientes", tags=["pagos"])


def _get_pc(pc_id: int, db: Session, bloquear: bool = False) -> PedidoCliente:
    q = db.query(PedidoCliente).filter(
        PedidoCliente.id == pc_id, PedidoCliente.deleted_at.is_(None)
    )
    pc = (q.with_for_update() if bloquear else q).first()
    if not pc:
        raise HTTPException(status_code=404, detail="Relación pedido-cliente no encontrada")
    return pc


@router.get("/{pc_id}/pagos", response_model=List[PagoOut])
def listar_pagos(pc_id: int, db: Session = Depends(get_db)):
    _get_pc(pc_id, db)
    return (
        db.query(Pago)
        .filter(Pago.pedido_cliente_id == pc_id, Pago.deleted_at.is_(None))
        .order_by(Pago.fecha)
        .all()
    )


@router.post("/{pc_id}/pagos", response_model=PagoOut, status_code=status.HTTP_201_CREATED)
def registrar_pago(pc_id: int, data: PagoCreate, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    # Bloquea al pedido-cliente: dos envios a la vez se atienden uno tras otro y
    # el segundo ya ve el pago (y el saldo) del primero
    pc = _get_pc(pc_id, db, bloquear=True)
    if data.clave:
        previo = db.query(Pago).filter(Pago.clave == data.clave).first()
        if previo:
            if previo.deleted_at is None and previo.pedido_cliente_id == pc_id and previo.monto == data.monto:
                return previo  # reintento: el pago si se habia guardado
            raise HTTPException(status_code=400, detail=(
                f"Este pago ya se había guardado por {dinero(previo.monto)}. Cierra el panel y revisa la lista de pagos."))

    hoy = hoy_local()
    if data.fecha and data.fecha > hoy:
        raise HTTPException(status_code=400, detail="La fecha del pago no puede ser futura")
    if not data.permitir_exceso:
        saldo = max(calcular_totales(pc).saldo, 0)
        if data.monto > saldo:
            raise HTTPException(status_code=409, detail=(
                f"{pc.cliente.nombre} debe {dinero(saldo)} y el pago es de {dinero(data.monto)}: "
                f"quedarían {dinero(data.monto - saldo)} a su favor."))

    pago = Pago(pedido_cliente_id=pc_id, monto=data.monto, tipo=data.tipo, notas=data.notas, clave=data.clave)
    dia = ""
    if data.fecha and data.fecha != hoy:
        # Solo se conoce el dia: mediodia de Ecuador, para que no se corra al pasar a UTC
        pago.fecha = datetime.combine(data.fecha, time(12), ECUADOR)
        dia = f", pagado el {data.fecha}"
    db.add(pago)
    registrar(f"Registró un pago de {dinero(pago.monto)} ({pago.tipo}) de {pc.cliente.nombre}{dia}", pc.pedido_id, pc.cliente_id)
    db.commit()
    db.refresh(pago)
    return pago


@router.delete("/{pc_id}/pagos/{pago_id}", status_code=status.HTTP_204_NO_CONTENT)
def eliminar_pago(pc_id: int, pago_id: int, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    pago = db.query(Pago).filter(
        Pago.id == pago_id,
        Pago.pedido_cliente_id == pc_id,
        Pago.deleted_at.is_(None),
    ).first()
    if not pago:
        raise HTTPException(status_code=404, detail="Pago no encontrado")
    pago.deleted_at = datetime.now(timezone.utc)
    pc = pago.pedido_cliente
    registrar(f"Eliminó un pago de {dinero(pago.monto)} ({pago.tipo}) de {pc.cliente.nombre}", pc.pedido_id, pc.cliente_id)
    db.commit()


def _get_pago(pc_id: int, pago_id: int, db: Session) -> Pago:
    pago = db.query(Pago).filter(
        Pago.id == pago_id,
        Pago.pedido_cliente_id == pc_id,
        Pago.deleted_at.is_(None),
    ).first()
    if not pago:
        raise HTTPException(status_code=404, detail="Pago no encontrado")
    return pago


@router.delete("/{pc_id}/pagos/{pago_id}/comprobante", response_model=PagoOut)
def eliminar_comprobante(pc_id: int, pago_id: int, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    pago = _get_pago(pc_id, pago_id, db)
    pago.comprobante_url = None
    pc = pago.pedido_cliente
    registrar(f"Quitó el comprobante del pago de {dinero(pago.monto)} de {pc.cliente.nombre}", pc.pedido_id, pc.cliente_id)
    db.commit()
    db.refresh(pago)
    return pago


@router.post("/{pc_id}/pagos/{pago_id}/comprobante", response_model=PagoOut)
async def subir_comprobante(
    pc_id: int,
    pago_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    registrar=Depends(bitacora),
):
    pago = _get_pago(pc_id, pago_id, db)
    content = await leer_imagen(file)
    url = upload_image(content, folder="facturador/comprobantes")
    # El primer comprobante es parte de registrar el pago: no se registra aparte
    if pago.comprobante_url:
        pc = pago.pedido_cliente
        registrar(f"Cambió el comprobante del pago de {dinero(pago.monto)} de {pc.cliente.nombre}", pc.pedido_id, pc.cliente_id)
    pago.comprobante_url = url
    db.commit()
    db.refresh(pago)
    return pago
