from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from typing import List

from database import get_db
from models import Cliente, ClienteAlias, Pedido, PedidoCliente
from schemas import ClienteCreate, ClienteUpdate, ClienteOut, AliasBase
from utils.bitacora import bitacora, diferencias, dinero, texto

router = APIRouter(prefix="/clientes", tags=["clientes"])


def _buscar_por_nombre(nombre: str, db: Session) -> Cliente | None:
    """Cliente con ese nombre sin distinguir mayusculas ni espacios de mas
    ("nicol" = "Nicol"). Si hay varios: primero uno vigente, luego el identico."""
    clave = lambda s: " ".join(s.casefold().split())
    # ponytail: recorre todos los nombres (son decenas); con miles, indice sobre lower(nombre)
    iguales = [c for c in db.query(Cliente).all() if clave(c.nombre) == clave(nombre)]
    return min(iguales, key=lambda c: (c.deleted_at is not None, c.nombre != nombre), default=None)


@router.get("", response_model=List[ClienteOut])
def listar_clientes(db: Session = Depends(get_db)):
    clientes = (
        db.query(Cliente)
        .filter(Cliente.deleted_at.is_(None))
        .order_by(Cliente.nombre)
        .all()
    )
    conteo = dict(
        db.query(PedidoCliente.cliente_id, func.count(PedidoCliente.id))
        .join(PedidoCliente.pedido)
        .filter(PedidoCliente.deleted_at.is_(None), Pedido.deleted_at.is_(None))
        .group_by(PedidoCliente.cliente_id)
        .all()
    )
    for c in clientes:
        c.total_pedidos = conteo.get(c.id, 0)  # atributo transitorio para ClienteOut
    return clientes


@router.get("/{cliente_id}", response_model=ClienteOut)
def obtener_cliente(cliente_id: int, db: Session = Depends(get_db)):
    cliente = db.query(Cliente).filter(
        Cliente.id == cliente_id, Cliente.deleted_at.is_(None)
    ).first()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    return cliente


@router.post("", response_model=ClienteOut, status_code=status.HTTP_201_CREATED)
def crear_cliente(data: ClienteCreate, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    # nombre es UNIQUE en la BD aunque el cliente este borrado (soft delete):
    # si ya existio, se reactiva en vez de chocar con un 500.
    existente = _buscar_por_nombre(data.nombre, db)
    if existente and existente.deleted_at is None:
        raise HTTPException(status_code=400, detail=f"Ya existe el cliente {existente.nombre}")

    if existente:
        cliente = existente
        cliente.deleted_at = None
        cliente.nombre = data.nombre
        cliente.comision_por_item = data.comision_por_item
    else:
        cliente = Cliente(nombre=data.nombre, comision_por_item=data.comision_por_item)
        db.add(cliente)
    db.flush()
    registrar(f"{'Reactivó' if existente else 'Creó'} al cliente {cliente.nombre}", cliente_id=cliente.id)

    for alias_str in (data.aliases or []):
        alias_str = alias_str.strip()
        if alias_str and not db.query(ClienteAlias).filter(ClienteAlias.alias == alias_str).first():
            db.add(ClienteAlias(cliente_id=cliente.id, alias=alias_str))

    db.commit()
    db.refresh(cliente)
    return cliente


@router.put("/{cliente_id}", response_model=ClienteOut)
def actualizar_cliente(cliente_id: int, data: ClienteUpdate, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    cliente = db.query(Cliente).filter(
        Cliente.id == cliente_id, Cliente.deleted_at.is_(None)
    ).first()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    dif = diferencias(cliente, data.model_dump(exclude_none=True), {
        "nombre": ("nombre", texto), "comision_por_item": ("comisión", dinero),
    })
    if dif:
        registrar(f"Editó al cliente {cliente.nombre} ({dif})", cliente_id=cliente_id)

    if data.nombre is not None and data.nombre != cliente.nombre:
        ocupado = _buscar_por_nombre(data.nombre, db)
        # Corregir solo las mayusculas de su propio nombre si se permite
        if ocupado and ocupado.id != cliente_id:
            detalle = f"Ya existe el cliente {ocupado.nombre}" if ocupado.deleted_at is None \
                else "Ese nombre lo usa un cliente eliminado; créalo de nuevo para reactivarlo"
            raise HTTPException(status_code=400, detail=detalle)
        cliente.nombre = data.nombre
    if data.comision_por_item is not None:
        cliente.comision_por_item = data.comision_por_item

    db.commit()
    db.refresh(cliente)
    return cliente


@router.delete("/{cliente_id}", status_code=status.HTTP_204_NO_CONTENT)
def eliminar_cliente(cliente_id: int, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    cliente = db.query(Cliente).filter(
        Cliente.id == cliente_id, Cliente.deleted_at.is_(None)
    ).first()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    total_pedidos = db.query(PedidoCliente).filter(
        PedidoCliente.cliente_id == cliente_id,
        PedidoCliente.deleted_at.is_(None),
    ).count()
    if total_pedidos > 0:
        raise HTTPException(
            status_code=400,
            detail=f"No se puede eliminar: {cliente.nombre} tiene {total_pedidos} pedido(s) asociado(s).",
        )

    cliente.deleted_at = datetime.now(timezone.utc)
    registrar(f"Eliminó al cliente {cliente.nombre}", cliente_id=cliente_id)
    db.commit()


@router.post("/{cliente_id}/aliases", response_model=ClienteOut)
def agregar_alias(cliente_id: int, data: AliasBase, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    cliente = db.query(Cliente).filter(
        Cliente.id == cliente_id, Cliente.deleted_at.is_(None)
    ).first()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    existente = db.query(ClienteAlias).filter(ClienteAlias.alias == data.alias).first()
    if existente:
        raise HTTPException(status_code=400, detail="Ese alias ya está en uso")

    db.add(ClienteAlias(cliente_id=cliente_id, alias=data.alias))
    registrar(f"Agregó el alias «{data.alias}» a {cliente.nombre}", cliente_id=cliente_id)
    db.commit()
    db.refresh(cliente)
    return cliente


@router.delete("/{cliente_id}/aliases/{alias_id}", status_code=status.HTTP_204_NO_CONTENT)
def eliminar_alias(cliente_id: int, alias_id: int, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    alias = db.query(ClienteAlias).filter(
        ClienteAlias.id == alias_id,
        ClienteAlias.cliente_id == cliente_id,
    ).first()
    if not alias:
        raise HTTPException(status_code=404, detail="Alias no encontrado")
    registrar(f"Quitó el alias «{alias.alias}» de {alias.cliente.nombre}", cliente_id=cliente_id)
    db.delete(alias)
    db.commit()
