"""Settings from the environment and the fixed constants of the data contract (ARCHITECTURE.md s3)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

# Hold-out weeks (aligned with RelBench rel-hm). They live only in parquet until `etl ingest`.
SPLITS: dict[str, tuple[date, date]] = {
    "val": (date(2020, 9, 8), date(2020, 9, 14)),
    "test": (date(2020, 9, 15), date(2020, 9, 21)),
}

# Ceiling for GDS threads on Community.
GDS_CONCURRENCY = 4
# Batch size for CALL {} IN TRANSACTIONS stamping / deletion.
TX_ROWS = 20_000


@dataclass(frozen=True)
class Settings:
    neo4j_uri: str
    neo4j_username: str
    neo4j_database: str
    holdout_dir: Path
    embed_model: str
    model_cache: Path
    neo4j_password: str = field(repr=False)

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            neo4j_uri=os.environ.get("NEO4J_URI", "bolt://neo4j:7687"),
            neo4j_username=os.environ.get("NEO4J_USERNAME", "neo4j"),
            neo4j_database=os.environ.get("NEO4J_DATABASE", "neo4j"),
            holdout_dir=Path(os.environ.get("HOLDOUT_DIR", "/data/holdout")),
            embed_model=os.environ.get("EMBED_MODEL", "BAAI/bge-small-en-v1.5"),
            model_cache=Path(os.environ.get("FASTEMBED_CACHE_PATH", "/models")),
            neo4j_password=os.environ.get("NEO4J_PASSWORD", ""),
        )
