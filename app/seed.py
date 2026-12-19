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

# (nome, descrição, preço, categoria, estoque, foto, preço antigo|None, novo, destaque, tamanhos)
DEMO_PRODUCTS: list[tuple] = [  # ver comentário acima; preços em centavos
    ("Camiseta básica algodão branca", "Algodão penteado, gola redonda. Tamanhos P ao GG.", 4990, "Camisetas", 40, "/static/produtos/camiseta-basica-branca.jpg", None, False, True, "P,M,G,GG"),
    ("Camiseta estampada preta", "Estampa frontal, malha leve. Tamanhos P ao GG.", 5990, "Camisetas", 30, "/static/produtos/camiseta-estampada-preta.jpg", 7990, True, True, "P,M,G,GG"),
    ("Camiseta polo azul-marinho", "Piquet de algodão com gola polo. Tamanhos P ao GG.", 8990, "Camisetas", 18, "/static/produtos/camiseta-polo-azul-marinho.jpg", None, False, False, "P,M,G,GG"),
    ("Calça jeans skinny azul", "Jeans com elastano, cintura alta. Tamanhos 36 ao 46.", 14990, "Calças", 20, "/static/produtos/calca-jeans-skinny-azul.jpg", 18990, False, True, "36,38,40,42,44,46"),
    ("Calça de sarja bege", "Sarja com bolso faca, corte reto. Tamanhos 36 ao 46.", 12990, "Calças", 15, "/static/produtos/calca-sarja-bege.jpg", None, False, False, "36,38,40,42,44,46"),
    ("Calça legging preta", "Malha com elastano, cintura alta. Tamanhos P ao GG.", 6990, "Calças", 25, "/static/produtos/calca-legging-preta.jpg", None, True, False, "P,M,G,GG"),
    ("Vestido floral midi", "Viscose leve, comprimento midi. Tamanhos P ao G.", 13990, "Vestidos", 12, "/static/produtos/vestido-floral-midi.jpg", 17990, True, True, "P,M,G"),
    ("Vestido longo estampado", "Estampa floral, fenda lateral. Tamanhos P ao G.", 16990, "Vestidos", 8, "/static/produtos/vestido-longo-estampado.jpg", None, False, True, "P,M,G"),
    ("Vestido tubinho preto", "Malha encorpada, modelagem justa. Tamanhos P ao G.", 11990, "Vestidos", 10, "/static/produtos/vestido-tubinho-preto.jpg", 14990, False, False, "P,M,G"),
    ("Jaqueta jeans azul", "Jeans tradicional com botões de metal. Tamanhos P ao GG.", 19990, "Casacos", 10, "/static/produtos/jaqueta-jeans-azul.jpg", 24990, False, True, "P,M,G,GG"),
    ("Casaco de moletom com capuz cinza", "Moletom flanelado, bolso canguru. Tamanhos P ao GG.", 11990, "Casacos", 16, "/static/produtos/moletom-capuz-cinza.jpg", None, True, False, "P,M,G,GG"),
    ("Blazer alfaiataria preto", "Alfaiataria com forro, dois botões. Tamanhos P ao G.", 18990, "Casacos", 7, "/static/produtos/blazer-alfaiataria-preto.jpg", None, False, False, "P,M,G"),
    ("Boné aba curva preto", "Aba curva, ajuste traseiro regulável.", 4990, "Acessórios", 30, "/static/produtos/bone-aba-curva-preto.jpg", None, False, False, "Único"),
    ("Cinto de couro marrom", "Couro legítimo, fivela de metal. Tamanhos 90 a 110 cm.", 5990, "Acessórios", 22, "/static/produtos/cinto-couro-marrom.jpg", 7990, False, False, "90,95,100,105,110"),
]


def seed_demo_products(db: Session) -> None:
    if db.scalar(select(Product.id).limit(1)) is not None:
        # Catálogo já existe (ex.: demo no ar): só completa a foto dos
        # produtos de demonstração que ainda estão sem imagem.
        por_nome = {item[0]: item for item in DEMO_PRODUCTS}
        alterou = False
        for produto in db.scalars(select(Product)):
            item = por_nome.get(produto.name)
            if item is None:
                continue
            _, _, _, _, _, foto, preco_antigo, novo, destaque, tamanhos = item
            if not produto.image_url:
                produto.image_url = foto; alterou = True
            # Só completa o que ainda está vazio/padrão: não sobrescreve
            # edição feita depois no painel.
            if not produto.sizes:
                # Primeira vez após a atualização: completa os campos novos.
                # Depois disso o painel manda (não ressuscita selo removido).
                produto.sizes = tamanhos
                if produto.old_price_cents is None:
                    produto.old_price_cents = preco_antigo
                produto.is_new = novo
                produto.featured = destaque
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
            old_price_cents=old_price_cents,
            is_new=is_new,
            featured=featured,
            sizes=sizes,
            stock=stock,
            active=True,
        )
        for (name, description, price_cents, category, stock, image_url,
             old_price_cents, is_new, featured, sizes) in DEMO_PRODUCTS
    )
    db.commit()
