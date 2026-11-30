"""Mock-mode end to end: each canonical intent drives real tool calls, checked through gateway read tools.

The shared knowledge base persists between test sessions, so an intent may legitimately be answered from
knowledge recorded earlier; the tests check the side effects of whichever path was taken."""

from __future__ import annotations

import uuid

from app.agents import AgentSystem
from app.fixtures import Fixtures
from app.runs import open_run
from app.tools.gateway_tools import invoke
from app.worker import work

from .conftest import PREFIX, Reader


def evidence_types(item: dict) -> set[str]:
    return {e["type"] for e in item.get("evidence", [])}


def test_trend_intent_records_or_reuses_a_verified_finding(system: AgentSystem, fx: Fixtures, reader: Reader) -> None:
    d, w = fx.departments[3], fx.window
    r = system.ask(f"Analyse the sales trend of department {d} for {w[0]} to {w[1]} versus the previous weeks.")
    root = reader.run(r.run_id)
    assert root["status"] == "completed" and root["role"] == "supervisor" and root["agent_id"] == f"{PREFIX}-supervisor"
    assert "search_knowledge" in root["tools"]
    if root["children"]:  # computed by the analyst
        child = reader.run(root["children"][0])
        assert child["role"] == "analyst" and child["parent"] == r.run_id
        assert {"search_knowledge", "run_template", "record_finding"} <= set(child["tools"])
        finding = next(k for k in (reader.knowledge(x) for x in _ids(reader, child_run=root["children"][0]))
                       if k["kind"] == "Finding")
    else:  # answered from an earlier Finding: a USED edge from this run
        used = reader.cypher("MATCH (:Run {id: $id})-[:USED]->(k:Finding) RETURN k.id AS id", id=r.run_id)
        assert used, "no recomputation and no reuse"
        finding = reader.knowledge(used[0]["id"])
    assert finding["status"] == "active" and f"Department:{d}" in finding["about"]
    assert "AnalysisResult" in evidence_types(finding)
    assert finding["details"]["verify_template"] == "sales_total"
    assert f"{w[0]} to {w[1]}" in finding["data"]["statement"]


def test_forecast_intent_backs_the_finding_with_the_forecast_node(system: AgentSystem, fx: Fixtures,
                                                                  reader: Reader) -> None:
    p = fx.product_types[4]
    ctx = system.specialist("forecaster", f"Forecast weekly demand for product type {p} for the next 4 weeks.")
    kid = (ctx.produced or ctx.used)[0]
    finding = reader.knowledge(kid)
    assert finding["kind"] == "Finding" and finding["status"] == "active" and f"ProductType:{p}" in finding["about"]
    assert {"Forecast", "AnalysisResult"} <= evidence_types(finding)
    assert any(e["id"].startswith(f"product_type:{p}:") for e in finding["evidence"])


def test_recommend_intent_uses_a_strategy_decision_and_persists_a_recset(system: AgentSystem, fx: Fixtures,
                                                                       reader: Reader) -> None:
    customer = fx.customers[5]
    ctx = system.specialist("recommender", f"Recommend 12 articles for customer {customer}.")
    decision = reader.knowledge((ctx.produced or ctx.used)[0])
    assert decision["kind"] == "Decision" and decision["status"] == "active"
    assert "EvalRun" in evidence_types(decision) and decision["about"] == []  # never about a customer
    recset = reader.cypher("MATCH (r:RecSet {customer_id: $c}) RETURN r.key AS key, r.strategy AS s "
                           "ORDER BY r.created_at DESC LIMIT 1", c=customer)
    assert recset and recset[0]["key"] in (ctx.answer or "")
    assert [s.tool for s in ctx.trace][-2:] == ["customer_profile", "recommend_articles"]


