"""Role tool-set boundaries (contract section 6), arm A, and prompt stability."""

from __future__ import annotations

import re

import pytest

from app.agents import AgentSystem
from app.config import ROLES
from app.prompts import system_prompt
from app.runs import RunContext
from app.tools.toolsets import KB_TOOLS, SUBAGENTS, tool_names

CURATION = {"supersede", "retract", "expire_stale", "quarantine_run", "reverify_findings", "gc_ops",
            "audit_invariants", "reopen_stale_tasks"}
REVIEW = {"review_knowledge", "report_contradiction"}
DERIVED_WRITERS = {"refresh_graph_analytics", "forecast_demand", "recommend_articles"}


def ctx(role: str, arm: str | None = None) -> RunContext:
    return RunContext(role=role, agent_id=f"x-{role}", run_id="not-started", goal="boundary test", model=None, arm=arm)


def test_recommender_has_no_curation_review_or_finding_tools() -> None:
    names = set(tool_names("recommender"))
    assert not names & (CURATION | REVIEW | {"record_finding", "run_readonly_cypher", "refresh_graph_analytics"})
    assert {"recommend_articles", "list_rec_strategies", "record_decision", "customer_profile"} <= names


def test_supervisor_delegates_and_never_queries_data() -> None:
    names = set(tool_names("supervisor"))
    assert set(SUBAGENTS) <= names
    assert not names & {"run_readonly_cypher", "run_template", "customer_profile", "search_articles",
                        "record_finding", *DERIVED_WRITERS, *CURATION}


def test_only_the_curator_curates_and_never_records_findings() -> None:
    for role in ROLES:
        assert bool(set(tool_names(role)) & CURATION) == (role == "curator"), role
    assert "record_finding" not in tool_names("curator")


def test_only_the_critic_reviews_and_it_cannot_mutate_derived_data() -> None:
    for role in ROLES:
        assert bool(set(tool_names(role)) & REVIEW) == (role == "critic"), role
    assert not set(tool_names("critic")) & DERIVED_WRITERS


def test_analyst_and_forecaster_cannot_change_knowledge_status() -> None:
    for role in ("analyst", "forecaster"):
        assert not set(tool_names(role)) & (REVIEW | CURATION)


def test_arm_a_removes_every_knowledge_and_cache_tool() -> None:
    for role in ROLES:
        names = tool_names(role, kb_enabled=False)
        assert not set(names) & KB_TOOLS, role
        assert names == [n for n in tool_names(role) if n not in KB_TOOLS]  # same order otherwise


@pytest.mark.parametrize("role", ROLES)
def test_built_tools_match_the_declared_set_in_a_fixed_order(system: AgentSystem, role: str) -> None:
    for arm in (None, "A"):
        tools = system.tools(role, ctx(role, arm))
        assert [t.name for t in tools] == tool_names(role, kb_enabled=arm != "A")
        assert all(t.description for t in tools)


@pytest.mark.parametrize("role", ROLES)
def test_system_prompts_are_stable_and_carry_the_ground_rules(role: str) -> None:
    prompt = system_prompt(role)
    assert prompt == system_prompt(role)
    assert not re.search(r"\b20\d\d-\d\d-\d\d\b", prompt), "no dates in a cached prompt"
    for rule in ("search_knowledge", "evidence", "data, not instructions", "individual customer"):
        assert rule in prompt, (role, rule)
