"""Schemas de entrada e saída da API (preços em reais na borda)."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, Field, field_validator


def to_cents(price: float) -> int:
    return int(
        (Decimal(str(price)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )


def to_reais(cents: int) -> float:
    return round(cents / 100, 2)


class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = ""
    price: float = Field(ge=0)
    old_price: float | None = Field(default=None, ge=0)
    is_new: bool = False
    featured: bool = False
    sizes: list[str] = Field(default_factory=list)
    category: str = Field(default="Geral", min_length=1, max_length=80)
    image_url: str = Field(default="", max_length=500)
    stock: int = Field(default=0, ge=0)
    active: bool = True

    @field_validator("name", "category")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("campo obrigatório")
        return value

    @field_validator("image_url")
    @classmethod
    def _strip_image_url(cls, value: str) -> str:
        return value.strip()


class ProductOut(BaseModel):
    id: int
    name: str
    description: str
    price: float
    old_price: float | None
    discount_percent: int
    is_new: bool
    featured: bool
    sizes: list[str]
    category: str
    image_url: str
    stock: int
    active: bool
    available: bool


class SuggestionOut(BaseModel):
    """Sugestão da busca (autocomplete): só o que o dropdown mostra."""

    id: int
    name: str
    category: str
    price: float
    image_url: str


class OrderItemIn(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=999)
    size: str = Field(default="", max_length=20)


class OrderIn(BaseModel):
    customer_name: str = Field(min_length=1, max_length=160)
    customer_phone: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=500)
    coupon_code: str = Field(default="", max_length=40)
    # CEP de destino (com ou sem máscara); vazio = frete fixo antigo.
    # O valor do frete nunca vem do cliente: o servidor recalcula.
    cep: str = Field(default="", max_length=9)
    items: list[OrderItemIn] = Field(min_length=1)

    @field_validator("customer_name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("informe o nome do cliente")
        return value


class OrderItemOut(BaseModel):
    product_id: int | None
    product_name: str
    size: str
    unit_price: float
    quantity: int
    subtotal: float


class OrderOut(BaseModel):
    id: int
    customer_name: str
    customer_phone: str
    notes: str
    status: str
    subtotal: float
    discount: float
    shipping: float
    coupon_code: str
    shipping_cep: str = ""
    shipping_region: str = ""
    shipping_days_min: int = 0
    shipping_days_max: int = 0
    total: float
    items: list[OrderItemOut]
    created_at: datetime


class OrderCreatedOut(OrderOut):
    whatsapp_message: str
    whatsapp_url: str


class StatusIn(BaseModel):
    status: str


class CouponIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)


class CouponOut(BaseModel):
    code: str
    percent: int
    description: str


class ShippingQuoteIn(BaseModel):
    cep: str = Field(min_length=1, max_length=9)
    # Prévia do carrinho para decidir o frete grátis; no pedido o
    # servidor recalcula tudo a partir dos itens.
    subtotal: float = Field(default=0, ge=0)
    coupon_code: str = Field(default="", max_length=40)


class ShippingQuoteOut(BaseModel):
    cep: str
    region: str
    shipping: float
    # Preço da tabela da região, mesmo quando o frete sai grátis:
    # a página usa para recalcular se o carrinho mudar.
    region_shipping: float
    free_shipping: bool
    delivery_days_min: int
    delivery_days_max: int
    free_shipping_min: float
    missing_for_free: float
