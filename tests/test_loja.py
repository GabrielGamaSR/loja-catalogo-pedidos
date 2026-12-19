"""Testes da loja: catálogo, pedidos, estoque, status e autenticação."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.auth import hash_password
from app.main import create_app

ADMIN_ENV = {
    "ADMIN_USERNAME": "admin",
    "ADMIN_PASSWORD": "senha-de-teste",
    "JWT_SECRET_KEY": "segredo-de-teste",
}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    for key, value in ADMIN_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.setenv("WHATSAPP_NUMBER", "5534999990000")
    app = create_app(f"sqlite:///{tmp_path}/teste.db")
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def auth_headers(client):
    response = client.post(
        "/api/auth/login", json={"username": "admin", "password": "senha-de-teste"}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def primeiro_produto(client, busca="camiseta"):
    produtos = client.get("/api/products", params={"search": busca}).json()
    assert produtos, f"nenhum produto para {busca!r}"
    return produtos[0]


def criar_pedido(client, itens, nome="Maria Silva"):
    return client.post(
        "/api/orders",
        json={"customer_name": nome, "customer_phone": "(34) 98888-7777", "items": itens},
    )


# -- Catálogo público ------------------------------------------------------


def test_health_e_paginas(client):
    assert client.get("/health").json() == {"status": "ok"}
    for rota in ("/", "/demo", "/admin"):
        response = client.get(rota)
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]


def test_catalogo_semeado_com_categorias(client):
    loja = client.get("/api/store").json()
    assert loja["name"] == "Horizonte Modas"
    assert loja["whatsapp_number"] == "5534999990000"
    assert "Camisetas" in loja["categories"]

    produtos = client.get("/api/products").json()
    assert len(produtos) >= 10
    assert all(p["active"] for p in produtos)
    assert all(p["available"] for p in produtos)


def test_busca_sem_acento_e_filtro_categoria(client):
    calcas = client.get("/api/products", params={"search": "calca"}).json()
    assert [p["name"] for p in calcas] == [
        "Calça de sarja bege",
        "Calça jeans skinny azul",
        "Calça legging preta",
    ]

    vestidos = client.get("/api/products", params={"category": "Vestidos"}).json()
    assert vestidos and all(p["category"] == "Vestidos" for p in vestidos)

    nada = client.get("/api/products", params={"search": "xyz-inexistente"}).json()
    assert nada == []


def test_produto_inativo_some_do_catalogo(client, auth_headers):
    produto = primeiro_produto(client)
    response = client.put(
        f"/api/admin/products/{produto['id']}",
        json={**produto, "active": False},
        headers=auth_headers,
    )
    assert response.status_code == 200
    ids = [p["id"] for p in client.get("/api/products").json()]
    assert produto["id"] not in ids
    assert client.get(f"/api/products/{produto['id']}").status_code == 404


# -- Pedidos e estoque -----------------------------------------------------


def test_criar_pedido_baixa_estoque_e_monta_whatsapp(client):
    camiseta = primeiro_produto(client, "camiseta")
    bone = primeiro_produto(client, "bone")
    response = criar_pedido(
        client,
        [
            {"product_id": camiseta["id"], "quantity": 2},
            {"product_id": bone["id"], "quantity": 1},
        ],
    )
    assert response.status_code == 201
    pedido = response.json()
    assert pedido["status"] == "novo"
    # Subtotal abaixo de R$ 199: entra o frete fixo de R$ 19,90.
    assert pedido["subtotal"] == round(2 * camiseta["price"] + bone["price"], 2)
    assert pedido["shipping"] == 19.90
    assert pedido["total"] == round(pedido["subtotal"] + 19.90, 2)
    assert "Frete: R$ 19,90" in pedido["whatsapp_message"]
    assert "Pedido" not in pedido["whatsapp_message"]  # mensagem é do cliente
    assert f"pedido #{pedido['id']}" in pedido["whatsapp_message"]
    assert "2x Camiseta básica algodão branca" in pedido["whatsapp_message"]
    assert pedido["whatsapp_url"].startswith("https://wa.me/5534999990000?text=")

    depois = client.get(f"/api/products/{camiseta['id']}").json()
    assert depois["stock"] == camiseta["stock"] - 2


def test_pedido_produto_repetido_soma_quantidades(client):
    camiseta = primeiro_produto(client)
    response = criar_pedido(
        client,
        [
            {"product_id": camiseta["id"], "quantity": 1},
            {"product_id": camiseta["id"], "quantity": 2},
        ],
    )
    assert response.status_code == 201
    assert response.json()["items"][0]["quantity"] == 3


def test_estoque_insuficiente_recusa_sem_baixar(client):
    vestido = primeiro_produto(client, "vestido longo")
    response = criar_pedido(
        client, [{"product_id": vestido["id"], "quantity": vestido["stock"] + 1}]
    )
    assert response.status_code == 409
    assert "Estoque insuficiente" in response.json()["detail"]
    depois = client.get(f"/api/products/{vestido['id']}").json()
    assert depois["stock"] == vestido["stock"]


def test_pedido_produto_inexistente_404(client):
    response = criar_pedido(client, [{"product_id": 999999, "quantity": 1}])
    assert response.status_code == 404


def test_pedido_invalido_422(client):
    assert criar_pedido(client, []).status_code == 422
    camiseta = primeiro_produto(client)
    assert criar_pedido(client, [{"product_id": camiseta["id"], "quantity": 0}]).status_code == 422
    sem_nome = client.post(
        "/api/orders",
        json={"customer_name": "  ", "items": [{"product_id": camiseta["id"], "quantity": 1}]},
    )
    assert sem_nome.status_code == 422


# -- Gestão de pedidos -----------------------------------------------------


def test_listar_e_ver_pedido(client, auth_headers):
    camiseta = primeiro_produto(client)
    pedido = criar_pedido(client, [{"product_id": camiseta["id"], "quantity": 1}]).json()

    lista = client.get("/api/orders", headers=auth_headers).json()
    assert [p["id"] for p in lista] == [pedido["id"]]

    detalhe = client.get(f"/api/orders/{pedido['id']}", headers=auth_headers)
    assert detalhe.status_code == 200
    assert detalhe.json()["customer_name"] == "Maria Silva"

    filtrada = client.get(
        "/api/orders", params={"status": "entregue"}, headers=auth_headers
    ).json()
    assert filtrada == []
    assert client.get("/api/orders/999999", headers=auth_headers).status_code == 404


def test_fluxo_de_status_ate_entregue(client, auth_headers):
    camiseta = primeiro_produto(client)
    pedido = criar_pedido(client, [{"product_id": camiseta["id"], "quantity": 1}]).json()

    # Pular direto para entregue não pode.
    pulo = client.patch(
        f"/api/orders/{pedido['id']}/status",
        json={"status": "entregue"},
        headers=auth_headers,
    )
    assert pulo.status_code == 409

    for status in ("confirmado", "entregue"):
        response = client.patch(
            f"/api/orders/{pedido['id']}/status",
            json={"status": status},
            headers=auth_headers,
        )
        assert response.status_code == 200
        assert response.json()["status"] == status

    # Entregue é final: não cancela depois.
    tardio = client.patch(
        f"/api/orders/{pedido['id']}/status",
        json={"status": "cancelado"},
        headers=auth_headers,
    )
    assert tardio.status_code == 409


def test_cancelamento_devolve_estoque_uma_vez(client, auth_headers):
    camiseta = primeiro_produto(client)
    pedido = criar_pedido(client, [{"product_id": camiseta["id"], "quantity": 3}]).json()
    assert client.get(f"/api/products/{camiseta['id']}").json()["stock"] == camiseta["stock"] - 3

    cancelado = client.patch(
        f"/api/orders/{pedido['id']}/status",
        json={"status": "cancelado"},
        headers=auth_headers,
    )
    assert cancelado.status_code == 200
    assert client.get(f"/api/products/{camiseta['id']}").json()["stock"] == camiseta["stock"]

    # Repetir o cancelamento não devolve o estoque de novo.
    de_novo = client.patch(
        f"/api/orders/{pedido['id']}/status",
        json={"status": "cancelado"},
        headers=auth_headers,
    )
    assert de_novo.status_code == 200
    assert client.get(f"/api/products/{camiseta['id']}").json()["stock"] == camiseta["stock"]


def test_status_invalido_422(client, auth_headers):
    camiseta = primeiro_produto(client)
    pedido = criar_pedido(client, [{"product_id": camiseta["id"], "quantity": 1}]).json()
    response = client.patch(
        f"/api/orders/{pedido['id']}/status",
        json={"status": "voando"},
        headers=auth_headers,
    )
    assert response.status_code == 422


# -- Gestão de produtos ----------------------------------------------------


def test_crud_produto(client, auth_headers):
    criado = client.post(
        "/api/admin/products",
        json={
            "name": "Camiseta regata verde",
            "description": "Malha leve, tamanhos P ao GG.",
            "price": 39.9,
            "category": "Camisetas",
            "stock": 15,
        },
        headers=auth_headers,
    )
    assert criado.status_code == 201
    produto = criado.json()
    assert produto["price"] == 39.9

    editado = client.put(
        f"/api/admin/products/{produto['id']}",
        json={**produto, "price": 44.9, "stock": 10},
        headers=auth_headers,
    )
    assert editado.json()["price"] == 44.9
    assert editado.json()["stock"] == 10

    assert (
        client.delete(f"/api/admin/products/{produto['id']}", headers=auth_headers).status_code
        == 204
    )
    assert client.get(f"/api/products/{produto['id']}").status_code == 404


def test_excluir_produto_preserva_pedido_antigo(client, auth_headers):
    camiseta = primeiro_produto(client)
    pedido = criar_pedido(client, [{"product_id": camiseta["id"], "quantity": 1}]).json()
    client.delete(f"/api/admin/products/{camiseta['id']}", headers=auth_headers)
    detalhe = client.get(f"/api/orders/{pedido['id']}", headers=auth_headers).json()
    assert detalhe["items"][0]["product_name"] == "Camiseta básica algodão branca"
    assert detalhe["items"][0]["product_id"] is None


# -- Autenticação ----------------------------------------------------------


def test_gestao_sem_token_401(client):
    assert client.get("/api/admin/products").status_code == 401
    assert client.get("/api/orders").status_code == 401
    assert client.get("/api/orders/1").status_code == 401
    assert client.patch("/api/orders/1/status", json={"status": "confirmado"}).status_code == 401
    assert client.post("/api/admin/products", json={"name": "X", "price": 1}).status_code == 401


def test_token_invalido_401_e_senha_errada_401(client):
    falso = {"Authorization": "Bearer token-forjado"}
    assert client.get("/api/orders", headers=falso).status_code == 401
    errado = client.post(
        "/api/auth/login", json={"username": "admin", "password": "errada"}
    )
    assert errado.status_code == 401


def test_login_com_hash(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password("outra-senha"))
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    ok = client.post(
        "/api/auth/login", json={"username": "admin", "password": "outra-senha"}
    )
    assert ok.status_code == 200
    assert ok.json()["token_type"] == "bearer"


def test_sem_configuracao_503(tmp_path, monkeypatch):
    for key in ("ADMIN_USERNAME", "ADMIN_PASSWORD", "ADMIN_PASSWORD_HASH", "JWT_SECRET_KEY"):
        monkeypatch.delenv(key, raising=False)
    app = create_app(f"sqlite:///{tmp_path}/sem-auth.db")
    with TestClient(app) as sem_auth:
        assert (
            sem_auth.post(
                "/api/auth/login", json={"username": "admin", "password": "x"}
            ).status_code
            == 503
        )
        assert sem_auth.get("/api/orders").status_code == 503
        # O catálogo público continua aberto.
        assert sem_auth.get("/api/products").status_code == 200


# -- Fotos dos produtos ------------------------------------------------------


def test_catalogo_semeado_tem_foto_e_arquivo_existe(client):
    produtos = client.get("/api/products").json()
    assert produtos
    for produto in produtos:
        assert produto["image_url"].startswith("/static/produtos/")
        assert produto["image_url"].endswith(".jpg")
        foto = client.get(produto["image_url"])
        assert foto.status_code == 200
        assert foto.headers["content-type"] == "image/jpeg"
    # A página da loja exibe a foto no card e o painel edita a URL.
    assert "image_url" in client.get("/").text
    assert "p-imagem" in client.get("/admin").text


def test_crud_produto_com_foto(client, auth_headers):
    criado = client.post(
        "/api/admin/products",
        json={
            "name": "Camiseta regata azul",
            "price": 39.9,
            "category": "Camisetas",
            "image_url": "  /static/produtos/camiseta-basica-branca.jpg  ",
            "stock": 5,
        },
        headers=auth_headers,
    )
    assert criado.status_code == 201
    produto = criado.json()
    assert produto["image_url"] == "/static/produtos/camiseta-basica-branca.jpg"

    atualizado = client.put(
        f"/api/admin/products/{produto['id']}",
        json={**produto, "image_url": "https://exemplo.com/foto.jpg"},
        headers=auth_headers,
    )
    assert atualizado.status_code == 200
    assert atualizado.json()["image_url"] == "https://exemplo.com/foto.jpg"
    no_catalogo = client.get(f"/api/products/{produto['id']}").json()
    assert no_catalogo["image_url"] == "https://exemplo.com/foto.jpg"

    sem_foto = client.post(
        "/api/admin/products",
        json={"name": "Meia cano alto", "price": 19.9, "stock": 10},
        headers=auth_headers,
    )
    assert sem_foto.status_code == 201
    assert sem_foto.json()["image_url"] == ""


# -- Cupom, frete, tamanhos e destaques ------------------------------------


def test_cupom_valido_e_invalido(client):
    ok = client.post("/api/coupons/validate", json={"code": "bemvindo10"})
    assert ok.status_code == 200
    assert ok.json() == {
        "code": "BEMVINDO10",
        "percent": 10,
        "description": "10% de desconto",
    }
    assert client.post("/api/coupons/validate", json={"code": "XYZ"}).status_code == 422

    camiseta = primeiro_produto(client)
    invalido = client.post(
        "/api/orders",
        json={
            "customer_name": "Maria",
            "coupon_code": "XYZ",
            "items": [{"product_id": camiseta["id"], "quantity": 1}],
        },
    )
    assert invalido.status_code == 422


def test_pedido_com_cupom_e_frete_gratis(client):
    jaqueta = primeiro_produto(client, "jaqueta")  # R$ 199,90
    response = client.post(
        "/api/orders",
        json={
            "customer_name": "Maria",
            "coupon_code": "BEMVINDO10",
            "items": [{"product_id": jaqueta["id"], "quantity": 1, "size": "M"}],
        },
    )
    assert response.status_code == 201
    pedido = response.json()
    assert pedido["subtotal"] == 199.90
    assert pedido["discount"] == 19.99
    # 199,90 - 19,99 = 179,91 < 199: frete cobrado mesmo com cupom.
    assert pedido["shipping"] == 19.90
    assert pedido["total"] == round(199.90 - 19.99 + 19.90, 2)
    assert "Cupom BEMVINDO10: -R$ 19,99" in pedido["whatsapp_message"]
    assert "(tam. M)" in pedido["whatsapp_message"]
    assert pedido["items"][0]["size"] == "M"


def test_frete_gratis_acima_de_199(client):
    jaqueta = primeiro_produto(client, "jaqueta")
    bone = primeiro_produto(client, "bone")
    pedido = criar_pedido(
        client,
        [
            {"product_id": jaqueta["id"], "quantity": 1},
            {"product_id": bone["id"], "quantity": 1},
        ],
    ).json()
    assert pedido["subtotal"] == round(199.90 + 49.90, 2)
    assert pedido["shipping"] == 0
    assert pedido["total"] == pedido["subtotal"]
    assert "Frete: grátis" in pedido["whatsapp_message"]


def test_tamanho_invalido_422_e_mesmo_produto_tamanhos_diferentes(client):
    camiseta = primeiro_produto(client)
    assert camiseta["sizes"] == ["P", "M", "G", "GG"]
    ruim = criar_pedido(
        client, [{"product_id": camiseta["id"], "quantity": 1, "size": "XG"}]
    )
    assert ruim.status_code == 422

    pedido = criar_pedido(
        client,
        [
            {"product_id": camiseta["id"], "quantity": 1, "size": "P"},
            {"product_id": camiseta["id"], "quantity": 2, "size": "M"},
        ],
    ).json()
    assert [(i["size"], i["quantity"]) for i in pedido["items"]] == [("P", 1), ("M", 2)]
    depois = client.get(f"/api/products/{camiseta['id']}").json()
    assert depois["stock"] == camiseta["stock"] - 3


def test_destaques_novo_e_promocao_no_catalogo(client):
    produtos = client.get("/api/products").json()
    destaques = [p for p in produtos if p["featured"]]
    assert len(destaques) >= 4
    assert any(p["is_new"] for p in produtos)
    promo = [p for p in produtos if p["old_price"]]
    assert promo and all(p["discount_percent"] > 0 for p in promo)
    estampada = primeiro_produto(client, "estampada")
    assert estampada["old_price"] == 79.90
    assert estampada["discount_percent"] == 25
    bone = primeiro_produto(client, "bone")
    assert bone["sizes"] == ["Único"]


def test_banners_do_carrossel_servidos(client):
    pagina = client.get("/demo")
    assert pagina.status_code == 200
    for nome in ("banner-verao.jpg", "banner-vestidos.jpg", "banner-jeans.jpg"):
        assert f"/static/banners/{nome}" in pagina.text
        imagem = client.get(f"/static/banners/{nome}")
        assert imagem.status_code == 200
        assert imagem.headers["content-type"].startswith("image/jpeg")
