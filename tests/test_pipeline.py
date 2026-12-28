import json

import duckdb
import pytest

from datapipe.cli import main
from datapipe.config import Paths
from datapipe.dump import dump, latest_dump, verify_dump
from datapipe.generator import generate
from datapipe.quality import DataQualityError
from datapipe.transform import transform


@pytest.fixture
def paths(tmp_path):
    return Paths(tmp_path / "data")


def test_generate_is_reproducible(paths, tmp_path):
    a = generate(paths.source_db, 50, 20, 200, seed=7)
    other = tmp_path / "outro.db"
    b = generate(other, 50, 20, 200, seed=7)
    assert a == b
    assert paths.source_db.read_bytes() == other.read_bytes()


def test_dump_writes_manifest_and_retention(paths):
    generate(paths.source_db, 30, 10, 100)
    dirs = [dump(paths.source_db, paths.dumps_dir, keep=2) for _ in range(3)]
    assert latest_dump(paths.dumps_dir) == dirs[-1]
    assert not dirs[0].exists()  # retenção removeu o mais antigo
    manifest = json.loads((dirs[-1] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["tables"]["clientes"]["rows"] == 30
    verify_dump(dirs[-1])


def test_retention_keeps_newest_dumps_of_the_same_second(paths):
    from datetime import datetime

    generate(paths.source_db, 5, 5, 5)
    agora = datetime(2026, 1, 1)
    dirs = [dump(paths.source_db, paths.dumps_dir, keep=2, now=agora) for _ in range(13)]
    assert {d for d in paths.dumps_dir.iterdir() if d.is_dir()} == set(dirs[-2:])
    assert latest_dump(paths.dumps_dir) == dirs[-1]


def test_failed_dump_leaves_no_partial_dir(paths, monkeypatch):
    import pandas as pd

    generate(paths.source_db, 30, 10, 100)
    bom = dump(paths.source_db, paths.dumps_dir)

    def disco_cheio(*args, **kwargs):
        raise OSError("disco cheio")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", disco_cheio)
    with pytest.raises(OSError, match="disco cheio"):
        dump(paths.source_db, paths.dumps_dir)
    assert [d for d in paths.dumps_dir.iterdir() if d.is_dir()] == [bom]
    assert latest_dump(paths.dumps_dir) == bom


def test_verify_detects_tampering(paths):
    generate(paths.source_db, 30, 10, 100)
    d = dump(paths.source_db, paths.dumps_dir)
    (d / "loja.sql").write_text("adulterado", encoding="utf-8")
    with pytest.raises(ValueError):
        verify_dump(d)


def test_transform_builds_star_schema(paths):
    generate(paths.source_db, 60, 25, 300)
    counts = transform(dump(paths.source_db, paths.dumps_dir), paths.warehouse)
    assert counts["dim_cliente"] == 60
    with duckdb.connect(str(paths.warehouse), read_only=True) as con:
        receita = con.execute("SELECT SUM(receita) FROM vw_vendas_validas").fetchone()[0]
        canc = con.execute("SELECT COUNT(*) FROM vw_vendas_validas WHERE status='cancelado'").fetchone()[0]
    assert receita > 0
    assert canc == 0


def test_quality_failure_keeps_previous_warehouse(paths):
    import sqlite3

    generate(paths.source_db, 40, 15, 150)
    transform(dump(paths.source_db, paths.dumps_dir), paths.warehouse)
    before = paths.warehouse.read_bytes()

    with sqlite3.connect(paths.source_db) as con:
        con.execute("UPDATE itens_pedido SET quantidade = -1 WHERE id = 1")
    con.close()
    with pytest.raises(DataQualityError):
        transform(dump(paths.source_db, paths.dumps_dir), paths.warehouse)
    assert paths.warehouse.read_bytes() == before


def test_cli_run(paths):
    rc = main(["--data-dir", str(paths.data_dir), "run", "--clientes", "40", "--produtos", "15", "--pedidos", "150"])
    assert rc == 0
    assert paths.warehouse.exists()


def test_cli_transform_without_dump_fails_cleanly(paths, caplog):
    rc = main(["--data-dir", str(paths.data_dir), "transform"])
    assert rc == 1
    assert "Nenhum dump encontrado" in caplog.text


@pytest.mark.parametrize("argv", [["dump", "--keep", "0"], ["generate", "--pedidos", "-5"], ["run", "--clientes", "x"]])
def test_cli_rejects_invalid_numbers(argv, paths):
    with pytest.raises(SystemExit) as exc:
        main(["--data-dir", str(paths.data_dir), *argv])
    assert exc.value.code == 2


def test_quality_detects_duplicate_ids(paths):
    from datapipe.quality import run_checks

    generate(paths.source_db, 40, 15, 150)
    d = dump(paths.source_db, paths.dumps_dir)
    with duckdb.connect() as con:
        for t in ("clientes", "produtos", "pedidos", "itens_pedido"):
            parquet = (d / f"{t}.parquet").as_posix()
            con.execute(f"CREATE TABLE stg_{t} AS SELECT * FROM read_parquet('{parquet}')")
        assert all(r.passed for r in run_checks(con))

        con.execute("INSERT INTO stg_produtos SELECT * FROM stg_produtos WHERE id = 1")
        con.execute("INSERT INTO stg_pedidos SELECT * FROM stg_pedidos WHERE id = 1")
        failed = {r.name for r in run_checks(con) if not r.passed}
    assert failed == {"produtos.id único", "pedidos.id único"}


def test_orders_do_not_pile_up_on_signup_date(paths):
    import sqlite3

    generate(paths.source_db, seed=42)
    with sqlite3.connect(paths.source_db) as con:
        antes, no_cadastro, total = con.execute("""
            SELECT SUM(p.data_pedido < c.data_cadastro), SUM(p.data_pedido = c.data_cadastro), COUNT(*)
            FROM pedidos p JOIN clientes c ON c.id = p.cliente_id""").fetchone()
    con.close()
    assert antes == 0
    assert no_cadastro / total < 0.02  # antes da correção eram ~20%


def test_dashboard_picks_up_new_etl(paths, monkeypatch):
    from importlib.util import find_spec

    from streamlit.testing.v1 import AppTest

    from datapipe.config import ENV_DATA_DIR

    monkeypatch.setenv(ENV_DATA_DIR, str(paths.data_dir))
    generate(paths.source_db, 40, 15, 150)
    transform(dump(paths.source_db, paths.dumps_dir), paths.warehouse)

    app = AppTest.from_file(find_spec("datapipe.dashboard").origin, default_timeout=60).run()
    assert not app.exception
    pedidos_antes = app.metric[3].value

    generate(paths.source_db, 40, 15, 300)
    transform(dump(paths.source_db, paths.dumps_dir), paths.warehouse)
    app.run()
    assert app.metric[3].value != pedidos_antes
