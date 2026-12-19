"""Modelos da loja: produtos, pedidos e itens do pedido.

Preços são guardados em centavos (inteiro) para nunca somar dinheiro
em ponto flutuante; a API expõe o valor em reais.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

ORDER_STATUSES = ("novo", "confirmado", "entregue", "cancelado")

# Transições permitidas do pedido. "entregue" e "cancelado" são finais.
STATUS_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "novo": ("confirmado", "cancelado"),
    "confirmado": ("entregue", "cancelado"),
    "entregue": (),
    "cancelado": (),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    price_cents: Mapped[int] = mapped_column(Integer)
    # Preço antigo (riscado) quando há promoção; NULL = sem promoção.
    old_price_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_new: Mapped[bool] = mapped_column(Boolean, default=False)
    featured: Mapped[bool] = mapped_column(Boolean, default=False)
    # Tamanhos separados por vírgula (ex.: "P,M,G,GG"); vazio = tamanho único.
    sizes: Mapped[str] = mapped_column(String(120), default="")
    category: Mapped[str] = mapped_column(String(80), default="Geral")
    # URL ou caminho da foto (ex.: /static/produtos/camiseta.jpg); vazio = sem foto.
    image_url: Mapped[str] = mapped_column(String(500), default="")
    stock: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_name: Mapped[str] = mapped_column(String(160))
    customer_phone: Mapped[str] = mapped_column(String(40), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="novo")
    # total = subtotal - desconto do cupom + frete (tudo em centavos).
    subtotal_cents: Mapped[int] = mapped_column(Integer, default=0)
    discount_cents: Mapped[int] = mapped_column(Integer, default=0)
    shipping_cents: Mapped[int] = mapped_column(Integer, default=0)
    coupon_code: Mapped[str] = mapped_column(String(40), default="")
    # Destino do frete calculado por CEP; vazio/0 em pedidos antigos
    # ou sem CEP informado (frete fixo).
    shipping_cep: Mapped[str] = mapped_column(String(9), default="")
    shipping_region: Mapped[str] = mapped_column(String(80), default="")
    shipping_days_min: Mapped[int] = mapped_column(Integer, default=0)
    shipping_days_max: Mapped[int] = mapped_column(Integer, default=0)
    total_cents: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE")
    )
    # Se o produto for removido do catálogo, o item guarda nome e preço
    # da época da venda (snapshot) e product_id vira NULL.
    product_id: Mapped[int | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), nullable=True
    )
    product_name: Mapped[str] = mapped_column(String(160))
    size: Mapped[str] = mapped_column(String(20), default="")
    unit_price_cents: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)

    order: Mapped[Order] = relationship(back_populates="items")
    product: Mapped[Product | None] = relationship()
