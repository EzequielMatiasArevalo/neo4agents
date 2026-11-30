"""Settings from the environment and the fixed constants of the data contract."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

# Temporal split, aligned with RelBench rel-hm (docs/ARCHITECTURE.md section 3).
TRAIN_START = date(2019, 9, 7)
TRAIN_END = date(2020, 9, 7)
VAL_END = date(2020, 9, 14)
TEST_END = date(2020, 9, 21)
# First complete Monday-to-Sunday week of the full transaction file.
WEEKLY_START = date(2018, 9, 24)
WEEK = timedelta(days=7)

SOURCE = "hm"

_HEX_PAIR = re.compile(r"[0-9a-f]{2}")


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    schema_file: Path
    sample_hex_max: str
    neo4j_uri: str
    neo4j_username: str
    neo4j_database: str
    neo4j_password: str = field(repr=False)

    @classmethod
    def from_env(cls) -> Settings:
        sample_hex_max = os.environ.get("SAMPLE_HEX_MAX", "0d").lower()
        if not _HEX_PAIR.fullmatch(sample_hex_max):
            raise ValueError("SAMPLE_HEX_MAX must be two lowercase hex characters, e.g. '0d'")
        return cls(
            data_dir=Path(os.environ.get("DATA_DIR", "/data")),
            schema_file=Path(os.environ.get("SCHEMA_FILE", "/schema/schema.cypher")),
            sample_hex_max=sample_hex_max,
            neo4j_uri=os.environ.get("NEO4J_URI", "bolt://neo4j:7687"),
            neo4j_username=os.environ.get("NEO4J_USERNAME", "neo4j"),
            neo4j_database=os.environ.get("NEO4J_DATABASE", "neo4j"),
            neo4j_password=os.environ.get("NEO4J_PASSWORD", ""),
        )

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw" / "hm"

    @property
    def import_dir(self) -> Path:
        return self.data_dir / "import"

    @property
    def holdout_dir(self) -> Path:
        return self.data_dir / "holdout"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "processed" / "duckdb_tmp"

    @property
    def manifest_path(self) -> Path:
        return self.import_dir / "manifest.json"


def dataset_version_id(sample_hex_max: str, max_event_date: date) -> str:
    return f"{SOURCE}-{sample_hex_max}-{max_event_date.isoformat()}"
