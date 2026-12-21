---
title: Loja com catálogo e pedidos pelo WhatsApp
emoji: 👕
colorFrom: green
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
---

# Loja com catálogo e pedidos pelo WhatsApp

Loja virtual simples para pequenos negócios que vendem pelo WhatsApp: o
cliente vê o **catálogo**, monta o **carrinho** na página e fecha o pedido
abrindo o **WhatsApp da loja com a mensagem pronta** (link `wa.me`). O
pedido também fica registrado no sistema, com **baixa de estoque**, para a
loja acompanhar no painel.

Vem com uma loja de roupas de demonstração (Horizonte Modas, fictícia) e
peças de exemplo, para funcionar de cara. Sem pagamento online: o
pagamento é combinado com a loja na conversa, como acontece hoje na venda
pelo WhatsApp.

![Catálogo da Horizonte Modas com fotos e preços](docs/screenshots/catalogo-v2.jpg)

| Página do produto | Modo escuro | Carrinho montado |
| --- | --- | --- |
| ![Página do produto com tamanhos e preço](docs/screenshots/produto.jpg) | ![Catálogo em modo escuro](docs/screenshots/catalogo-escuro.jpg) | ![Carrinho com dois itens e total](docs/screenshots/carrinho.jpg) |

## O que funciona hoje

- **Catálogo público** com foto de cada peça, busca (sem acento: "calca" acha
  "Calça") com **sugestões ao digitar** (foto, nome, categoria e preço, com
  navegação por teclado) e filtro por categoria; produto inativo ou esgotado
  não pode ser pedido.
- **Página da loja** em `/` e `/demo`: vitrine responsiva em português com
  **carrossel de banners** no topo (3 campanhas passando sozinhas a cada 5s,
  com setas, bolinhas, pausa no hover/toque e swipe no celular), selos de
  frete/cupom, seção **Em destaque**, selo "novo", preço antigo
  riscado com % de desconto e animações suaves (cards entrando em cascata,
  hover com elevação/zoom, item voando para o contador do carrinho; tudo
  respeitando `prefers-reduced-motion`). Clicar numa peça abre a **página do
  produto** (`/produto/{id}`) com foto grande, descrição, tamanhos
  (P/M/G…, acessório é tamanho único), quantidade, estoque e produtos
  relacionados; o carrinho separa o mesmo produto por tamanho e **persiste
  no navegador** (carrinho e cupom sobrevivem à troca de página e ao
  recarregar). A vitrine tem ainda **modo escuro** (segue a preferência do
  sistema e guarda a escolha do visitante), **skeleton loading** enquanto o
  catálogo carrega, seção de **avaliações fictícias** de demonstração e
  **rodapé de confiança** (troca, pagamento, entrega e atendimento).
- **Cupom e frete validados no servidor**: cupom `BEMVINDO10` dá 10% no
  subtotal. O carrinho tem **calculadora de frete por CEP**: campo com
  máscara e botão "Calcular frete" cotam no servidor (`POST
  /api/shipping/quote`) por uma tabela fictícia de região (primeiro dígito
  do CEP, de R$ 14,90 em SP capital a R$ 34,90 no Norte) com **prazo em
  dias úteis**; **grátis a partir de R$ 199** depois do desconto, com selo
  no carrinho. Mudou o carrinho ou o cupom, o frete recalcula. Sem CEP,
  vale o frete fixo de R$ 19,90. O pedido recalcula o frete no servidor
  (o cliente nunca manda o valor) e guarda CEP, região e prazo, que vão
  também na mensagem do WhatsApp e no painel.
- **Pedidos com estoque de verdade**: criar o pedido valida o estoque de
  cada item (produto repetido no carrinho soma as quantidades), recusa com
  `409` se faltar e baixa o estoque na hora. Preços são guardados em
  centavos e o item do pedido guarda nome/preço da época da venda.
- **Fluxo de status**: `novo → confirmado → entregue`, com cancelamento a
  partir de `novo` ou `confirmado` **devolvendo o estoque** (uma única vez;
  `entregue` e `cancelado` são estados finais).
- **Painel web de gestão em `/admin`**: login da equipe, cadastro/edição/
  exclusão de produtos (preço, categoria, foto, estoque, ativo) e lista de
  pedidos com filtro por status e botões de avançar/cancelar. A foto é uma
  URL editável: caminho local (`/static/produtos/…`) ou endereço externo.
- **Gestão protegida por JWT**: produtos e pedidos da gestão só com token
  de administrador (login em `POST /api/auth/login`). Sem as variáveis de
  administrador configuradas, a gestão responde `503` — nasce fechada,
  nunca aberta por acidente. Catálogo e criação de pedido são públicos.

## Como rodar

Requer Python 3.12.

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

- Loja: http://localhost:8000/ (ou `/demo`)
- Painel: http://localhost:8000/admin
- Documentação da API: http://localhost:8000/docs

Para o painel funcionar, defina as variáveis de administrador (abaixo)
antes de subir o servidor. Sem elas, a loja e os pedidos funcionam, mas o
login responde `503`.

Testes (37 testes automatizados cobrindo catálogo, sugestões, página do
produto, pedidos, estoque, cupom, frete, status e autenticação):

```bash
python -m pytest -v
```

## Variáveis de ambiente

Veja `.env.example`. Resumo:

