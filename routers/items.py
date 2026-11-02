from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from typing import List

from database import get_db
from models import Item, PedidoCliente
from schemas import ItemCreate, ItemUpdate, ItemOut, MoverItemsRequest, CargarItemsRequest
from utils.cloudinary_helper import leer_imagen, upload_image

router = APIRouter(prefix="/pedido-clientes", tags=["items"])


def _get_pc(pc_id: int, db: Session) -> PedidoCliente:
    pc = db.query(PedidoCliente).filter(
        PedidoCliente.id == pc_id, PedidoCliente.deleted_at.is_(None)
    ).first()
    if not pc:
        raise HTTPException(status_code=404, detail="Relación pedido-cliente no encontrada")
    return pc


def _renumerar(pc_id: int, db: Session) -> None:
    # Deja Item.numero seguido (1..n) tras borrar o mover, para que la factura
    # no muestre huecos (#01, #03...). Cuentan tambien los inactivos.
    db.flush()  # la sesion no hace autoflush: el query debe ver los cambios
    items = db.query(Item).filter(
        Item.pedido_cliente_id == pc_id, Item.deleted_at.is_(None)
    ).order_by(Item.numero.asc().nulls_last(), Item.id).all()
    for n, item in enumerate(items, start=1):
        item.numero = n


@router.get("/{pc_id}/items", response_model=List[ItemOut])
def listar_items(pc_id: int, db: Session = Depends(get_db)):
    _get_pc(pc_id, db)
    return (
        db.query(Item)
        .filter(Item.pedido_cliente_id == pc_id, Item.deleted_at.is_(None))
        .order_by(Item.numero)
        .all()
    )


@router.post("/{pc_id}/items", response_model=ItemOut, status_code=status.HTTP_201_CREATED)
def crear_item(pc_id: int, data: ItemCreate, db: Session = Depends(get_db)):
    _get_pc(pc_id, db)
    item = Item(pedido_cliente_id=pc_id, **data.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.post("/{pc_id}/items/lote", response_model=List[ItemOut], status_code=status.HTTP_201_CREATED)
def cargar_items(pc_id: int, data: CargarItemsRequest, db: Session = Depends(get_db)):
    # Todo o nada: si un item falla no queda el carrito a medias. Se numeran al
    # final del cliente (el numero que venga en el body se ignora).
    _get_pc(pc_id, db)
    siguiente = (db.query(func.max(Item.numero)).filter(
        Item.pedido_cliente_id == pc_id,
        Item.deleted_at.is_(None),
    ).scalar() or 0) + 1

    items = []
    for i, d in enumerate(data.items):
        items.append(Item(pedido_cliente_id=pc_id, **d.model_dump(exclude={"numero"}), numero=siguiente + i))
    db.add_all(items)
    db.commit()
    for item in items:
        db.refresh(item)
    return items


@router.post("/{pc_id}/items/mover")
def mover_items(pc_id: int, data: MoverItemsRequest, db: Session = Depends(get_db)):
    if not data.item_ids:
        raise HTTPException(status_code=400, detail="No se seleccionó ningún artículo")
    if data.destino_pc_id == pc_id:
        raise HTTPException(status_code=400, detail="El cliente destino debe ser distinto al de origen")

    _get_pc(pc_id, db)
    _get_pc(data.destino_pc_id, db)  # valida que el destino exista y esté activo

    ids = set(data.item_ids)
    items = db.query(Item).filter(
        Item.id.in_(ids),
        Item.pedido_cliente_id == pc_id,
        Item.deleted_at.is_(None),
    ).all()
    if len(items) != len(ids):
        raise HTTPException(
            status_code=400,
            detail="Algunos artículos no pertenecen a este cliente o no existen",
        )

    # Renumerar los movidos para que queden al final del cliente destino,
    # evitando colisiones de Item.numero dentro del PedidoCliente destino.
    siguiente = (db.query(func.max(Item.numero)).filter(
        Item.pedido_cliente_id == data.destino_pc_id,
        Item.deleted_at.is_(None),
    ).scalar() or 0) + 1

    for item in sorted(items, key=lambda i: (i.numero or 0, i.id)):
        item.pedido_cliente_id = data.destino_pc_id
        item.numero = siguiente
        siguiente += 1

    _renumerar(pc_id, db)
    db.commit()
    return {"movidos": len(items), "destino_pc_id": data.destino_pc_id}


@router.put("/{pc_id}/items/{item_id}", response_model=ItemOut)
def actualizar_item(pc_id: int, item_id: int, data: ItemUpdate, db: Session = Depends(get_db)):
    item = db.query(Item).filter(
        Item.id == item_id,
        Item.pedido_cliente_id == pc_id,
        Item.deleted_at.is_(None),
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item no encontrado")

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(item, field, value)

    db.commit()
    db.refresh(item)
    return item


@router.delete("/{pc_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def eliminar_item(pc_id: int, item_id: int, db: Session = Depends(get_db)):
    item = db.query(Item).filter(
        Item.id == item_id,
        Item.pedido_cliente_id == pc_id,
        Item.deleted_at.is_(None),
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item no encontrado")
    item.deleted_at = datetime.now(timezone.utc)
    _renumerar(pc_id, db)
    db.commit()


@router.delete("/{pc_id}/items/{item_id}/imagen", response_model=ItemOut)
def eliminar_imagen_item(pc_id: int, item_id: int, db: Session = Depends(get_db)):
    item = db.query(Item).filter(
        Item.id == item_id,
        Item.pedido_cliente_id == pc_id,
        Item.deleted_at.is_(None),
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item no encontrado")
    item.imagen_url = None
    db.commit()
    db.refresh(item)
    return item


@router.post("/{pc_id}/items/{item_id}/imagen", response_model=ItemOut)
async def subir_imagen_item(
    pc_id: int,
    item_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    item = db.query(Item).filter(
        Item.id == item_id,
        Item.pedido_cliente_id == pc_id,
        Item.deleted_at.is_(None),
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item no encontrado")

    content = await leer_imagen(file)
    url = upload_image(content, folder="facturador/productos")
    item.imagen_url = url
    db.commit()
    db.refresh(item)
    return item
