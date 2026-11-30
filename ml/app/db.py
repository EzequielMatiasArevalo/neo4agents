"""Thin Neo4j access layer: managed queries, auto-commit batches and the current DatasetVersion."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from neo4j import Driver, GraphDatabase, Query, Record
from neo4j.time import Date, DateTime

from .config import Settings


class ApiError(Exception):
    """An error that maps to `{ok: false, error}` with the given HTTP status."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class DataVersion:
    id: str
    max_event_date: date


def native(value: Any) -> Any:
    """Neo4j temporal values to Python ones (recursively for lists and maps)."""
    if isinstance(value, Date | DateTime):
        return value.to_native()
    if isinstance(value, list):
        return [native(v) for v in value]
    if isinstance(value, dict):
        return {k: native(v) for k, v in value.items()}
    return value


class Graph:
    def __init__(self, settings: Settings) -> None:
        self.database = settings.neo4j_database
        self.driver: Driver = GraphDatabase.driver(
            settings.neo4j_uri, auth=(settings.neo4j_username, settings.neo4j_password)
        )

    def close(self) -> None:
        self.driver.close()

    def query(self, cypher: str, **params: Any) -> list[dict[str, Any]]:
        """One managed auto-retried transaction; rows as plain dicts with native temporals."""
        records: list[Record] = self.driver.execute_query(
            cypher, params, database_=self.database
        ).records
        return [{k: native(v) for k, v in r.items()} for r in records]

    def run_batched(self, cypher: str, timeout: float | None = None, **params: Any) -> dict[str, int]:
        """Auto-commit run, required for `CALL {} IN TRANSACTIONS`; returns the update counters."""
        with self.driver.session(database=self.database) as session:
            counters = session.run(Query(cypher, timeout=timeout), params).consume().counters
        return {k: v for k, v in vars(counters).items() if isinstance(v, int) and v and not k.startswith("_")}

    def ping(self) -> bool:
        try:
            self.driver.verify_connectivity()
            return True
        except Exception:  # noqa: BLE001 - health reports the failure, it does not raise
            return False

    def data_version(self) -> DataVersion:
        rows = self.query(
            "MATCH (v:DatasetVersion {is_current: true}) "
            "RETURN v.id AS id, v.max_event_date AS max_event_date ORDER BY v.max_event_date DESC LIMIT 1"
        )
        if not rows:
            raise ApiError(409, "the graph has no current DatasetVersion: run `make etl` first")
        return DataVersion(rows[0]["id"], rows[0]["max_event_date"])
