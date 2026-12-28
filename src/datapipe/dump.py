"""Dumps versionados do banco de origem: SQL completo + Parquet por tabela + manifesto."""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

LATEST = "LATEST"
MANIFEST = "manifest.json"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _dump_order(name: str) -> tuple[str, int]:
    """Chave cronológica: `<data>_10` vem depois de `<data>_2`."""
    base, _, n = name.partition("_")
    return base, int(n) if n.isdigit() else 0


def _new_dump_dir(dumps_dir: Path, now: datetime) -> Path:
    base = now.strftime("%Y%m%dT%H%M%S")
    # Continua do maior sufixo: um nome liberado pela retenção não pode voltar a ser usado.
    used = [_dump_order(d.name)[1] for d in dumps_dir.glob(f"{base}*")]
    out = dumps_dir / (f"{base}_{max(used) + 1}" if used else base)
    out.mkdir(parents=True)
    return out


def dump(source_db: Path, dumps_dir: Path, keep: int = 5, now: datetime | None = None) -> Path:
    """Gera um novo dump e aplica a política de retenção (mantém os `keep` mais recentes)."""
    if not source_db.exists():
        raise FileNotFoundError(f"Banco de origem não encontrado: {source_db}")

    now = now or datetime.now()
    out = _new_dump_dir(dumps_dir, now)
    manifest: dict = {"created_at": now.isoformat(timespec="seconds"), "source": source_db.name, "tables": {}}

    try:
        con = sqlite3.connect(source_db)
        try:
            sql_file = out / "loja.sql"
            with open(sql_file, "w", encoding="utf-8") as f:
                for line in con.iterdump():
                    f.write(line + "\n")
            manifest["sql_dump"] = {"file": sql_file.name, "sha256": sha256(sql_file)}

            tables = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )]
            for table in tables:
                df = pd.read_sql_query(f'SELECT * FROM "{table}"', con)
                path = out / f"{table}.parquet"
                df.to_parquet(path, index=False)
                manifest["tables"][table] = {"file": path.name, "rows": len(df), "sha256": sha256(path)}
        finally:
            con.close()

        (out / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    except BaseException:
        # Sem manifesto a retenção ignora a pasta, então um dump incompleto ficaria para sempre.
        shutil.rmtree(out, ignore_errors=True)
        raise
    (dumps_dir / LATEST).write_text(out.name, encoding="utf-8")
    log.info("Dump criado em %s (%d tabelas)", out, len(manifest["tables"]))

    _apply_retention(dumps_dir, keep, current=out)
    return out


def _apply_retention(dumps_dir: Path, keep: int, current: Path) -> None:
    dirs = sorted(
        (d for d in dumps_dir.iterdir() if d.is_dir() and (d / MANIFEST).exists()),
        key=lambda d: _dump_order(d.name),
    )
    for old in dirs[:-keep] if keep > 0 else []:
        if old != current:
            shutil.rmtree(old)
            log.info("Retenção: dump antigo removido %s", old.name)


def latest_dump(dumps_dir: Path) -> Path:
    pointer = dumps_dir / LATEST
    if not pointer.exists():
        raise FileNotFoundError(f"Nenhum dump encontrado em {dumps_dir}. Rode `datapipe dump` antes.")
    return dumps_dir / pointer.read_text(encoding="utf-8").strip()


def verify_dump(dump_dir: Path) -> None:
    """Confere os checksums do manifesto; levanta ValueError se algum arquivo foi alterado."""
    manifest = json.loads((dump_dir / MANIFEST).read_text(encoding="utf-8"))
    entries = list(manifest["tables"].values()) + [manifest["sql_dump"]]
    for entry in entries:
        if sha256(dump_dir / entry["file"]) != entry["sha256"]:
            raise ValueError(f"Checksum inválido para {entry['file']} em {dump_dir}")
