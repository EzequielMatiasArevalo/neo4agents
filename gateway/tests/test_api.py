"""Catalog, runs, role checks, validation, kill switch, schema digest and stats."""

from __future__ import annotations

import pytest

from .conftest import query

EXPECTED_TOOLS = {
    "get_schema_digest", "search_knowledge", "get_knowledge", "list_templates", "run_template", "search_articles",
    "customer_profile", "kb_stats", "list_tasks", "run_readonly_cypher", "record_finding", "record_insight",
    "record_hypothesis", "record_decision", "record_procedure", "link_evidence", "mark_used", "review_knowledge",
    "report_contradiction", "flag_for_human", "supersede", "retract", "expire_stale", "quarantine_run",
    "reverify_findings", "gc_ops", "audit_invariants", "reopen_stale_tasks", "enqueue_task", "claim_task",
    "complete_task", "fail_task", "propose_schema_change",
}


def test_health_and_catalog(http):
    health = http.get("/health").json()
    assert health["status"] == "ok" and health["neo4j"] and health["embed_ready"] and health["data_version"]
    tools = http.get("/tools").json()["tools"]
    assert {t["name"] for t in tools} == EXPECTED_TOOLS
    for t in tools:
        assert t["description"] and t["roles"] and t["input_schema"]["type"] == "object"
        assert t["input_schema"].get("additionalProperties") is False
    supervisor = {t["name"] for t in http.get("/tools", params={"role": "supervisor"}).json()["tools"]}
    assert "run_readonly_cypher" not in supervisor and "search_knowledge" in supervisor


def test_run_lifecycle(agent, http, driver):
    a = agent("supervisor")
    assert http.post("/runs/start", json={"goal": "x", "role": "analyst", "agent_id": a.agent_id}).status_code == 409
    assert http.post("/runs/start", json={"goal": "x", "role": "boss", "agent_id": "x"}).status_code == 422
    child = http.post("/runs/start", json={"goal": "child", "role": "supervisor", "agent_id": a.agent_id,
                                           "parent_run_id": a.run_id}).json()["run_id"]
    assert query(driver, "MATCH (:Run {id: $p})-[:SPAWNED]->(c:Run {id: $c}) RETURN count(*) AS n",
                 p=a.run_id, c=child)[0]["n"] == 1
    a.ok("kb_stats")
    end = http.post(f"/runs/{a.run_id}/end", json={"status": "completed", "tokens_in": 10, "tokens_out": 5,
                                                   "cache_read_tokens": 2, "summary": "done"})
    assert end.status_code == 200 and end.json()["tool_calls"] == 1
    assert http.post(f"/runs/{a.run_id}/end", json={}).status_code == 409
    assert a.fails("kb_stats", 409).startswith("run")
    a.run_id = child


def test_role_denial(agent, http):
    supervisor, recommender, analyst = agent("supervisor"), agent("recommender"), agent("analyst")
    assert "may not call" in supervisor.fails("run_readonly_cypher", 403, cypher="MATCH (n:ProductType) RETURN n.name")
    recommender.fails("record_finding", 403, title="x", statement="x" * 20, confidence=0.5,
                      verify={"template": "data_version_info", "column": "id"}, observed_value=1)
    analyst.fails("review_knowledge", 403, id="00000000-0000", verdict="approve", notes="fine")
    analyst.fails("expire_stale", 403)
    # Headers must match the run's role and agent.
    forged = http.post("/tools/expire_stale", json={}, headers={
        "X-Agent-Role": "curator", "X-Agent-Id": analyst.agent_id, "X-Run-Id": analyst.run_id})
    assert forged.status_code == 403
    assert http.post("/tools/kb_stats", json={}).status_code == 400
    assert http.post("/tools/kb_stats", json={}, headers={
        "X-Agent-Role": "analyst", "X-Agent-Id": analyst.agent_id, "X-Run-Id": "no-such-run"}).status_code == 404
    assert http.post("/tools/no_such_tool", json={}).status_code == 404


