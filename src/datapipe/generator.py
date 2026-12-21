"""Gera um banco de dados transacional fictício (e-commerce) em SQLite."""

from __future__ import annotations

import bisect
import logging
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from faker import Faker

log = logging.getLogger(__name__)

SCHEMA = """
DROP TABLE IF EXISTS itens_pedido;
DROP TABLE IF EXISTS pedidos;
DROP TABLE IF EXISTS produtos;
DROP TABLE IF EXISTS clientes;

CREATE TABLE clientes (
    id            INTEGER PRIMARY KEY,
    nome          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    cidade        TEXT NOT NULL,
    estado        TEXT NOT NULL,
    data_cadastro TEXT NOT NULL
);

CREATE TABLE produtos (
    id        INTEGER PRIMARY KEY,
    nome      TEXT NOT NULL,
    categoria TEXT NOT NULL,
    preco     REAL NOT NULL,
    custo     REAL NOT NULL
);

CREATE TABLE pedidos (
    id          INTEGER PRIMARY KEY,
    cliente_id  INTEGER NOT NULL REFERENCES clientes(id),
    data_pedido TEXT NOT NULL,
    status      TEXT NOT NULL,
    canal       TEXT NOT NULL
);

CREATE TABLE itens_pedido (
    id             INTEGER PRIMARY KEY,
    pedido_id      INTEGER NOT NULL REFERENCES pedidos(id),
    produto_id     INTEGER NOT NULL REFERENCES produtos(id),
    quantidade     INTEGER NOT NULL,
    preco_unitario REAL NOT NULL
);
"""

# categoria -> (faixa de preço, itens possíveis)
CATALOGO: dict[str, tuple[tuple[int, int], list[str]]] = {
    "Eletrônicos": ((80, 4500), ["Fone", "Smartwatch", "Caixa de Som", "Teclado", "Monitor", "Mouse"]),
    "Livros": ((25, 180), ["Romance", "Guia de Python", "Biografia", "HQ", "Livro de Receitas"]),
    "Casa": ((30, 1200), ["Luminária", "Jogo de Panelas", "Cafeteira", "Tapete", "Organizador"]),
    "Esportes": ((40, 1500), ["Tênis de Corrida", "Bicicleta", "Halter", "Mochila", "Garrafa Térmica"]),
    "Moda": ((35, 600), ["Camiseta", "Jaqueta", "Calça Jeans", "Boné", "Relógio"]),
    "Beleza": ((15, 350), ["Perfume", "Hidratante", "Shampoo", "Kit Maquiagem", "Protetor Solar"]),
}
VARIANTES = ["Pro", "Max", "Lite", "Plus", "Essencial", "Premium", "Eco", "Smart", "Mini", "X"]
STATUS = (["entregue", "enviado", "processando", "cancelado"], [72, 10, 8, 10])
CANAIS = (["site", "app", "marketplace", "loja física"], [40, 30, 20, 10])


def _datas_ponderadas(inicio: date, fim: date) -> tuple[list[date], list[float]]:
    """Dias do período com peso de tendência de crescimento + sazonalidade de fim de ano."""
    total = (fim - inicio).days + 1
    dias = [inicio + timedelta(days=i) for i in range(total)]
    pesos = []
    for i, d in enumerate(dias):
        peso = 1.0 + 0.8 * (i / total)          # crescimento ao longo do tempo
        if d.month in (11, 12):
            peso *= 1.6                          # Black Friday / Natal
        if d.weekday() >= 5:
            peso *= 1.15                         # fins de semana
        pesos.append(peso)
    return dias, pesos


def generate(
    db_path: Path,
    n_clientes: int = 800,
    n_produtos: int = 150,
    n_pedidos: int = 8000,
    seed: int = 42,
    inicio: date = date(2025, 1, 1),
    fim: date = date(2026, 11, 30),
) -> dict[str, int]:
    """Cria (ou recria) o banco fictício e retorna a contagem de linhas por tabela."""
    rng = random.Random(seed)
    fake = Faker("pt_BR")
    fake.seed_instance(seed)

    clientes = []
    for i in range(1, n_clientes + 1):
        cadastro = fake.date_between(start_date=inicio - timedelta(days=730), end_date=fim)
        email = f"{fake.user_name()}{i}@{fake.free_email_domain()}"
        clientes.append((i, fake.name(), email, fake.city(), fake.estado_sigla(), cadastro.isoformat()))

    produtos = []
    categorias = list(CATALOGO)
    for i in range(1, n_produtos + 1):
        cat = rng.choice(categorias)
        (pmin, pmax), itens = CATALOGO[cat]
        preco = round(rng.uniform(pmin, pmax)) - 0.10  # preços "psicológicos": 199,90
        custo = round(preco * rng.uniform(0.45, 0.75), 2)
        nome = f"{rng.choice(itens)} {rng.choice(VARIANTES)} {i:03d}"
        produtos.append((i, nome, cat, round(preco, 2), custo))

    dias, pesos = _datas_ponderadas(inicio, fim)
    datas = rng.choices(dias, weights=pesos, k=n_pedidos)
    datas.sort()

    # Só compra quem já se cadastrou: sorteia entre os clientes com cadastro <= data do pedido.
    por_cadastro = sorted(clientes, key=lambda c: c[5])
    cadastros = [c[5] for c in por_cadastro]

    pedidos, itens_pedido = [], []
    item_id = 1
    for pid, data_pedido in enumerate(datas, start=1):
        aptos = bisect.bisect_right(cadastros, data_pedido.isoformat())
        if aptos:
            cli = por_cadastro[rng.randrange(aptos)]
        else:  # ninguém cadastrado ainda: usa o primeiro cliente, na data do cadastro dele
            cli = por_cadastro[0]
            data_pedido = date.fromisoformat(cli[5])
        status = rng.choices(*STATUS)[0]
        canal = rng.choices(*CANAIS)[0]
        pedidos.append((pid, cli[0], data_pedido.isoformat(), status, canal))

        for prod in rng.sample(produtos, k=rng.choices([1, 2, 3, 4], weights=[50, 30, 15, 5])[0]):
            qtd = rng.choices([1, 2, 3], weights=[75, 20, 5])[0]
            desconto = rng.choice([0, 0, 0, 0.05, 0.10, 0.15])
            itens_pedido.append((item_id, pid, prod[0], qtd, round(prod[3] * (1 - desconto), 2)))
            item_id += 1

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as con:
        con.executescript(SCHEMA)
        con.executemany("INSERT INTO clientes VALUES (?,?,?,?,?,?)", clientes)
        con.executemany("INSERT INTO produtos VALUES (?,?,?,?,?)", produtos)
        con.executemany("INSERT INTO pedidos VALUES (?,?,?,?,?)", pedidos)
        con.executemany("INSERT INTO itens_pedido VALUES (?,?,?,?,?)", itens_pedido)
    con.close()

    counts = {
        "clientes": len(clientes),
        "produtos": len(produtos),
        "pedidos": len(pedidos),
        "itens_pedido": len(itens_pedido),
    }
    log.info("Banco fictício gerado em %s: %s", db_path, counts)
    return counts
