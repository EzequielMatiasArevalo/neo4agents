"""Service settings, read once from the environment (docker-compose.yml passes them through)."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    neo4j_uri: str
    neo4j_user: str
    neo4j_password: str
    neo4j_database: str
    embed_model: str
    embed_cache: str
    read_timeout_s: float = 15.0
    write_timeout_s: float = 30.0
    curate_timeout_s: float = 300.0
    max_rows: int = 200
    max_chars: int = 20_000


def load_settings() -> Settings:
    password = os.environ.get("NEO4J_PASSWORD", "")
    if not password:
        raise RuntimeError("NEO4J_PASSWORD is not set")
    return Settings(
        neo4j_uri=os.environ.get("NEO4J_URI", "bolt://neo4j:7687"),
        neo4j_user=os.environ.get("NEO4J_USERNAME", "neo4j"),
        neo4j_password=password,
        neo4j_database=os.environ.get("NEO4J_DATABASE", "neo4j"),
        embed_model=os.environ.get("EMBED_MODEL", "BAAI/bge-small-en-v1.5"),
        embed_cache=os.environ.get("FASTEMBED_CACHE_PATH", "/models"),
    )
