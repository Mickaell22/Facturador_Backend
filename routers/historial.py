from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from database import get_db
from models import Cambio
from schemas import CambioOut

router = APIRouter(prefix="/historial", tags=["historial"])


@router.get("", response_model=List[CambioOut])
def listar_cambios(
    pedido_id: Optional[int] = None,
    antes_de: Optional[int] = None,
    limite: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    # Pagina por id (no por offset): si entran cambios nuevos mientras se
    # navega, la pagina siguiente no repite filas.
    q = db.query(Cambio)
    if pedido_id is not None:
        q = q.filter(Cambio.pedido_id == pedido_id)
    if antes_de is not None:
        q = q.filter(Cambio.id < antes_de)
    return q.order_by(Cambio.id.desc()).limit(limite).all()
