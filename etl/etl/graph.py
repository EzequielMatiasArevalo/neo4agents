"""Neo4j access shared by the ETL commands: connection, batched writes, schema, layer counts."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from neo4j import Driver, GraphDatabase, Session

from .config import Settings

# Type labels and relationship types of the Domain layer (docs/ARCHITECTURE.md section 4.1).
DOMAIN_LABELS: tuple[str, ...] = (
    "Customer", "Article", "Product", "ProductType", "ProductGroup", "Department", "Section",
    "Index", "IndexGroup", "GarmentGroup", "Colour", "Total", "WeeklySales", "DatasetVersion",
)
DOMAIN_REL_TYPES: tuple[str, ...] = (
    "PURCHASED", "VARIANT_OF", "OF_TYPE", "IN_GROUP", "IN_DEPARTMENT", "IN_SECTION", "IN_INDEX",
    "IN_INDEX_GROUP", "IN_GARMENT_GROUP", "HAS_COLOUR", "HAS_SALES",
)

_SCHEMA_NAME = re.compile(r"CREATE\s+(?:CONSTRAINT|(?:\w+\s+)?INDEX)\s+(\w+)", re.IGNORECASE)


class Graph:
    """A driver bound to one database."""

    def __init__(self, driver: Driver, database: str) -> None:
        self.driver = driver
        self.database = database

    def session(self) -> Session:
        return self.driver.session(database=self.database)

    def query(self, cypher: str, **params: Any) -> list[dict[str, Any]]:
        records, _, _ = self.driver.execute_query(cypher, parameters_=params, database_=self.database)
        return [record.data() for record in records]

    def scalar(self, cypher: str, **params: Any) -> Any:
        records, _, _ = self.driver.execute_query(cypher, parameters_=params, database_=self.database)
        return records[0][0]

    def write_batches(self, what: str, cypher: str, batches: Iterable[list[dict[str, Any]]]) -> int:
        """Run `cypher` once per batch as `$rows`. The statement must end with `RETURN count(*) AS n`;
        a batch in which some row matched nothing is an error, so partial loads cannot pass silently."""
        total = 0
        for rows in batches:
            written = self.scalar(cypher, rows=rows)
            if written != len(rows):
                raise RuntimeError(f"{what}: wrote {written} of {len(rows)} rows (a referenced node is missing)")
            total += written
        return total


@contextmanager
def connect(settings: Settings) -> Iterator[Graph]:
    if not settings.neo4j_password:
        raise RuntimeError("NEO4J_PASSWORD is not set")
    driver = GraphDatabase.driver(
        settings.neo4j_uri, auth=(settings.neo4j_username, settings.neo4j_password)
    )
    try:
        driver.verify_connectivity()
        yield Graph(driver, settings.neo4j_database)
    finally:
        driver.close()


def split_statements(text: str) -> list[str]:
    """Split a .cypher file on ';' after dropping `//` comment lines."""
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("//")]
    return [statement.strip() for statement in "\n".join(lines).split(";") if statement.strip()]


def schema_names(schema_file: Path) -> list[str]:
    """Names of the constraints and indexes declared in the schema file."""
    return [
        match.group(1)
        for statement in split_statements(schema_file.read_text())
        if (match := _SCHEMA_NAME.match(statement))
    ]


def apply_schema(graph: Graph, schema_file: Path) -> int:
    """Apply every statement of the schema file (all IF NOT EXISTS) and wait for the indexes."""
    statements = split_statements(schema_file.read_text())
    for statement in statements:
        graph.query(statement)
    graph.query("CALL db.awaitIndexes(300)")
    return len(statements)


def domain_counts(graph: Graph) -> dict[str, dict[str, int]]:
    """Node counts per Domain label and relationship counts per Domain type (count-store lookups)."""
    return {
        "nodes": {
            label: graph.scalar(f"MATCH (n:`{label}`) RETURN count(n)") for label in DOMAIN_LABELS
        },
        "relationships": {
            rel: graph.scalar(f"MATCH ()-[r:`{rel}`]->() RETURN count(r)") for rel in DOMAIN_REL_TYPES
        },
    }
