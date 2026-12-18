"""Catálogo de demonstração: Horizonte Modas (loja de roupas fictícia).

A semeadura só acontece com a tabela de produtos vazia, para a demo
funcionar de cara sem sobrescrever o catálogo real da loja depois.
Preços em centavos.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Product

STORE_NAME = "Horizonte Modas"

# (nome, descrição, preço em centavos, categoria, estoque, foto)
DEMO_PRODUCTS: list[tuple[str, str, int, str, int, str]] = [
    ("Camiseta básica algodão branca", "Algodão penteado, gola redonda. Tamanhos P ao GG.", 4990, "Camisetas", 40, "/static/produtos/camiseta-basica-branca.jpg"),
    ("Camiseta estampada preta", "Estampa frontal, malha leve. Tamanhos P ao GG.", 5990, "Camisetas", 30, "/static/produtos/camiseta-estampada-preta.jpg"),
    ("Camiseta polo azul-marinho", "Piquet de algodão com gola polo. Tamanhos P ao GG.", 8990, "Camisetas", 18, "/static/produtos/camiseta-polo-azul-marinho.jpg"),
    ("Calça jeans skinny azul", "Jeans com elastano, cintura alta. Tamanhos 36 ao 46.", 14990, "Calças", 20, "/static/produtos/calca-jeans-skinny-azul.jpg"),
    ("Calça de sarja bege", "Sarja com bolso faca, corte reto. Tamanhos 36 ao 46.", 12990, "Calças", 15, "/static/produtos/calca-sarja-bege.jpg"),
    ("Calça legging preta", "Malha com elastano, cintura alta. Tamanhos P ao GG.", 6990, "Calças", 25, "/static/produtos/calca-legging-preta.jpg"),
    ("Vestido floral midi", "Viscose leve, comprimento midi. Tamanhos P ao G.", 13990, "Vestidos", 12, "/static/produtos/vestido-floral-midi.jpg"),
    ("Vestido longo estampado", "Estampa floral, fenda lateral. Tamanhos P ao G.", 16990, "Vestidos", 8, "/static/produtos/vestido-longo-estampado.jpg"),
    ("Vestido tubinho preto", "Malha encorpada, modelagem justa. Tamanhos P ao G.", 11990, "Vestidos", 10, "/static/produtos/vestido-tubinho-preto.jpg"),
    ("Jaqueta jeans azul", "Jeans tradicional com botões de metal. Tamanhos P ao GG.", 19990, "Casacos", 10, "/static/produtos/jaqueta-jeans-azul.jpg"),
    ("Casaco de moletom com capuz cinza", "Moletom flanelado, bolso canguru. Tamanhos P ao GG.", 11990, "Casacos", 16, "/static/produtos/moletom-capuz-cinza.jpg"),
    ("Blazer alfaiataria preto", "Alfaiataria com forro, dois botões. Tamanhos P ao G.", 18990, "Casacos", 7, "/static/produtos/blazer-alfaiataria-preto.jpg"),
    ("Boné aba curva preto", "Aba curva, ajuste traseiro regulável.", 4990, "Acessórios", 30, "/static/produtos/bone-aba-curva-preto.jpg"),
    ("Cinto de couro marrom", "Couro legítimo, fivela de metal. Tamanhos 90 a 110 cm.", 5990, "Acessórios", 22, "/static/produtos/cinto-couro-marrom.jpg"),
]


def seed_demo_products(db: Session) -> None:
    if db.scalar(select(Product.id).limit(1)) is not None:
        # Catálogo já existe (ex.: demo no ar): só completa a foto dos
        # produtos de demonstração que ainda estão sem imagem.
        fotos = {nome: foto for nome, *_, foto in DEMO_PRODUCTS}
        alterou = False
        for produto in db.scalars(select(Product).where(Product.image_url == "")):
            if produto.name in fotos:
                produto.image_url = fotos[produto.name]
                alterou = True
        if alterou:
            db.commit()
        return
    db.add_all(
        Product(
            name=name,
            description=description,
            price_cents=price_cents,
            category=category,
            image_url=image_url,
            stock=stock,
            active=True,
        )
        for name, description, price_cents, category, stock, image_url in DEMO_PRODUCTS
    )
    db.commit()
