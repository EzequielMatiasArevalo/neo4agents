"""Tests run inside the ml container against the live stack: `docker compose exec ml pytest -q tests`."""

from __future__ import annotations

import os
from collections.abc import Iterator

import httpx
import pytest

from app.config import Settings
from app.db import Graph


@pytest.fixture(scope="session")
def api() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=os.environ.get("ML_TEST_URL", "http://127.0.0.1:8000"), timeout=300) as client:
        yield client


@pytest.fixture(scope="session")
def graph() -> Iterator[Graph]:
    g = Graph(Settings.from_env())
    yield g
    g.close()


@pytest.fixture(scope="session")
def as_of(graph: Graph):
    return graph.data_version().max_event_date


@pytest.fixture(scope="session")
def active_customer(graph: Graph, as_of) -> str:
    """A customer with a recent purchase of an article that has SIMILAR_CF neighbours (every strategy has seeds)."""
    return graph.query(
        "MATCH (c:Customer)-[r:PURCHASED]->(a:Article) WHERE r.date > $as_of - duration({days: 30}) "
        "AND r.date <= $as_of AND c.fastrp IS NOT NULL AND EXISTS { (a)-[:SIMILAR_CF]->() } "
        "RETURN c.customer_id AS id ORDER BY id LIMIT 1", as_of=as_of)[0]["id"]
