"""Neo4j access over bolt:// (transaction metadata and timeouts are ignored over http). Every
transaction carries metadata {writer, tool, agent_id, run_id} so it is visible in SHOW TRANSACTIONS."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import date, datetime, time
from typing import Any, TypeVar

from neo4j import Driver, GraphDatabase, ManagedTransaction, Query, unit_of_work
from neo4j.graph import Node, Path, Relationship
from neo4j.time import Date, DateTime, Duration, Time

from .config import Settings

T = TypeVar("T")
VECTOR_MIN_LEN = 16
HIDDEN_KEYS = frozenset({"embedding", "text_embedding", "fastrp"})

# EXPLAIN warnings are read from the summary; the driver would also log each one.
logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)


class DB:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.database = settings.neo4j_database
        self.driver: Driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
            max_connection_pool_size=50,
            connection_acquisition_timeout=20,
        )

    def close(self) -> None:
        self.driver.close()

    def ping(self) -> bool:
        try:
            self.driver.verify_connectivity()
            return True
        except Exception:  # noqa: BLE001 - health reports any failure as "down"
            return False

    def read(self, cypher: str, params: dict[str, Any] | None = None, *, metadata: dict[str, Any] | None = None,
             timeout: float | None = None) -> list[dict[str, Any]]:
        def work(tx: ManagedTransaction) -> list[dict[str, Any]]:
            return [r.data() for r in tx.run(cypher, params or {})]

        return self.read_tx(work, metadata=metadata, timeout=timeout)

    def write(self, cypher: str, params: dict[str, Any] | None = None, *, metadata: dict[str, Any] | None = None,
              timeout: float | None = None) -> list[dict[str, Any]]:
        def work(tx: ManagedTransaction) -> list[dict[str, Any]]:
            return [r.data() for r in tx.run(cypher, params or {})]

        return self.write_tx(work, metadata=metadata, timeout=timeout)

    def read_tx(self, fn: Callable[[ManagedTransaction], T], *, metadata: dict[str, Any] | None = None,
                timeout: float | None = None) -> T:
        with self.driver.session(database=self.database) as session:
            return session.execute_read(self._uow(fn, metadata, timeout or self.settings.read_timeout_s))

    def write_tx(self, fn: Callable[[ManagedTransaction], T], *, metadata: dict[str, Any] | None = None,
                 timeout: float | None = None) -> T:
        with self.driver.session(database=self.database) as session:
            return session.execute_write(self._uow(fn, metadata, timeout or self.settings.write_timeout_s))

    def autocommit(self, cypher: str, params: dict[str, Any] | None = None, *,
                   metadata: dict[str, Any] | None = None, timeout: float | None = None) -> list[dict[str, Any]]:
        """For `CALL {} IN TRANSACTIONS`, which is only allowed in implicit transactions."""
        query = Query(cypher, metadata=_md(metadata), timeout=timeout or self.settings.curate_timeout_s)
        with self.driver.session(database=self.database) as session:
            return [r.data() for r in session.run(query, params or {})]

    @staticmethod
    def _uow(fn: Callable[[ManagedTransaction], T], metadata: dict[str, Any] | None, timeout: float):
        return unit_of_work(metadata=_md(metadata), timeout=timeout)(fn)


def _md(metadata: dict[str, Any] | None) -> dict[str, Any]:
    return {"writer": "kg-gateway", **(metadata or {})}


def jsonable(value: Any) -> Any:
    """Convert driver values to compact JSON. Embedding-like vectors are never returned."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return round(value, 6) if math.isfinite(value) else None
    if isinstance(value, Node):
        return {"_labels": sorted(value.labels), **jsonable(dict(value))}
    if isinstance(value, Relationship):
        return {"_type": value.type, **jsonable(dict(value))}
    if isinstance(value, Path):
        return {"_path": [jsonable(n) for n in value.nodes], "_types": [r.type for r in value.relationships]}
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items() if k not in HIDDEN_KEYS and not _is_vector(v)}
    if isinstance(value, (list, tuple)):
        if _is_vector(value):
            return f"<vector of {len(value)} floats omitted>"
        return [jsonable(v) for v in value]
    if isinstance(value, (DateTime, Date, Time, datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Duration):
        return str(value)
    return str(value)


def _is_vector(value: Any) -> bool:
    return isinstance(value, (list, tuple)) and len(value) >= VECTOR_MIN_LEN and all(
        isinstance(v, float) for v in value[:VECTOR_MIN_LEN])
