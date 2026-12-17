"""Caminhos do projeto. Tudo fica sob um diretório de dados configurável."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ENV_DATA_DIR = "DATAPIPE_DATA_DIR"


@dataclass(frozen=True)
class Paths:
    data_dir: Path

    @classmethod
    def from_env(cls, data_dir: str | os.PathLike | None = None) -> Paths:
        raw = data_dir or os.environ.get(ENV_DATA_DIR) or "data"
        return cls(Path(raw).resolve())

    @property
    def source_db(self) -> Path:
        """Banco "de produção" fictício (SQLite)."""
        return self.data_dir / "source" / "loja.db"

    @property
    def dumps_dir(self) -> Path:
        return self.data_dir / "dumps"

    @property
    def warehouse(self) -> Path:
        """Data warehouse analítico (DuckDB)."""
        return self.data_dir / "warehouse" / "dw.duckdb"
