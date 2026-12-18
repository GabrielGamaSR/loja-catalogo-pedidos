"""Loja com catálogo e pedidos pelo WhatsApp.

Catálogo público com busca e filtro por categoria; o cliente monta o
carrinho na página, o pedido é criado na API (validando e baixando o
estoque) e o fechamento abre o WhatsApp da loja com a mensagem do
pedido pronta (link wa.me). A gestão de produtos e pedidos fica no
painel /admin, protegida por JWT. Sem pagamento online: o pagamento é
combinado com a loja, como acontece na venda pelo WhatsApp.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Generator
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session, selectinload

from . import auth
from .database import Base, get_db, make_session_factory
from .models import ORDER_STATUSES, STATUS_TRANSITIONS, Order, OrderItem, Product
from .schemas import (
    LoginIn,
    OrderCreatedOut,
    OrderIn,
    OrderItemOut,
    OrderOut,
    ProductIn,
    ProductOut,
    StatusIn,
    TokenOut,
    to_cents,
    to_reais,
)
from .seed import STORE_NAME, seed_demo_products

STATIC_DIR = Path(__file__).parent / "static"
DEFAULT_WHATSAPP_NUMBER = "5511999999999"  # fictício, só para a demo


def whatsapp_number() -> str:
    digits = re.sub(r"\D", "", os.getenv("WHATSAPP_NUMBER", ""))
    return digits or DEFAULT_WHATSAPP_NUMBER


def format_brl(cents: int) -> str:
    reais, centavos = divmod(cents, 100)
    inteiro = f"{reais:,}".replace(",", ".")
    return f"R$ {inteiro},{centavos:02d}"


def _normalize(text: str) -> str:
    """Minúsculas sem acentos, para a busca achar 'calca' em 'Calça'."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def product_out(product: Product) -> ProductOut:
    return ProductOut(
        id=product.id,
        name=product.name,
        description=product.description,
        price=to_reais(product.price_cents),
        category=product.category,
        image_url=product.image_url or "",
        stock=product.stock,
        active=product.active,
        available=product.active and product.stock > 0,
    )


def order_out(order: Order) -> OrderOut:
    return OrderOut(
        id=order.id,
        customer_name=order.customer_name,
        customer_phone=order.customer_phone,
        notes=order.notes,
        status=order.status,
        total=to_reais(order.total_cents),
        items=[
            OrderItemOut(
                product_id=item.product_id,
                product_name=item.product_name,
                unit_price=to_reais(item.unit_price_cents),
                quantity=item.quantity,
                subtotal=to_reais(item.unit_price_cents * item.quantity),
            )
            for item in order.items
        ],
        created_at=order.created_at,
    )


def order_message(order: Order) -> str:
    lines = [
        f"Olá, {STORE_NAME}! Quero fazer o pedido #{order.id}:",
        "",
    ]
    for item in order.items:
        subtotal = format_brl(item.unit_price_cents * item.quantity)
        lines.append(
            f"• {item.quantity}x {item.product_name} "
            f"({format_brl(item.unit_price_cents)} cada) — {subtotal}"
        )
    lines += ["", f"Total: {format_brl(order.total_cents)}"]
    lines.append(f"Nome: {order.customer_name}")
    if order.customer_phone:
        lines.append(f"Telefone: {order.customer_phone}")
    if order.notes:
        lines.append(f"Observações: {order.notes}")
    return "\n".join(lines)


