"""Checagens de qualidade de dados executadas nas tabelas de staging."""

from __future__ import annotations

from dataclasses import dataclass

import duckdb

# nome -> SQL que retorna a QUANTIDADE de violações (0 = ok)
CHECKS: dict[str, str] = {
    "clientes.id único": "SELECT COUNT(*) - COUNT(DISTINCT id) FROM stg_clientes",
    "clientes.email não nulo": "SELECT COUNT(*) FROM stg_clientes WHERE email IS NULL OR email = ''",
    "produtos.id único": "SELECT COUNT(*) - COUNT(DISTINCT id) FROM stg_produtos",
    "pedidos.id único": "SELECT COUNT(*) - COUNT(DISTINCT id) FROM stg_pedidos",
    "itens.id único": "SELECT COUNT(*) - COUNT(DISTINCT id) FROM stg_itens_pedido",
    "pedidos.data_pedido não nula": "SELECT COUNT(*) FROM stg_pedidos WHERE data_pedido IS NULL",
    "produtos.preco > custo": "SELECT COUNT(*) FROM stg_produtos WHERE preco <= custo",
    "pedidos.cliente_id existe": """
        SELECT COUNT(*) FROM stg_pedidos p
        LEFT JOIN stg_clientes c ON c.id = p.cliente_id WHERE c.id IS NULL""",
    "pedidos.status válido": """
        SELECT COUNT(*) FROM stg_pedidos
        WHERE status NOT IN ('entregue', 'enviado', 'processando', 'cancelado')""",
    "itens.pedido_id existe": """
        SELECT COUNT(*) FROM stg_itens_pedido i
        LEFT JOIN stg_pedidos p ON p.id = i.pedido_id WHERE p.id IS NULL""",
    "itens.produto_id existe": """
        SELECT COUNT(*) FROM stg_itens_pedido i
        LEFT JOIN stg_produtos p ON p.id = i.produto_id WHERE p.id IS NULL""",
    "itens.quantidade > 0": "SELECT COUNT(*) FROM stg_itens_pedido WHERE quantidade <= 0",
    "itens.preco_unitario > 0": "SELECT COUNT(*) FROM stg_itens_pedido WHERE preco_unitario <= 0",
}


@dataclass(frozen=True)
class CheckResult:
    name: str
    violations: int

    @property
    def passed(self) -> bool:
        return self.violations == 0


class DataQualityError(RuntimeError):
    def __init__(self, failed: list[CheckResult]):
        detail = ", ".join(f"{r.name} ({r.violations})" for r in failed)
        super().__init__(f"Falha nas checagens de qualidade: {detail}")
        self.failed = failed


def run_checks(con: duckdb.DuckDBPyConnection) -> list[CheckResult]:
    return [CheckResult(name, int(con.execute(sql).fetchone()[0])) for name, sql in CHECKS.items()]
