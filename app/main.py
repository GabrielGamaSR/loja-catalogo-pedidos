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
    CouponIn,
    CouponOut,
    LoginIn,
    OrderCreatedOut,
    OrderIn,
    OrderItemOut,
    OrderOut,
    ProductIn,
    ProductOut,
    ShippingQuoteIn,
    ShippingQuoteOut,
    StatusIn,
    SuggestionOut,
    TokenOut,
    to_cents,
    to_reais,
)
from .seed import STORE_NAME, seed_demo_products

STATIC_DIR = Path(__file__).parent / "static"
DEFAULT_WHATSAPP_NUMBER = "5511999999999"  # fictício, só para a demo

# Promoções da loja (validadas no servidor; o front só mostra a prévia).
COUPONS = {"BEMVINDO10": 10}  # código -> % de desconto no subtotal
FREE_SHIPPING_MIN_CENTS = 19900  # frete grátis a partir de R$ 199,00
SHIPPING_CENTS = 1990  # frete fixo de R$ 19,90 quando o CEP não é informado

# Tabela de frete fictícia da demonstração, pela região do CEP (primeiro
# dígito): região, valor em centavos e prazo em dias úteis (mín., máx.).
# Uma loja real trocaria isto pela tabela da transportadora/Correios.
SHIPPING_TABLE: dict[str, tuple[str, int, int, int]] = {
    "0": ("São Paulo (capital e Grande SP)", 1490, 1, 2),
    "1": ("São Paulo (interior)", 1790, 2, 4),
    "2": ("Rio de Janeiro e Espírito Santo", 1990, 2, 4),
    "3": ("Minas Gerais", 1690, 2, 3),
    "4": ("Bahia e Sergipe", 2490, 3, 6),
    "5": ("Pernambuco, Alagoas, Paraíba e Rio Grande do Norte", 2790, 4, 7),
    "6": ("Ceará, Piauí, Maranhão e Norte", 3490, 5, 10),
    "7": ("Centro-Oeste e Rondônia", 2290, 3, 5),
    "8": ("Paraná e Santa Catarina", 2190, 3, 5),
    "9": ("Rio Grande do Sul", 2390, 3, 6),
}


def coupon_percent(code: str) -> int | None:
    return COUPONS.get(code.strip().upper())


def normalize_cep(cep: str) -> str | None:
    """CEP formatado '00000-000' ou None se inválido."""
    digits = re.sub(r"\D", "", cep or "")
    if len(digits) != 8 or len(set(digits)) == 1:
        return None
    return f"{digits[:5]}-{digits[5:]}"


def quote_shipping(cep: str, payable_cents: int) -> dict | None:
    """Cotação de frete para o CEP; None se o CEP for inválido.

    payable_cents é o valor depois do desconto do cupom: a partir de
    R$ 199 o frete sai grátis (R$ 0,00), mantendo região e prazo.
    """
    formatted = normalize_cep(cep)
    if formatted is None:
        return None
    region, cents, days_min, days_max = SHIPPING_TABLE[formatted[0]]
    free = payable_cents >= FREE_SHIPPING_MIN_CENTS
    return {
        "cep": formatted,
        "region": region,
        "shipping_cents": 0 if free else cents,
        "region_shipping_cents": cents,
        "free_shipping": free,
        "delivery_days_min": days_min,
        "delivery_days_max": days_max,
        "missing_for_free_cents": max(0, FREE_SHIPPING_MIN_CENTS - payable_cents),
    }