| Variável | Para quê |
| --- | --- |
| `DATABASE_URL` | Banco de dados. Padrão: SQLite local (`sqlite:///./app.db`); em produção, PostgreSQL. |
| `WHATSAPP_NUMBER` | Número da loja que recebe os pedidos, só dígitos com DDI e DDD (ex.: `5534999990000`). Padrão fictício `5511999999999`, só para a demo. |
| `ADMIN_USERNAME` | Usuário do painel de gestão. |
| `ADMIN_PASSWORD_HASH` | Hash PBKDF2 da senha do painel (forma recomendada). |
| `ADMIN_PASSWORD` | Alternativa simples ao hash (senha em texto na variável). |
| `JWT_SECRET_KEY` | Segredo que assina os tokens do painel. |
| `JWT_EXPIRE_MINUTES` | Validade do token (padrão: 720 = 12 horas). |

Gerar o hash da senha e o segredo:

```bash
python -c "from app.auth import hash_password; print(hash_password('sua-senha'))"
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Nenhum segredo fica no código: senha e segredo só existem nas variáveis de
ambiente do servidor.

## Endpoints

Públicos:

| Método e rota | O que faz |
| --- | --- |
| `GET /health` | Saúde do serviço. |
| `GET /` e `GET /demo` | Página da loja. |
| `GET /produto/{id}` | Página do produto (foto grande, tamanhos, relacionados); produto inexistente ou inativo responde `404`. |
| `GET /admin` | Painel de gestão (login na própria página). |
| `GET /api/store` | Nome da loja, número de WhatsApp e categorias. |
| `GET /api/products?search=&category=` | Catálogo (só produtos ativos). |
| `GET /api/products/suggestions?q=&limit=` | Sugestões para a busca (sem acento/caixa, só ativos; termo com menos de 2 letras devolve lista vazia). |
| `GET /api/products/{id}` | Um produto do catálogo. |
| `POST /api/coupons/validate` | Valida um cupom e devolve o % de desconto. |
| `POST /api/shipping/quote` | Cota o frete pelo CEP (`cep`, `subtotal`, `coupon_code`): região, valor, prazo em dias úteis e quanto falta para frete grátis. CEP inválido responde `422`. |
| `POST /api/orders` | Cria o pedido (aceita `coupon_code`, `cep` e `size` por item; o frete é recalculado no servidor), baixa o estoque e devolve a mensagem e o link `wa.me` prontos. |

Gestão (exigem `Authorization: Bearer <token>`):

| Método e rota | O que faz |
| --- | --- |
| `POST /api/auth/login` | Login do administrador, devolve o JWT. |
| `GET /api/admin/products` | Todos os produtos, inclusive inativos. |
| `POST /api/admin/products` | Cadastra produto. |
| `PUT /api/admin/products/{id}` | Edita produto. |
| `DELETE /api/admin/products/{id}` | Exclui produto (pedidos antigos mantêm nome/preço). |
| `GET /api/orders?status=` | Lista pedidos, do mais novo para o mais antigo. |
| `GET /api/orders/{id}` | Detalhe de um pedido. |
| `PATCH /api/orders/{id}/status` | Avança ou cancela o pedido (cancelar devolve o estoque). |

Exemplo de pedido:

```bash
curl -X POST http://localhost:8000/api/orders \
  -H "Content-Type: application/json" \
  -d '{"customer_name": "Maria Silva", "coupon_code": "BEMVINDO10",
       "items": [{"product_id": 1, "quantity": 2, "size": "M"}]}'
```

## Estrutura

```
app/
  main.py       # API, catálogo, pedidos e páginas
  models.py     # produtos, pedidos e itens (preços em centavos)
  schemas.py    # entrada/saída da API (preços em reais)
  auth.py       # login JWT do painel
  seed.py       # loja fictícia e produtos de demonstração
  database.py   # SQLite por padrão, PostgreSQL via DATABASE_URL
  static/
    demo.html   # página da loja com carrinho
    produto.html  # página do produto
    admin.html  # painel de gestão
    produtos/   # fotos das peças da demonstração
    banners/    # banners do carrossel da vitrine
tests/
  test_loja.py  # catálogo, pedidos, estoque, status e autenticação
```

## Deploy

O `Dockerfile` sobe o app na porta `7860` (ou `$PORT`), com SQLite em
`/tmp` para demonstração. O `render.yaml` descreve o serviço web + banco
PostgreSQL no Render; as variáveis de administrador e o número de
WhatsApp são cadastrados no painel do provedor, nunca no repositório. Em
plano gratuito, a primeira visita pode demorar alguns segundos (cold
start) e o banco gratuito pode expirar — para uso real, use PostgreSQL
permanente.

## Limitações honestas

- **Sem pagamento online** (Pix/cartão): pagamento é combinado na conversa
  do WhatsApp, que é o fluxo que a loja pequena já usa. O frete por CEP
  usa uma **tabela fictícia por região** (demonstração) — uma loja real
  ligaria a tabela da transportadora ou dos Correios. Integrar um meio de
  pagamento é o passo seguinte natural.
- **O pedido nasce antes da conversa**: se o cliente fechar o WhatsApp
  sem enviar a mensagem, o pedido fica registrado como `novo` e o estoque
  baixado até a loja cancelar no painel. É o preço de garantir o estoque;
  a loja confirma cada pedido na conversa.
- **Sem conta de cliente**: o pedido guarda nome e telefone informados no
  fechamento; não há login, histórico do cliente nem acompanhamento
  público do pedido.
- **Fotos de produto** não são gerenciadas: o catálogo é texto, preço e
  estoque. Dá para adicionar imagem por URL depois.
- **Um único administrador** (a equipe da loja), sem papéis/permissões
  separados e sem recuperação de senha — trocou a variável, trocou a
  senha.
- A busca do catálogo é simples (trecho do nome/descrição/categoria, sem
  acentos), suficiente para catálogo pequeno; loja grande pediria busca
  indexada no banco.

## Licença

MIT — veja `LICENSE`.
