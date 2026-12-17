"""ETL: carrega o dump (Parquet) em staging, valida e monta um modelo estrela no DuckDB."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path

import duckdb

from datapipe.dump import MANIFEST, verify_dump
from datapipe.quality import DataQualityError, run_checks

log = logging.getLogger(__name__)

TABLES = ("clientes", "produtos", "pedidos", "itens_pedido")

MODEL_SQL = """
CREATE TABLE dim_cliente AS
SELECT id AS cliente_id, nome, email, cidade, estado, CAST(data_cadastro AS DATE) AS data_cadastro
FROM stg_clientes;

CREATE TABLE dim_produto AS
SELECT id AS produto_id, nome AS produto, categoria, preco, custo
FROM stg_produtos;

CREATE TABLE fato_vendas AS
SELECT
    i.id                                        AS item_id,
    p.id                                        AS pedido_id,
    CAST(p.data_pedido AS DATE)                 AS data,
    p.cliente_id,
    i.produto_id,
    p.status,
    p.canal,
    i.quantidade,
    i.preco_unitario,
    ROUND(i.quantidade * i.preco_unitario, 2)               AS receita,
    ROUND(i.quantidade * pr.custo, 2)                       AS custo_total,
    ROUND(i.quantidade * (i.preco_unitario - pr.custo), 2)  AS lucro
FROM stg_itens_pedido i
JOIN stg_pedidos  p  ON p.id  = i.pedido_id
JOIN stg_produtos pr ON pr.id = i.produto_id;

CREATE VIEW vw_vendas_validas AS
SELECT f.*, c.estado, c.cidade, pr.produto, pr.categoria
FROM fato_vendas f
JOIN dim_cliente c  USING (cliente_id)
JOIN dim_produto pr USING (produto_id)
WHERE f.status <> 'cancelado';

CREATE VIEW vw_vendas_mensais AS
SELECT DATE_TRUNC('month', data) AS mes,
       COUNT(DISTINCT pedido_id) AS pedidos,
       ROUND(SUM(receita), 2)    AS receita,
       ROUND(SUM(lucro), 2)      AS lucro
FROM vw_vendas_validas
GROUP BY 1 ORDER BY 1;
"""


def _sql_literal(path: Path) -> str:
    return "'" + path.as_posix().replace("'", "''") + "'"


def transform(dump_dir: Path, warehouse: Path) -> dict[str, int]:
    """Constrói o warehouse em um arquivo temporário e só o substitui se tudo der certo."""
    verify_dump(dump_dir)
    warehouse.parent.mkdir(parents=True, exist_ok=True)
    tmp = warehouse.with_name(warehouse.stem + ".tmp.duckdb")
    for leftover in (tmp, Path(str(tmp) + ".wal")):
        leftover.unlink(missing_ok=True)

    con = duckdb.connect(str(tmp))
    try:
        for t in TABLES:
            parquet = _sql_literal(dump_dir / f"{t}.parquet")
            con.execute(f"CREATE TABLE stg_{t} AS SELECT * FROM read_parquet({parquet})")

        results = run_checks(con)
        for r in results:
            log.info("[%s] %s", "OK " if r.passed else "FALHA", r.name)
        failed = [r for r in results if not r.passed]
        if failed:
            raise DataQualityError(failed)

        con.execute(MODEL_SQL)

        dmin, dmax = con.execute("SELECT MIN(data), MAX(data) FROM fato_vendas").fetchone()
        con.execute(f"""
            CREATE TABLE dim_data AS
            SELECT CAST(d AS DATE) AS data, YEAR(d) AS ano, QUARTER(d) AS trimestre,
                   MONTH(d) AS mes, DAYOFWEEK(d) AS dia_semana
            FROM generate_series(TIMESTAMP '{dmin}', TIMESTAMP '{dmax}', INTERVAL 1 DAY) AS t(d)
        """)

        counts = {
            t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("dim_cliente", "dim_produto", "dim_data", "fato_vendas")
        }
        manifest = json.loads((dump_dir / MANIFEST).read_text(encoding="utf-8"))
        con.execute(
            "CREATE TABLE etl_log AS SELECT ? AS executado_em, ? AS dump, ? AS dump_criado_em, ? AS contagens",
            [datetime.now(), dump_dir.name, manifest["created_at"], json.dumps(counts)],
        )
        for t in TABLES:
            con.execute(f"DROP TABLE stg_{t}")
        con.execute("CHECKPOINT")
    except Exception:
        con.close()
        tmp.unlink(missing_ok=True)
        raise
    con.close()

    os.replace(tmp, warehouse)
    log.info("Warehouse atualizado em %s: %s", warehouse, counts)
    return counts