def test_critic_reviews_a_proposed_hypothesis_of_another_agent(system: AgentSystem, fx: Fixtures,
                                                              reader: Reader) -> None:
    gw = system.gateway
    with open_run(gw, role="analyst", agent_id=f"{PREFIX}-analyst-author", model=None, goal="test: author") as a:
        total = invoke(gw, a, "run_template", {"name": "sales_total", "params": {
            "level": "total", "target_id": "all", "from_week": fx.window[0], "to_week": fx.window[1]}})["result"]
        avg = total["rows"][0]["avg_weekly_units"]
        finding = invoke(gw, a, "record_finding", {
            "title": f"Total weekly units {fx.window[0]}..{fx.window[1]}",
            "statement": f"All customers bought {avg} units per week on average from {fx.window[0]} to {fx.window[1]}.",
            "confidence": 0.9, "confidence_basis": "computed",
            "evidence": [{"type": "AnalysisResult", "id": total["result_id"]}],
            "verify": {"template": "sales_total", "params": {"level": "total", "target_id": "all",
                                                             "from_week": fx.window[0], "to_week": fx.window[1]},
                       "column": "avg_weekly_units"}, "observed_value": avg})["result"]
        hyp = invoke(gw, a, "record_hypothesis", {
            "title": f"Test hypothesis {uuid.uuid4().hex[:8]}",
            "statement": f"Weekly volume around {avg:.0f} units is a late-summer low that recovers in autumn "
                         f"(test {uuid.uuid4().hex[:8]}).",
            "confidence": 0.4, "evidence": [{"type": "Finding", "id": finding["id"]}],
            "test_plan": "Compare with the same weeks one year later."})["result"]
    assert hyp["status"] == "proposed"
    ctx = system.specialist("critic", f"Review knowledge item {hyp['id']} against its evidence.")
    item = reader.knowledge(hyp["id"])
    assert item["status"] == "active" and item["reviews"][0]["verdict"] == "approve"
    assert item["reviews"][0]["reviewer"] == f"{PREFIX}-critic"
    assert finding["id"] in item["reviews"][0]["data"]["notes"]
    assert [s.tool for s in ctx.trace].count("get_knowledge") == 2


def test_curator_pass_runs_every_maintenance_step(system: AgentSystem, reader: Reader) -> None:
    ctx = system.curate()
    assert [s.tool for s in ctx.trace] == ["reopen_stale_tasks", "expire_stale", "reverify_findings",
                                           "audit_invariants", "gc_ops", "kb_stats"]
    assert all(s.ok for s in ctx.trace)
    run = reader.run(ctx.run_id)
    assert run["status"] == "completed" and run["role"] == "curator" and len(run["tools"]) == 6


def test_work_claims_and_completes_a_queued_task(system: AgentSystem, fx: Fixtures, reader: Reader) -> None:
    gw = system.gateway
    with open_run(gw, role="supervisor", agent_id=f"{PREFIX}-supervisor", model=None, goal="test: enqueue") as s:
        # The extra param makes the task unique to this session (dedup_key covers all params).
        task = invoke(gw, s, "enqueue_task", {"kind": "forecast_series", "priority": 9,
                                              "params": {"product_type_no": fx.product_types[5], "test": PREFIX}})
    task_id = task["result"]["task_id"]
    worker, outcomes = work(system, max_tasks=5)
    mine = next(o for o in outcomes if o.task_id == task_id)
    assert mine.status == "done" and mine.result_ref
    done = reader.call("list_tasks", {"status": "done", "kind": "forecast_series", "limit": 50})["tasks"]
    assert any(t["id"] == task_id and t["result_ref"] == mine.result_ref for t in done)
    assert reader.run(mine.run_id)["parent"] == worker.run_id


def test_supervisor_thread_is_checkpointed_append_only(system: AgentSystem, fx: Fixtures) -> None:
    thread = f"test-thread-{uuid.uuid4().hex[:8]}"
    system.ask("What can you do?", thread_id=thread)
    system.ask(f"Recommend articles for customer {fx.customers[6]}.", thread_id=thread)
    agent = system.build("supervisor", _dummy_ctx())
    messages = agent.get_state({"configurable": {"thread_id": thread}}).values["messages"]
    humans = [m.content for m in messages if m.type == "human"]
    assert humans == ["What can you do?", f"Recommend articles for customer {fx.customers[6]}."]


def _dummy_ctx():
    from app.runs import RunContext

    return RunContext(role="supervisor", agent_id="unused", run_id="unused", goal="state read", model=None)


def _ids(reader: Reader, child_run: str) -> list[str]:
    """Knowledge the run created or reinforced (the ToolCall's target), read from the graph."""
    return [r["id"] for r in reader.cypher(
        "MATCH (:Run {id: $id})-[:HAS_CALL]->(t:ToolCall) WHERE t.tool STARTS WITH 'record_' AND t.status = 'ok' "
        "RETURN t.target_id AS id", id=child_run)]
