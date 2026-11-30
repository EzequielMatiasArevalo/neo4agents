"""Live-stack fixtures. Tests run inside the agents container (docker compose exec agents python -m pytest)
against the real gateway, ml and Neo4j. Every agent id starts with a per-session prefix, so test runs are
identifiable in the graph. The agents service has no Neo4j credentials, so nothing is deleted afterwards:
the knowledge written by tests is real, verified knowledge (identical writes reinforce instead of duplicating)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from app.agents import AgentSystem
from app.config import load_settings
from app.fixtures import Fixtures, load_fixtures
from app.runs import RunContext, open_run
from app.tools.gateway_tools import invoke

SESSION = uuid.uuid4().hex[:8]
PREFIX = f"test-agents-{SESSION}"


@pytest.fixture(scope="session")
def system(tmp_path_factory: pytest.TempPathFactory) -> Iterator[AgentSystem]:
    os.environ.pop("ANTHROPIC_API_KEY", None)
    settings = load_settings(llm_mode="mock", agent_prefix=PREFIX,
                             checkpoint_path=str(tmp_path_factory.mktemp("cp") / "checkpoints.sqlite"))
    s = AgentSystem.open(settings)
    yield s
    s.close()


@pytest.fixture(scope="session")
def fx(system: AgentSystem) -> Fixtures:
    return load_fixtures(system)


class Reader:
    """Reads the graph through gateway read tools, as a harness run with the curator role."""

    def __init__(self, system: AgentSystem) -> None:
        self.system = system

    def call(self, tool: str, args: dict[str, Any], role: str = "curator") -> Any:
        with open_run(self.system.gateway, role=role, agent_id=f"{PREFIX}-reader-{role}", model=None,
                      goal=f"test read: {tool}") as ctx:
            return invoke(self.system.gateway, ctx, tool, args)["result"]

    def cypher(self, cypher: str, **params: Any) -> list[dict[str, Any]]:
        return self.call("run_readonly_cypher", {"cypher": cypher, "params": params})["rows"]

    def knowledge(self, kid: str) -> dict[str, Any]:
        return self.call("get_knowledge", {"id": kid})["item"]

    def run(self, run_id: str) -> dict[str, Any]:
        rows = self.cypher("""
            MATCH (r:Run:Ops {id: $id})-[:BY]->(a:Agent)
            OPTIONAL MATCH (p:Run)-[:SPAWNED]->(r)
            OPTIONAL MATCH (r)-[:SPAWNED]->(c:Run)
            OPTIONAL MATCH (r)-[:HAS_CALL]->(t:ToolCall)
            RETURN r.status AS status, r.role AS role, r.model AS model, r.tokens_in AS tokens_in,
                   r.tokens_out AS tokens_out, r.cache_read_tokens AS cache_read, r.thread_id AS thread_id,
                   r.arm AS arm, r.experiment AS experiment, a.id AS agent_id, p.id AS parent,
                   collect(DISTINCT c.id) AS children, collect(DISTINCT t.tool) AS tools""", id=run_id)
        assert rows, f"run {run_id} not found"
        return rows[0]


@pytest.fixture(scope="session")
def reader(system: AgentSystem) -> Reader:
    return Reader(system)


@pytest.fixture
def run_ctx(system: AgentSystem) -> Iterator[RunContext]:
    """An open run for calling tools directly in tests (role analyst)."""
    with open_run(system.gateway, role="analyst", agent_id=f"{PREFIX}-analyst-direct", model=None,
                  goal="test: direct tool calls") as ctx:
        yield ctx
