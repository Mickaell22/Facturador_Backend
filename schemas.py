from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated, Optional, List
from datetime import date, datetime
from decimal import Decimal

# Limites alineados con las columnas de models.py: sin esto un texto largo
# revienta en la BD con un 500 en vez de un 422 legible.
Nombre = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Articulo = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
TipoPago = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Monto = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]
Importe = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]
NumeroPedido = Annotated[int, Field(gt=0, le=999999)]


# ── Alias ──────────────────────────────────────────────
class AliasBase(BaseModel):
    alias: Nombre

class AliasOut(AliasBase):
    id: int
    model_config = {"from_attributes": True}


# ── Cliente ────────────────────────────────────────────
class ClienteCreate(BaseModel):
    nombre: Nombre
    comision_por_item: Optional[Importe] = Decimal("0.50")
    aliases: Optional[List[Nombre]] = []

class ClienteUpdate(BaseModel):
    nombre: Optional[Nombre] = None
    comision_por_item: Optional[Importe] = None

class ClienteOut(BaseModel):
    id: int
    nombre: str
    comision_por_item: Decimal
    aliases: List[AliasOut] = []
    created_at: datetime
    total_pedidos: int = 0
    model_config = {"from_attributes": True}


# ── Item ───────────────────────────────────────────────
class ItemCreate(BaseModel):
    numero: Optional[int] = None
    link: Optional[str] = None
    articulo: Optional[Articulo] = None
    precio: Optional[Importe] = None
    activo: Optional[bool] = True

class ItemUpdate(BaseModel):
    numero: Optional[int] = None
    link: Optional[str] = None
    articulo: Optional[Articulo] = None
    precio: Optional[Importe] = None
    activo: Optional[bool] = None
    imagen_url: Optional[str] = None

class ItemOut(BaseModel):
    id: int
    pedido_cliente_id: int
    numero: Optional[int]
    link: Optional[str]
    articulo: Optional[str]
    imagen_url: Optional[str]
    activo: bool
    precio: Optional[Decimal]
    created_at: datetime
    model_config = {"from_attributes": True}


# ── Pago ───────────────────────────────────────────────
class PagoCreate(BaseModel):
    monto: Monto
    tipo: Optional[TipoPago] = "transferencia"
    notas: Optional[str] = None
    # Dia en que el cliente pago. Sin fecha (o con la de hoy) es "ahora"
    fecha: Optional[date] = None
    # Identifica el intento: reintentar con la misma clave no crea otro pago
    clave: Optional[Annotated[str, StringConstraints(min_length=1, max_length=36)]] = None
    # False: responde 409 si el pago supera el saldo, para que el front pregunte
    permitir_exceso: bool = True

class PagoOut(BaseModel):
    id: int
    pedido_cliente_id: int
    monto: Decimal
    tipo: str
    comprobante_url: Optional[str]
    fecha: datetime
    notas: Optional[str]
    model_config = {"from_attributes": True}


# ── PedidoCliente ──────────────────────────────────────
class PedidoClienteComisionUpdate(BaseModel):
    comision_por_item: Importe

class MoverClienteRequest(BaseModel):
    destino_pedido_id: int

class MoverItemsRequest(BaseModel):
    # Mueve artículos sueltos al PedidoCliente destino (mismo pedido u otro).
    # El destino debe existir; los items se reasignan, no se duplican.
    item_ids: List[int]
    destino_pc_id: int

class CargarItemsRequest(BaseModel):
    # Carga en lote ("Cargar carrito"): todos se crean en una sola transaccion.
    items: List[ItemCreate] = Field(min_length=1, max_length=200)

class PedidoClienteOut(BaseModel):
    id: int
    cliente_id: int
    cliente_nombre: str
    cliente_comision: Decimal
    estado_pago: str
    token_publico: Optional[str] = None
    items: List[ItemOut] = []
    pagos: List[PagoOut] = []
    # calculados
    subtotal: Decimal = Decimal("0")
    comision: Decimal = Decimal("0")
    total: Decimal = Decimal("0")
    total_pagado: Decimal = Decimal("0")
    saldo: Decimal = Decimal("0")
    model_config = {"from_attributes": True}


# ── Pedido ─────────────────────────────────────────────
class PedidoCreate(BaseModel):
    numero: Optional[NumeroPedido] = None
    fecha: date
    notas: Optional[str] = None

class PedidoUpdate(BaseModel):
    numero: Optional[NumeroPedido] = None
    fecha: Optional[date] = None
    notas: Optional[str] = None
    fecha_envio: Optional[date] = None
    fecha_llegada: Optional[date] = None

class PedidoOut(BaseModel):
    id: int
    numero: Optional[int]
    fecha: date
    notas: Optional[str]
    fecha_envio: Optional[date] = None
    fecha_llegada: Optional[date] = None
    created_at: datetime
    clientes: List[PedidoClienteOut] = []
    model_config = {"from_attributes": True}

class PedidoListOut(BaseModel):
    id: int
    numero: Optional[int]
    fecha: date
    notas: Optional[str]
    total_clientes: int = 0
    total_pendientes: int = 0
    total_items: int = 0
    clientes_nombres: List[str] = []
    total_por_cobrar: Decimal = Decimal("0")
    total_cobrado: Decimal = Decimal("0")
    model_config = {"from_attributes": True}


# ── Historial de cambios ───────────────────────────────
class CambioOut(BaseModel):
    id: int
    fecha: datetime
    usuario: str
    descripcion: str
    pedido_id: Optional[int]
    model_config = {"from_attributes": True}
