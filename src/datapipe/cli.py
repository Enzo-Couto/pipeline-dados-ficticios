"""Linha de comando: datapipe {generate,dump,transform,run,dashboard}."""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
from pathlib import Path

from datapipe.config import ENV_DATA_DIR, Paths
from datapipe.dump import dump, latest_dump
from datapipe.generator import generate
from datapipe.quality import DataQualityError
from datapipe.transform import transform

log = logging.getLogger("datapipe")


def _positive_int(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"esperado um inteiro, recebido {value!r}") from None
    if n < 1:
        raise argparse.ArgumentTypeError(f"deve ser >= 1, recebido {n}")
    return n


def _add_generate_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--clientes", type=_positive_int, default=800)
    p.add_argument("--produtos", type=_positive_int, default=150)
    p.add_argument("--pedidos", type=_positive_int, default=8000)
    p.add_argument("--seed", type=int, default=42, help="semente para dados reprodutíveis")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="datapipe", description=__doc__)
    parser.add_argument("--data-dir", help=f"diretório de dados (padrão: ${ENV_DATA_DIR} ou ./data)")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)

    _add_generate_args(sub.add_parser("generate", help="gera o banco fictício (SQLite)"))

    p_dump = sub.add_parser("dump", help="cria um dump versionado do banco de origem")
    p_dump.add_argument("--keep", type=_positive_int, default=5, help="quantos dumps manter (retenção)")

    p_tr = sub.add_parser("transform", help="ETL do dump para o warehouse DuckDB")
    p_tr.add_argument("--dump", type=Path, help="pasta do dump (padrão: o mais recente)")

    p_run = sub.add_parser("run", help="pipeline completo: generate -> dump -> transform")
    _add_generate_args(p_run)
    p_run.add_argument("--keep", type=_positive_int, default=5, help="quantos dumps manter (retenção)")

    p_dash = sub.add_parser("dashboard", help="abre o dashboard Streamlit")
    p_dash.add_argument("--port", type=_positive_int, default=8501)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    paths = Paths.from_env(args.data_dir)
    try:
        return _dispatch(args, paths)
    except (FileNotFoundError, ValueError, DataQualityError) as exc:
        if args.verbose:
            log.exception("Falha em `%s`", args.cmd)
        else:
            log.error("%s", exc)
        return 1


def _dispatch(args: argparse.Namespace, paths: Paths) -> int:
    if args.cmd in ("generate", "run"):
        generate(paths.source_db, args.clientes, args.produtos, args.pedidos, args.seed)
    if args.cmd in ("dump", "run"):
        dump(paths.source_db, paths.dumps_dir, keep=args.keep)
    if args.cmd in ("transform", "run"):
        dump_dir = getattr(args, "dump", None) or latest_dump(paths.dumps_dir)
        transform(dump_dir, paths.warehouse)
    if args.cmd == "dashboard":
        app = Path(__file__).with_name("dashboard.py")
        env = {**os.environ, ENV_DATA_DIR: str(paths.data_dir)}
        cmd = [sys.executable, "-m", "streamlit", "run", str(app), "--server.port", str(args.port)]
        return subprocess.call(cmd, env=env)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
