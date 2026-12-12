"""Historial de cambios: quien hizo que y cuando.

Cada endpoint que modifica datos recibe `registrar = Depends(bitacora)` y lo
llama ANTES de su db.commit(): el registro va en la misma transaccion, asi que
si el cambio falla tampoco queda en el historial.

La descripcion guarda los nombres como texto a proposito: el historial debe
decir como se llamaba el cliente o articulo en ese momento, aunque luego cambie.
"""
from fastapi import Depends
from sqlalchemy.orm import Session

from database import get_db
from models import Cambio, Item, Pedido
from routers.auth import get_current_user


def bitacora(db: Session = Depends(get_db), usuario: str = Depends(get_current_user)):
    def registrar(descripcion: str, pedido_id: int | None = None, cliente_id: int | None = None) -> None:
        db.add(Cambio(usuario=usuario, descripcion=descripcion, pedido_id=pedido_id, cliente_id=cliente_id))
    return registrar


def num_pedido(p: Pedido) -> str:
    return f"#{p.numero if p.numero is not None else p.id:03d}"


def nombre_item(i: Item) -> str:
    nombre = i.articulo or f"Item #{i.numero}"
    return f"«{nombre[:60]}…»" if len(nombre) > 60 else f"«{nombre}»"


def lista_items(items: list[Item]) -> str:
    """'1 artículo: «a»' / '7 artículos: «a», «b», «c» y 4 más'"""
    texto = f"{len(items)} artículo{'s' if len(items) != 1 else ''}: " + ", ".join(nombre_item(i) for i in items[:3])
    return texto + (f" y {len(items) - 3} más" if len(items) > 3 else "")


def dinero(v) -> str:
    return "sin precio" if v is None else f"${v:.2f}"


def diferencias(obj, cambios: dict, etiquetas: dict) -> str:
    """Campos que de verdad cambian, como 'precio: $1.00 → $2.00'. Llamar ANTES
    de aplicar `cambios` sobre `obj`. Vacio si nada cambia."""
    partes = []
    for campo, (etiqueta, formato) in etiquetas.items():
        if campo in cambios and getattr(obj, campo) != cambios[campo]:
            partes.append(f"{etiqueta}: {formato(getattr(obj, campo))} → {formato(cambios[campo])}")
    return ", ".join(partes)


def texto(v) -> str:
    return "vacío" if v in (None, "") else str(v)