def price_order(
    subtotal_cents: int, code: str, cep: str = ""
) -> tuple[int, int, int, dict | None]:
    """(desconto, frete, total, cotação) em centavos.

    Com CEP, o frete vem da tabela por região; sem CEP, vale o frete
    fixo antigo. Frete grátis vale pelo valor depois do desconto.
    Levanta ValueError se o CEP informado for inválido.
    """
    percent = coupon_percent(code) or 0
    discount = round(subtotal_cents * percent / 100)
    payable = subtotal_cents - discount
    quote = None
    if cep.strip():
        quote = quote_shipping(cep, payable)
        if quote is None:
            raise ValueError("CEP inválido")
        shipping = quote["shipping_cents"]
    else:
        shipping = 0 if payable >= FREE_SHIPPING_MIN_CENTS else SHIPPING_CENTS
    return discount, shipping, payable + shipping, quote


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
        old_price=to_reais(product.old_price_cents) if product.old_price_cents else None,
        discount_percent=(
            round(100 * (1 - product.price_cents / product.old_price_cents))
            if product.old_price_cents and product.old_price_cents > product.price_cents
            else 0
        ),
        is_new=bool(product.is_new),
        featured=bool(product.featured),
        sizes=[t for t in (product.sizes or "").split(",") if t],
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
        # Pedidos antigos (antes de cupom/frete) só têm o total.
        subtotal=to_reais(order.subtotal_cents or order.total_cents),
        discount=to_reais(order.discount_cents or 0),
        shipping=to_reais(order.shipping_cents or 0),
        coupon_code=order.coupon_code or "",
        shipping_cep=order.shipping_cep or "",
        shipping_region=order.shipping_region or "",
        shipping_days_min=order.shipping_days_min or 0,
        shipping_days_max=order.shipping_days_max or 0,
        total=to_reais(order.total_cents),
        items=[
            OrderItemOut(
                product_id=item.product_id,
                product_name=item.product_name,
                size=item.size or "",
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
        tamanho = f" (tam. {item.size})" if item.size else ""
        lines.append(
            f"• {item.quantity}x {item.product_name}{tamanho} "
            f"({format_brl(item.unit_price_cents)} cada) — {subtotal}"
        )
    lines.append("")
    if order.subtotal_cents:
        lines.append(f"Subtotal: {format_brl(order.subtotal_cents)}")
        if order.discount_cents:
            lines.append(
                f"Cupom {order.coupon_code}: -{format_brl(order.discount_cents)}"
            )
        frete = "grátis" if not order.shipping_cents else format_brl(order.shipping_cents)
        if order.shipping_cep:
            prazo = (
                f"{order.shipping_days_min} dia útil"
                if order.shipping_days_min == order.shipping_days_max == 1
                else f"{order.shipping_days_min} a {order.shipping_days_max} dias úteis"
            )
            lines.append(
                f"Frete: {frete} (CEP {order.shipping_cep}, prazo de {prazo})"
            )
        else:
            lines.append(f"Frete: {frete}")
    lines.append(f"Total: {format_brl(order.total_cents)}")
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
    # Bancos criados antes destes campos: adiciona as colunas que faltam
    # sem apagar nada (a demo no ar continua funcionando).
    novas_colunas = {
        "products": {
            "image_url": "VARCHAR(500) DEFAULT ''",
            "old_price_cents": "INTEGER",
            "is_new": "BOOLEAN DEFAULT 0",
            "featured": "BOOLEAN DEFAULT 0",
            "sizes": "VARCHAR(120) DEFAULT ''",
        },
        "orders": {
            "subtotal_cents": "INTEGER DEFAULT 0",
            "discount_cents": "INTEGER DEFAULT 0",
            "shipping_cents": "INTEGER DEFAULT 0",
            "coupon_code": "VARCHAR(40) DEFAULT ''",
            "shipping_cep": "VARCHAR(9) DEFAULT ''",
            "shipping_region": "VARCHAR(80) DEFAULT ''",
            "shipping_days_min": "INTEGER DEFAULT 0",
            "shipping_days_max": "INTEGER DEFAULT 0",
        },
        "order_items": {"size": "VARCHAR(20) DEFAULT ''"},
    }
    inspetor = inspect(engine)
    with engine.begin() as conexao:
        for tabela, colunas_novas in novas_colunas.items():
            existentes = {c["name"] for c in inspetor.get_columns(tabela)}
            for coluna, tipo in colunas_novas.items():
                if coluna not in existentes:
                    conexao.execute(
                        text(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}")
                    )
    with session_factory() as db:
        seed_demo_products(db)

    app = FastAPI(
        title="Loja com catálogo e pedidos pelo WhatsApp",
        version="0.2.0",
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

    @app.get("/produto/{product_id}", include_in_schema=False)
    def product_page(product_id: int, db: Session = Depends(get_db)) -> Response:
        product = db.get(Product, product_id)
        if product is None or not product.active:
            return Response(
                content=(
                    "<!DOCTYPE html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
                    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                    "<title>Produto não encontrado — Horizonte Modas</title></head>"
                    "<body style=\"font-family:system-ui,sans-serif;padding:32px 16px;"
                    "text-align:center\"><h1>Produto não encontrado</h1>"
                    "<p>Essa peça não está mais no catálogo.</p>"
                    "<p><a href=\"/\">Voltar ao catálogo</a></p></body></html>"
                ),
                status_code=404,
                media_type="text/html",
            )
        return FileResponse(STATIC_DIR / "produto.html")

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
            "free_shipping_min": to_reais(FREE_SHIPPING_MIN_CENTS),
            "shipping": to_reais(SHIPPING_CENTS),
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

    @app.get("/api/products/suggestions", response_model=list[SuggestionOut])
    def product_suggestions(
        q: str = Query(default=""),
        limit: int = Query(default=6, ge=1, le=10),
        db: Session = Depends(get_db),
    ) -> list[SuggestionOut]:
        """Autocomplete da busca: produtos ativos que casam com o termo.

        Sem acento e sem caixa ("calca" acha "Calça"). Quem começa com o
        termo (nome ou palavra do nome) vem primeiro; depois quem contém
        o termo no nome, na categoria ou na descrição.
        """
        term = _normalize(q.strip())
        if len(term) < 2:
            return []
        products = db.scalars(
            select(Product)
            .where(Product.active.is_(True))
            .order_by(Product.category, Product.name)
        ).all()

        def rank(product: Product) -> int | None:
            name = _normalize(product.name)
            if name.startswith(term) or any(
                word.startswith(term) for word in name.split()
            ):
                return 0
            if term in name:
                return 1
            if term in _normalize(product.category):
                return 2
            if term in _normalize(product.description):
                return 3
            return None

        ranked = [(rank(p), p) for p in products]
        matches = sorted(
            (pair for pair in ranked if pair[0] is not None),
            key=lambda pair: (pair[0], _normalize(pair[1].name)),
        )
        return [
            SuggestionOut(
                id=p.id,
                name=p.name,
                category=p.category,
                price=to_reais(p.price_cents),
                image_url=p.image_url or "",
            )
            for _, p in matches[:limit]
        ]

    @app.get("/api/products/{product_id}", response_model=ProductOut)
    def get_product(product_id: int, db: Session = Depends(get_db)) -> ProductOut:
        product = db.get(Product, product_id)
        if product is None or not product.active:
            raise HTTPException(status_code=404, detail="Produto não encontrado")
        return product_out(product)

    # -- Cupom ------------------------------------------------------------

    @app.post("/api/coupons/validate", response_model=CouponOut)
    def validate_coupon(payload: CouponIn) -> CouponOut:
        percent = coupon_percent(payload.code)
        if percent is None:
            raise HTTPException(status_code=422, detail="Cupom inválido")
        code = payload.code.strip().upper()
        return CouponOut(
            code=code, percent=percent, description=f"{percent}% de desconto"
        )

    # -- Frete por CEP ------------------------------------------------------

    @app.post("/api/shipping/quote", response_model=ShippingQuoteOut)
    def shipping_quote(payload: ShippingQuoteIn) -> ShippingQuoteOut:
        coupon_code = payload.coupon_code.strip().upper()
        if coupon_code and coupon_percent(coupon_code) is None:
            raise HTTPException(status_code=422, detail="Cupom inválido")
        subtotal_cents = to_cents(payload.subtotal)
        percent = coupon_percent(coupon_code) or 0
        payable = subtotal_cents - round(subtotal_cents * percent / 100)
        quote = quote_shipping(payload.cep, payable)
        if quote is None:
            raise HTTPException(
                status_code=422,
                detail="CEP inválido. Confira os 8 números e tente de novo.",
            )
        return ShippingQuoteOut(
            cep=quote["cep"],
            region=quote["region"],
            shipping=to_reais(quote["shipping_cents"]),
            region_shipping=to_reais(quote["region_shipping_cents"]),
            free_shipping=quote["free_shipping"],
            delivery_days_min=quote["delivery_days_min"],
            delivery_days_max=quote["delivery_days_max"],
            free_shipping_min=to_reais(FREE_SHIPPING_MIN_CENTS),
            missing_for_free=to_reais(quote["missing_for_free_cents"]),
        )

    # -- Pedidos ----------------------------------------------------------

    @app.post(
        "/api/orders",
        response_model=OrderCreatedOut,
        status_code=status.HTTP_201_CREATED,
    )
    def create_order(payload: OrderIn, db: Session = Depends(get_db)) -> OrderCreatedOut:
        coupon_code = payload.coupon_code.strip().upper()
        if coupon_code and coupon_percent(coupon_code) is None:
            raise HTTPException(status_code=422, detail="Cupom inválido")
        # CEP inválido recusa antes de baixar estoque; o valor do frete
        # é sempre recalculado aqui, nunca aceito do cliente.
        if payload.cep.strip() and normalize_cep(payload.cep) is None:
            raise HTTPException(
                status_code=422,
                detail="CEP inválido. Confira os 8 números e tente de novo.",
            )

        # O mesmo produto+tamanho pode vir repetido: soma antes de validar.
        quantities: dict[tuple[int, str], int] = {}
        for item in payload.items:
            key = (item.product_id, item.size.strip())
            quantities[key] = quantities.get(key, 0) + item.quantity
        por_produto: dict[int, int] = {}
        for (product_id, _), quantity in quantities.items():
            por_produto[product_id] = por_produto.get(product_id, 0) + quantity

        order = Order(
            customer_name=payload.customer_name,
            customer_phone=payload.customer_phone.strip(),
            notes=payload.notes.strip(),
            status="novo",
            coupon_code=coupon_code,
        )
        subtotal_cents = 0
        for (product_id, size), quantity in quantities.items():
            product = db.get(Product, product_id)
            if product is None or not product.active:
                raise HTTPException(
                    status_code=404, detail=f"Produto {product_id} não encontrado"
                )
            tamanhos = [t for t in (product.sizes or "").split(",") if t]
            if tamanhos and size and size not in tamanhos:
                raise HTTPException(
                    status_code=422,
                    detail=f"Tamanho {size} indisponível para {product.name}",
                )
            if product.stock < por_produto[product_id]:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Estoque insuficiente de {product.name}: "
                        f"{product.stock} disponível(is), "
                        f"{por_produto[product_id]} pedido(s)"
                    ),
                )
            subtotal_cents += product.price_cents * quantity
            order.items.append(
                OrderItem(
                    product_id=product.id,
                    product_name=product.name,
                    size=size or (tamanhos[0] if len(tamanhos) == 1 else ""),
                    unit_price_cents=product.price_cents,
                    quantity=quantity,
                )
            )
        for product_id, quantity in por_produto.items():
            db.get(Product, product_id).stock -= quantity
        discount, shipping, total, cotacao = price_order(
            subtotal_cents, coupon_code, payload.cep
        )
        order.subtotal_cents = subtotal_cents
        order.discount_cents = discount
        order.shipping_cents = shipping
        order.total_cents = total
        if cotacao is not None:
            order.shipping_cep = cotacao["cep"]
            order.shipping_region = cotacao["region"]
            order.shipping_days_min = cotacao["delivery_days_min"]
            order.shipping_days_max = cotacao["delivery_days_max"]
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
            old_price_cents=to_cents(payload.old_price) if payload.old_price else None,
            is_new=payload.is_new,
            featured=payload.featured,
            sizes=",".join(payload.sizes),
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
        product.old_price_cents = (
            to_cents(payload.old_price) if payload.old_price else None
        )
        product.is_new = payload.is_new
        product.featured = payload.featured
        product.sizes = ",".join(payload.sizes)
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
