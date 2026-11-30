"""Live-stack test harness. Every test agent id starts with a per-session prefix; at the end of the session
everything those agents created (runs, tool calls, knowledge, reviews, tasks, claims, proposals, and cache
entries created during the session that their knowledge cites) is deleted. Nothing else is touched."""

from __future__ import annotations

import itertools
import logging
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from neo4j import Driver, GraphDatabase

BASE_URL = os.environ.get("GATEWAY_URL", "http://127.0.0.1:8000")
SESSION = uuid.uuid4().hex[:8]
PREFIX = f"test-gw-{SESSION}"
_counter = itertools.count(1)
logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)


class Agent:
    """One test agent with one open run."""

    def __init__(self, http: httpx.Client, role: str, tracked: set[str]) -> None:
        self.http, self.role, self.tracked = http, role, tracked
        self.agent_id = f"{PREFIX}-{role}-{next(_counter)}"
        self.run_id = self.start()

    def start(self, goal: str = "gateway test") -> str:
        response = self.http.post("/runs/start", json={"goal": goal, "role": self.role, "agent_id": self.agent_id})
        assert response.status_code == 200, response.text
        return response.json()["run_id"]

    def call(self, tool: str, **args: Any) -> httpx.Response:
        response = self.http.post(f"/tools/{tool}", json=args, headers={
            "X-Agent-Role": self.role, "X-Agent-Id": self.agent_id, "X-Run-Id": self.run_id})
        body = response.json()
        result = body.get("result")
        if isinstance(result, dict) and result.get("result_id"):
            self.tracked.add(result["result_id"])
        return response

    def ok(self, tool: str, **args: Any) -> dict[str, Any]:
        response = self.call(tool, **args)
        assert response.status_code == 200, f"{tool}: {response.status_code} {response.text}"
        body = response.json()
        assert body["ok"] is True and body["tool_call_id"]
        return body["result"]

    def fails(self, tool: str, status: int, **args: Any) -> str:
        response = self.call(tool, **args)
        assert response.status_code == status, f"{tool}: expected {status}, got {response.status_code} {response.text}"
        body = response.json()
        assert body["ok"] is False and body["error"]
        return body["error"]


@pytest.fixture(scope="session")
def http() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=BASE_URL, timeout=120) as client:
        yield client


@pytest.fixture(scope="session")
def driver() -> Iterator[Driver]:
    d = GraphDatabase.driver(os.environ.get("NEO4J_URI", "bolt://neo4j:7687"),
                             auth=(os.environ.get("NEO4J_USERNAME", "neo4j"), os.environ["NEO4J_PASSWORD"]))
    yield d
    d.close()


@pytest.fixture(scope="session")
def tracked_results() -> set[str]:
    return set()


@pytest.fixture(scope="session")
def agent(http: httpx.Client, tracked_results: set[str], cleanup: None):
    def make(role: str) -> Agent:
        return Agent(http, role, tracked_results)
    return make


@pytest.fixture(scope="session")
def nonce() -> str:
    return SESSION


def query(driver: Driver, cypher: str, **params: Any) -> list[dict[str, Any]]:
    records, _, _ = driver.execute_query(cypher, parameters_=params, database_="neo4j")
    return [r.data() for r in records]


@pytest.fixture(scope="session")
def cleanup(driver: Driver, tracked_results: set[str]) -> Iterator[None]:
    started = datetime.now(UTC)
    yield
    rows = query(driver, """
        MATCH (a:Agent) WHERE a.id STARTS WITH $prefix
        OPTIONAL MATCH (r:Run)-[:BY]->(a)
        OPTIONAL MATCH (r)-[:PRODUCED]->(k:Knowledge)-[:SUPPORTED_BY]->(e:AnalysisResult)
        RETURN collect(DISTINCT e.cache_key) AS keys""", prefix=PREFIX)
    keys = sorted(set(rows[0]["keys"]) | tracked_results)
    query(driver, """
        UNWIND $keys AS key MATCH (e:AnalysisResult {cache_key: key}) WHERE e.created_at >= datetime($started)
        DETACH DELETE e""", keys=keys, started=started.isoformat())
    query(driver, """
        MATCH (a:Agent) WHERE a.id STARTS WITH $prefix
        OPTIONAL MATCH (r:Run)-[:BY]->(a)
        CALL (r) {
          OPTIONAL MATCH (r)-[:HAS_CALL|PRODUCED]->(n) DETACH DELETE n
        }
        CALL (r) {
          OPTIONAL MATCH (t:Task) WHERE t.run_id = r.id
          OPTIONAL MATCH (c:Claim)-[:OF_TASK]->(t)
          DETACH DELETE c, t
        }
        CALL (r) { OPTIONAL MATCH (p:SchemaProposal) WHERE p.run_id = r.id DETACH DELETE p }
        DETACH DELETE r, a""", prefix=PREFIX)
    left = query(driver, """
        MATCH (n) WHERE n.created_by STARTS WITH $prefix OR n.agent_id STARTS WITH $prefix
           OR n.id STARTS WITH $prefix
        RETURN count(n) AS n""", prefix=PREFIX)[0]["n"]
    assert left == 0, f"{left} test nodes left behind"
