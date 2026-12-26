from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from typing import List

from database import get_db
from models import Item, PedidoCliente
from schemas import ItemCreate, ItemUpdate, ItemOut, MoverItemsRequest, CargarItemsRequest
from utils.bitacora import bitacora, diferencias, dinero, lista_items, nombre_item, num_pedido, texto
from utils.cloudinary_helper import leer_imagen, upload_image

router = APIRouter(prefix="/pedido-clientes", tags=["items"])


def _get_pc(pc_id: int, db: Session, bloquear: bool = False) -> PedidoCliente:
    q = db.query(PedidoCliente).filter(
        PedidoCliente.id == pc_id, PedidoCliente.deleted_at.is_(None)
    )
    pc = (q.with_for_update() if bloquear else q).first()
    if not pc:
        raise HTTPException(status_code=404, detail="Relación pedido-cliente no encontrada")
    return pc


def _siguiente_numero(pc_id: int, db: Session) -> int:
    return (db.query(func.max(Item.numero)).filter(
        Item.pedido_cliente_id == pc_id,
        Item.deleted_at.is_(None),
    ).scalar() or 0) + 1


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
def crear_item(pc_id: int, data: ItemCreate, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    # Se numera aqui y no en el front: con dos pestañas abiertas se repetia
    pc = _get_pc(pc_id, db, bloquear=True)
    item = Item(pedido_cliente_id=pc_id, **data.model_dump(exclude={"numero"}), numero=_siguiente_numero(pc_id, db))
    db.add(item)
    registrar(f"Agregó {nombre_item(item)} ({dinero(item.precio)}) a {pc.cliente.nombre}", pc.pedido_id, pc.cliente_id)
    db.commit()
    db.refresh(item)
    return item


@router.post("/{pc_id}/items/lote", response_model=List[ItemOut], status_code=status.HTTP_201_CREATED)
def cargar_items(pc_id: int, data: CargarItemsRequest, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    # Todo o nada: si un item falla no queda el carrito a medias. Se numeran al
    # final del cliente (el numero que venga en el body se ignora).
    pc = _get_pc(pc_id, db, bloquear=True)
    siguiente = _siguiente_numero(pc_id, db)

    items = []
    for i, d in enumerate(data.items):
        items.append(Item(pedido_cliente_id=pc_id, **d.model_dump(exclude={"numero"}), numero=siguiente + i))
    db.add_all(items)
    registrar(f"Cargó {lista_items(items)} a {pc.cliente.nombre}", pc.pedido_id, pc.cliente_id)
    db.commit()
    for item in items:
        db.refresh(item)
    return items


@router.post("/{pc_id}/items/mover")
def mover_items(pc_id: int, data: MoverItemsRequest, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    if not data.item_ids:
        raise HTTPException(status_code=400, detail="No se seleccionó ningún artículo")
    if data.destino_pc_id == pc_id:
        raise HTTPException(status_code=400, detail="El cliente destino debe ser distinto al de origen")

    origen = _get_pc(pc_id, db)
    destino = _get_pc(data.destino_pc_id, db)  # valida que el destino exista y esté activo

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
    siguiente = _siguiente_numero(data.destino_pc_id, db)

    items.sort(key=lambda i: (i.numero or 0, i.id))
    que = lista_items(items)  # antes de renumerar: cita el numero que tenian
    if origen.pedido_id == destino.pedido_id:
        registrar(f"Movió {que} de {origen.cliente.nombre} a {destino.cliente.nombre}",
                  origen.pedido_id, origen.cliente_id)
    else:
        # Una fila en cada pedido: el historial de ambos debe mostrar el movimiento
        registrar(f"Movió {que} de {origen.cliente.nombre} a {destino.cliente.nombre} (pedido {num_pedido(destino.pedido)})",
                  origen.pedido_id, origen.cliente_id)
        registrar(f"Recibió {que} para {destino.cliente.nombre} desde {origen.cliente.nombre} (pedido {num_pedido(origen.pedido)})",
                  destino.pedido_id, destino.cliente_id)

    for item in items:
        item.pedido_cliente_id = data.destino_pc_id
        item.numero = siguiente
        siguiente += 1

    _renumerar(pc_id, db)
    db.commit()
    return {"movidos": len(items), "destino_pc_id": data.destino_pc_id}


@router.put("/{pc_id}/items/{item_id}", response_model=ItemOut)
def actualizar_item(pc_id: int, item_id: int, data: ItemUpdate, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    item = db.query(Item).filter(
        Item.id == item_id,
        Item.pedido_cliente_id == pc_id,
        Item.deleted_at.is_(None),
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item no encontrado")

    cambios = data.model_dump(exclude_unset=True)
    pc = item.pedido_cliente
    de = f"{nombre_item(item)} de {pc.cliente.nombre}"
    if cambios.get("activo") is not None and cambios["activo"] != item.activo:
        registrar(f"{'Activó' if cambios['activo'] else 'Desactivó'} {de}", pc.pedido_id, pc.cliente_id)
    dif = diferencias(item, cambios, {
        "articulo": ("nombre", texto), "precio": ("precio", dinero), "link": ("link", texto),
    })
    if dif:
        registrar(f"Editó {de} ({dif})", pc.pedido_id, pc.cliente_id)
    for field, value in cambios.items():
        setattr(item, field, value)

    db.commit()
    db.refresh(item)
    return item


@router.delete("/{pc_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def eliminar_item(pc_id: int, item_id: int, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    item = db.query(Item).filter(
        Item.id == item_id,
        Item.pedido_cliente_id == pc_id,
        Item.deleted_at.is_(None),
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item no encontrado")
    item.deleted_at = datetime.now(timezone.utc)
    pc = item.pedido_cliente
    registrar(f"Eliminó {nombre_item(item)} ({dinero(item.precio)}) de {pc.cliente.nombre}", pc.pedido_id, pc.cliente_id)
    _renumerar(pc_id, db)
    db.commit()


@router.delete("/{pc_id}/items/{item_id}/imagen", response_model=ItemOut)
def eliminar_imagen_item(pc_id: int, item_id: int, db: Session = Depends(get_db), registrar=Depends(bitacora)):
    item = db.query(Item).filter(
        Item.id == item_id,
        Item.pedido_cliente_id == pc_id,
        Item.deleted_at.is_(None),
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item no encontrado")
    item.imagen_url = None
    pc = item.pedido_cliente
    registrar(f"Quitó la foto de {nombre_item(item)} de {pc.cliente.nombre}", pc.pedido_id, pc.cliente_id)
    db.commit()
    db.refresh(item)
    return item


@router.post("/{pc_id}/items/{item_id}/imagen", response_model=ItemOut)
async def subir_imagen_item(
    pc_id: int,
    item_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    registrar=Depends(bitacora),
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
    # La primera foto no se registra: es parte de agregar el articulo, y en
    # Cargar carrito meteria una fila por foto
    if item.imagen_url:
        pc = item.pedido_cliente
        registrar(f"Cambió la foto de {nombre_item(item)} de {pc.cliente.nombre}", pc.pedido_id, pc.cliente_id)
    item.imagen_url = url
    db.commit()
    db.refresh(item)
    return item