def test_validation_rejection(agent, driver):
    analyst = agent("analyst")
    assert "extra" in analyst.fails("search_knowledge", 422, query="sales", bogus=1).lower()
    analyst.fails("record_hypothesis", 422, title="t", statement="x" * 501, confidence=0.5)
    analyst.fails("record_hypothesis", 422, title="ok title", statement="a valid statement", confidence=1.5)
    analyst.fails("record_hypothesis", 422, title="ok title", statement="a valid statement", confidence=0.5,
                  about=[{"type": "Customer", "id": "abc"}])
    assert "template params" in analyst.fails("run_template", 422, name="sales_total",
                                              params={"level": "planet", "target_id": "all"})
    analyst.fails("run_template", 404, name="no_such_template")
    rows = query(driver, """MATCH (:Run {id: $run})-[:HAS_CALL]->(c:ToolCall)
                            RETURN c.status AS status, count(*) AS n""", run=analyst.run_id)
    assert {r["status"]: r["n"] for r in rows}.get("error") == 6


def test_no_knowledge_about_customers(agent):
    analyst = agent("analyst")
    error = analyst.fails("record_hypothesis", 422, title="customer habit", confidence=0.4,
                          statement="Customer " + "a" * 64 + " always buys socks on Mondays")
    assert "individual customers" in error


def test_kill_switch(agent, driver):
    analyst = agent("analyst")
    before = query(driver, "MATCH (p:Policy {key: 'writes_enabled'}) RETURN p.value AS v")[0]["v"]
    if before is not True:
        pytest.skip("writes are disabled by a human; the test must not re-enable them")
    query(driver, "MATCH (p:Policy {key: 'writes_enabled'}) SET p.value = false")
    try:
        error = analyst.fails("record_hypothesis", 503, title="kill switch", statement="writes should be blocked now",
                              confidence=0.3)
        assert "kill switch" in error
        analyst.ok("kb_stats")  # reads still work
    finally:
        query(driver, "MATCH (p:Policy {key: 'writes_enabled'}) SET p.value = $v", v=before)


def test_schema_digest_is_byte_stable(agent):
    a, b = agent("analyst"), agent("critic")
    first, second = a.ok("get_schema_digest"), b.ok("get_schema_digest")
    assert first["digest"] == second["digest"] and first["version"] >= 1
    digest = first["digest"]
    assert "[Knowledge]" in digest and "(:Customer)-[:PURCHASED {channel,date,price}]->(:Article)" in digest
    assert "embedding," not in digest and len(digest) < 12_000


def test_templates_all_run(agent):
    a = agent("analyst")
    templates = a.ok("list_templates")["templates"]
    assert len(templates) >= 12
    for t in templates:
        result = a.ok("run_template", name=t["name"], params=t["example"])
        assert result["row_count"] >= 0 and "rows" in result, t["name"]


@pytest.mark.parametrize("tool,args", [
    ("kb_stats", {}),
    ("list_tasks", {}),
    ("search_articles", {"query": "black denim trousers", "limit": 5}),
    ("customer_profile", {"customer_id": "7f0ac4394297dc4a885d3b9277ba526cbbfbf7fb7cae465b256ed8e55b864f03"}),
])
def test_read_tools(agent, tool, args):
    result = agent("recommender").ok(tool, **args)
    assert result
    if tool == "search_articles":
        assert result["items"] and "fulltext" in result["modes"]
    if tool == "customer_profile":
        assert result["profile"]["purchases"] > 0 and result["profile"]["top_types"]


def test_schema_proposal_is_idempotent(agent):
    a = agent("analyst")
    spec = {"name": f"test_template_{a.agent_id[-6:]}", "description": "x", "cypher": "MATCH (n) RETURN 1"}
    first = a.ok("propose_schema_change", kind="add_query_template", spec=spec, rationale="needed for a test case")
    second = a.ok("propose_schema_change", kind="add_query_template", spec=spec, rationale="needed for a test case")
    assert first["created"] and not second["created"] and first["proposal_id"] == second["proposal_id"]