def create_app(database_url: str | None = None) -> FastAPI:
    session_factory = make_session_factory(database_url)
    engine = session_factory.kw["bind"]
    Base.metadata.create_all(engine)
    # Banco criado antes do campo de foto: adiciona a coluna sem apagar nada.
    colunas = {c["name"] for c in inspect(engine).get_columns("products")}
    if "image_url" not in colunas:
        with engine.begin() as conexao:
            conexao.execute(
                text("ALTER TABLE products ADD COLUMN image_url VARCHAR(500) DEFAULT ''")
            )
    with session_factory() as db:
        seed_demo_products(db)

    app = FastAPI(
        title="Loja com catálogo e pedidos pelo WhatsApp",
        version="0.1.0",
        description=(
            "Catálogo público, carrinho, pedido com baixa de estoque e "
            "fechamento pelo WhatsApp (wa.me). Gestão de produtos e "
            "pedidos protegida por JWT."
        ),
    )

    def db_session() -> Generator[Session, None, None]:
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = db_session

    # Fotos dos produtos e demais arquivos estáticos.
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    # -- Páginas e saúde -------------------------------------------------

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    @app.get("/demo", include_in_schema=False)
    def demo_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "demo.html")

    @app.get("/admin", include_in_schema=False)
    def admin_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "admin.html")

    # -- Catálogo público ------------------------------------------------

    @app.get("/api/store")
    def store_info(db: Session = Depends(get_db)) -> dict:
        categories = db.scalars(
            select(Product.category)
            .where(Product.active.is_(True))
            .distinct()
            .order_by(Product.category)
        ).all()
        return {
            "name": STORE_NAME,
            "whatsapp_number": whatsapp_number(),
            "categories": list(categories),
        }

    @app.get("/api/products", response_model=list[ProductOut])
    def list_products(
        search: str = Query(default=""),
        category: str = Query(default=""),
        db: Session = Depends(get_db),
    ) -> list[ProductOut]:
        products = db.scalars(
            select(Product)
            .where(Product.active.is_(True))
            .order_by(Product.category, Product.name)
        ).all()
        if category:
            products = [p for p in products if _normalize(p.category) == _normalize(category)]
        if search:
            term = _normalize(search)
            products = [
                p
                for p in products
                if term in _normalize(p.name)
                or term in _normalize(p.description)
                or term in _normalize(p.category)
            ]
        return [product_out(p) for p in products]

    @app.get("/api/products/{product_id}", response_model=ProductOut)
    def get_product(product_id: int, db: Session = Depends(get_db)) -> ProductOut:
        product = db.get(Product, product_id)
        if product is None or not product.active:
            raise HTTPException(status_code=404, detail="Produto não encontrado")
        return product_out(product)

    # -- Pedidos ----------------------------------------------------------

    @app.post(
        "/api/orders",
        response_model=OrderCreatedOut,
        status_code=status.HTTP_201_CREATED,
    )
    def create_order(payload: OrderIn, db: Session = Depends(get_db)) -> OrderCreatedOut:
        # O mesmo produto pode vir repetido no carrinho: soma as quantidades
        # antes de validar o estoque.
        quantities: dict[int, int] = {}
        for item in payload.items:
            quantities[item.product_id] = quantities.get(item.product_id, 0) + item.quantity

        order = Order(
            customer_name=payload.customer_name,
            customer_phone=payload.customer_phone.strip(),
            notes=payload.notes.strip(),
            status="novo",
        )
        total_cents = 0
        for product_id, quantity in quantities.items():
            product = db.get(Product, product_id)
            if product is None or not product.active:
                raise HTTPException(
                    status_code=404, detail=f"Produto {product_id} não encontrado"
                )
            if product.stock < quantity:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Estoque insuficiente de {product.name}: "
                        f"{product.stock} disponível(is), {quantity} pedido(s)"
                    ),
                )
            product.stock -= quantity
            total_cents += product.price_cents * quantity
            order.items.append(
                OrderItem(
                    product_id=product.id,
                    product_name=product.name,
                    unit_price_cents=product.price_cents,
                    quantity=quantity,
                )
            )
        order.total_cents = total_cents
        db.add(order)
        db.commit()
        db.refresh(order)

        message = order_message(order)
        base = order_out(order)
        return OrderCreatedOut(
            **base.model_dump(),
            whatsapp_message=message,
            whatsapp_url=f"https://wa.me/{whatsapp_number()}?text={quote(message)}",
        )

    # -- Autenticação -----------------------------------------------------

    @app.post("/api/auth/login", response_model=TokenOut)
    def login(payload: LoginIn) -> TokenOut:
        if not auth.auth_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Autenticação de gestão não configurada. Defina ADMIN_USERNAME, "
                    "ADMIN_PASSWORD_HASH (ou ADMIN_PASSWORD) e JWT_SECRET_KEY."
                ),
            )
        if not auth.check_admin_credentials(payload.username, payload.password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Usuário ou senha inválidos",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return TokenOut(
            access_token=auth.create_access_token(payload.username),
            expires_in=auth.expire_minutes() * 60,
        )

    # -- Gestão de produtos (JWT) ----------------------------------------

    @app.get(
        "/api/admin/products",
        response_model=list[ProductOut],
        dependencies=[Depends(auth.require_admin)],
    )
    def admin_list_products(db: Session = Depends(get_db)) -> list[ProductOut]:
        products = db.scalars(
            select(Product).order_by(Product.category, Product.name)
        ).all()
        return [product_out(p) for p in products]

    @app.post(
        "/api/admin/products",
        response_model=ProductOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(auth.require_admin)],
    )
    def admin_create_product(
        payload: ProductIn, db: Session = Depends(get_db)
    ) -> ProductOut:
        product = Product(
            name=payload.name,
            description=payload.description.strip(),
            price_cents=to_cents(payload.price),
            category=payload.category,
            image_url=payload.image_url,
            stock=payload.stock,
            active=payload.active,
        )
        db.add(product)
        db.commit()
        db.refresh(product)
        return product_out(product)

    @app.put(
        "/api/admin/products/{product_id}",
        response_model=ProductOut,
        dependencies=[Depends(auth.require_admin)],
    )
    def admin_update_product(
        product_id: int, payload: ProductIn, db: Session = Depends(get_db)
    ) -> ProductOut:
        product = db.get(Product, product_id)
        if product is None:
            raise HTTPException(status_code=404, detail="Produto não encontrado")
        product.name = payload.name
        product.description = payload.description.strip()
        product.price_cents = to_cents(payload.price)
        product.category = payload.category
        product.image_url = payload.image_url
        product.stock = payload.stock
        product.active = payload.active
        db.commit()
        db.refresh(product)
        return product_out(product)

    @app.delete(
        "/api/admin/products/{product_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=[Depends(auth.require_admin)],
    )
    def admin_delete_product(product_id: int, db: Session = Depends(get_db)) -> Response:
        product = db.get(Product, product_id)
        if product is None:
            raise HTTPException(status_code=404, detail="Produto não encontrado")
        # Pedidos antigos guardam nome/preço (snapshot); o item só perde o vínculo.
        db.query(OrderItem).filter(OrderItem.product_id == product_id).update(
            {OrderItem.product_id: None}
        )
        db.delete(product)
        db.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # -- Gestão de pedidos (JWT) ------------------------------------------

    @app.get(
        "/api/orders",
        response_model=list[OrderOut],
        dependencies=[Depends(auth.require_admin)],
    )
    def list_orders(
        order_status: str = Query(default="", alias="status"),
        db: Session = Depends(get_db),
    ) -> list[OrderOut]:
        query = (
            select(Order)
            .options(selectinload(Order.items))
            .order_by(Order.id.desc())
        )
        if order_status:
            if order_status not in ORDER_STATUSES:
                raise HTTPException(status_code=422, detail="Status inválido")
            query = query.where(Order.status == order_status)
        return [order_out(order) for order in db.scalars(query).all()]

    @app.get(
        "/api/orders/{order_id}",
        response_model=OrderOut,
        dependencies=[Depends(auth.require_admin)],
    )
    def get_order(order_id: int, db: Session = Depends(get_db)) -> OrderOut:
        order = db.scalar(
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.id == order_id)
        )
        if order is None:
            raise HTTPException(status_code=404, detail="Pedido não encontrado")
        return order_out(order)

    @app.patch(
        "/api/orders/{order_id}/status",
        response_model=OrderOut,
        dependencies=[Depends(auth.require_admin)],
    )
    def update_order_status(
        order_id: int, payload: StatusIn, db: Session = Depends(get_db)
    ) -> OrderOut:
        if payload.status not in ORDER_STATUSES:
            raise HTTPException(status_code=422, detail="Status inválido")
        order = db.scalar(
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.id == order_id)
        )
        if order is None:
            raise HTTPException(status_code=404, detail="Pedido não encontrado")
        if payload.status == order.status:
            return order_out(order)
        if payload.status not in STATUS_TRANSITIONS[order.status]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Pedido {order.status} não pode ir para {payload.status}"
                ),
            )
        if payload.status == "cancelado":
            # Devolve o estoque uma única vez: "cancelado" é estado final,
            # então esta transição não acontece de novo.
            for item in order.items:
                if item.product_id is not None:
                    product = db.get(Product, item.product_id)
                    if product is not None:
                        product.stock += item.quantity
        order.status = payload.status
        db.commit()
        db.refresh(order)
        return order_out(order)

    return app


app = create_app()
