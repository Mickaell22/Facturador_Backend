from uuid import uuid4
from sqlalchemy import Column, Integer, String, Numeric, Boolean, Date, DateTime, Text, ForeignKey, Index, text
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from database import Base


class Cliente(Base):
    __tablename__ = "clientes"

    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String(100), nullable=False, unique=True)
    comision_por_item = Column(Numeric(10, 2), default=0.50)
    token_publico = Column(String(36), unique=True, default=lambda: str(uuid4()))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    aliases = relationship("ClienteAlias", back_populates="cliente", cascade="all, delete-orphan")
    pedido_clientes = relationship("PedidoCliente", back_populates="cliente", order_by="PedidoCliente.id")


class ClienteAlias(Base):
    __tablename__ = "cliente_aliases"

    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id", ondelete="CASCADE"), nullable=False)
    alias = Column(String(100), nullable=False, unique=True)

    cliente = relationship("Cliente", back_populates="aliases")


class Pedido(Base):
    __tablename__ = "pedidos"

    id = Column(Integer, primary_key=True, index=True)
    numero = Column(Integer, nullable=True)
    fecha = Column(Date, nullable=False)
    # Marcan cuando se debe pagar (ver utils/morosidad.py). NULL = aun no pasa
    fecha_envio = Column(Date, nullable=True)
    fecha_llegada = Column(Date, nullable=True)
    notas = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    # Clientes en el orden en que se agregaron al pedido (sin order_by, Postgres
    # devuelve un orden fisico que cambia con cada UPDATE)
    pedido_clientes = relationship("PedidoCliente", back_populates="pedido", cascade="all, delete-orphan",
                                   order_by="PedidoCliente.id")


class PedidoCliente(Base):
    __tablename__ = "pedido_clientes"

    id = Column(Integer, primary_key=True, index=True)
    pedido_id = Column(Integer, ForeignKey("pedidos.id", ondelete="CASCADE"), nullable=False)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False)
    comision_por_item = Column(Numeric(10, 2), nullable=True)
    estado_pago = Column(String(20), default="PENDIENTE")
    token_publico = Column(String(36), unique=True, default=lambda: str(uuid4()))
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index('uq_pedido_cliente_activo', 'pedido_id', 'cliente_id',
              unique=True, postgresql_where=text('deleted_at IS NULL')),
    )

    pedido = relationship("Pedido", back_populates="pedido_clientes")
    cliente = relationship("Cliente", back_populates="pedido_clientes")
    # Orden explicito: sin el, Postgres devuelve el orden fisico de las filas, que
    # cambia al hacer UPDATE (p.ej. al renumerar) y desordena facturas y Excel.
    items = relationship("Item", back_populates="pedido_cliente", cascade="all, delete-orphan",
                         order_by="[Item.numero.asc().nulls_last(), Item.id]")
    pagos = relationship("Pago", back_populates="pedido_cliente", cascade="all, delete-orphan",
                         order_by="[Pago.fecha, Pago.id]")


class Item(Base):
    __tablename__ = "items"

    id = Column(Integer, primary_key=True, index=True)
    pedido_cliente_id = Column(Integer, ForeignKey("pedido_clientes.id", ondelete="CASCADE"), nullable=False)
    numero = Column(Integer, nullable=True)
    link = Column(Text, nullable=True)
    articulo = Column(String(200), nullable=True)
    imagen_url = Column(Text, nullable=True)
    # activo=False: el item queda guardado en el pedido pero no se factura ni
    # aparece en la factura del cliente (se "desactiva" sin borrarlo).
    activo = Column(Boolean, nullable=False, server_default=text("true"), default=True)
    precio = Column(Numeric(10, 2), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    pedido_cliente = relationship("PedidoCliente", back_populates="items")


class Pago(Base):
    __tablename__ = "pagos"

    id = Column(Integer, primary_key=True, index=True)
    pedido_cliente_id = Column(Integer, ForeignKey("pedido_clientes.id", ondelete="CASCADE"), nullable=False)
    monto = Column(Numeric(10, 2), nullable=False)
    tipo = Column(String(50), default="transferencia")
    comprobante_url = Column(Text, nullable=True)
    fecha = Column(DateTime(timezone=True), server_default=func.now())
    notas = Column(Text, nullable=True)
    # La manda el front, una por intento de pago: evita duplicarlo al reintentar
    clave = Column(String(36), unique=True, nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    pedido_cliente = relationship("PedidoCliente", back_populates="pagos")


class Cambio(Base):
    """Historial de cambios (ver utils/bitacora.py). Solo se agregan filas."""
    __tablename__ = "cambios"

    id = Column(Integer, primary_key=True)
    fecha = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    usuario = Column(String(255), nullable=False)
    descripcion = Column(Text, nullable=False)
    pedido_id = Column(Integer, ForeignKey("pedidos.id", ondelete="SET NULL"), nullable=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id", ondelete="SET NULL"), nullable=True)
