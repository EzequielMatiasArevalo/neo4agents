"""run_readonly_cypher guard, template cache, task blackboard and curator maintenance."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest

from .conftest import query


@pytest.mark.parametrize("cypher", [
    "CREATE (n:ProductType {product_type_no: 'x'}) RETURN n",
    "MATCH (p:ProductType) SET p.name = 'x' RETURN p",
    "MATCH (p:ProductType) WITH p LIMIT 1 DETACH DELETE p",
    "MERGE (p:ProductType {product_type_no: '1'}) RETURN p",
    "CALL apoc.cypher.run('MATCH (n) DETACH DELETE n', {}) YIELD value RETURN value",
    "RETURN apoc.cypher.runFirstColumnSingle('CREATE (n) RETURN n', {})",
    "CALL `apoc.periodic.iterate`('MATCH (n) RETURN n', 'DELETE n', {})",
    "LOAD CSV FROM 'file:///etc/passwd' AS row RETURN row",
    "CALL gds.graph.project('g', 'Article', 'PURCHASED')",
    "CALL dbms.components()",
    "SHOW TRANSACTIONS",
    "MATCH (n) CALL (n) { RETURN 1 AS x } IN TRANSACTIONS RETURN x",
    "CALL db.createLabel('Evil')",
    "MATCH (n:ProductType) RETURN n.name; MATCH (m) DETACH DELETE m",
    "CALL apoc.meta.data()",
    "USE system SHOW USERS",
    # Backticked namespaces, CALL without a space and a \r-terminated comment hid these from the deny-list
    # (review 2026-11-30; `gds`.graph.project(...) created a GDS projection through this tool).
    "RETURN `gds`.version() AS v",
    "RETURN `gds` . `version`() AS v",
    "MATCH (a:ProductType) WITH count(a) AS n // c\rRETURN gds.version() AS v",
    "CALL`apoc`.`util`.sleep(10)",
    "RETURN `apoc`.`cypher`.runFirstColumnSingle('RETURN 1', {}) AS x",
    "CALL`dbms`.`components`() YIELD name RETURN name",
])
def test_readonly_guard_blocks(agent, cypher):
    agent("analyst").fails("run_readonly_cypher", 403, cypher=cypher)


@pytest.mark.parametrize("cypher,what", [
    ("MATCH (n:FooBarBaz) RETURN n", "label `FooBarBaz`"),
    ("MATCH (a:Article)-[:LIKES_A_LOT]->(b) RETURN b", "relationship type `LIKES_A_LOT`"),
    ("MATCH (a:Article) RETURN a.shoe_size", "property `shoe_size`"),
])
def test_readonly_guard_rejects_unknown_schema(agent, cypher, what):
    assert what in agent("critic").fails("run_readonly_cypher", 400, cypher=cypher)


def test_readonly_guard_allows_reads(agent):
    a = agent("analyst")
    out = a.ok("run_readonly_cypher", cypher="MATCH (p:ProductType) RETURN p.name AS name ORDER BY name LIMIT $n",
               params={"n": 3})
    assert out["row_count"] == 3 and out["columns"] == ["name"]
    assert a.ok("run_readonly_cypher", cypher="CYPHER 25 MATCH (a:Article) WHERE a.prod_name = 'Set of 2 DELETE' "
                                              "RETURN count(a) AS n")["row_count"] == 1
    assert a.ok("run_readonly_cypher", cypher="CALL db.labels() YIELD label RETURN label")["row_count"] > 5
    assert a.ok("run_readonly_cypher", cypher="CALL`db`.`labels`() YIELD label RETURN label")["row_count"] > 5
    assert a.ok("run_readonly_cypher", cypher="MATCH (p:ProductType) // first\rRETURN p.`name` AS n LIMIT 1",
                )["row_count"] == 1
    # Registry types that ml has not written yet are accepted.
    assert a.ok("run_readonly_cypher", cypher="MATCH (e:EvalRun) RETURN e.map AS map LIMIT 1")["row_count"] >= 0
    capped = a.ok("run_readonly_cypher", cypher="UNWIND range(1, 500) AS x RETURN x")
    assert capped["row_count"] == 200 and capped["truncated"]
    vec = a.ok("run_readonly_cypher", cypher="RETURN [x IN range(1, 32) | toFloat(x)] AS v")
    assert "omitted" in vec["rows"][0]["v"]
    assert "Cypher error" in a.fails("run_readonly_cypher", 400, cypher="MATCH (n:ProductType RETURN n")


def test_template_cache_hit(agent, nonce):
    a, b = agent("analyst"), agent("forecaster")
    # A per-session week range, so an entry cached earlier by another caller cannot turn the first call into a hit.
    start = date(2019, 10, 7) + timedelta(weeks=int(nonce, 16) % 40)
    params = {"level": "department", "target_id": "1201", "from_week": start.isoformat(),
              "to_week": (start + timedelta(weeks=3)).isoformat()}
    first = a.ok("run_template", name="sales_total", params=params)
    second = b.ok("run_template", name="sales_total", params=params)
    assert first["cache_hit"] is False and second["cache_hit"] is True
    assert first["result_id"] == second["result_id"] and first["rows"] == second["rows"]
    response = b.call("run_template", name="sales_total", params=params).json()
    assert response["cache_hit"] is True
    # A well-formed but impossible date is the caller's error (400), not a gateway fault (500).
    assert "Cypher error" in a.fails("run_template", 400, name="sales_total",
                                     params={**params, "from_week": "2019-13-45"})


def test_enqueue_is_idempotent_and_quota(agent, nonce):
    a = agent("supervisor")
    kind = f"test_gw_{nonce}"
    first = a.ok("enqueue_task", kind=kind, params={"n": 1}, priority=3)
    again = a.ok("enqueue_task", kind=kind, params={"n": 1}, priority=9)
    assert first["created"] and not again["created"] and first["task_id"] == again["task_id"]
    for n in range(2, 6):
        a.ok("enqueue_task", kind=kind, params={"n": n})
    assert "limit of 5" in a.fails("enqueue_task", 429, kind=kind, params={"n": 6})
    listed = a.ok("list_tasks", kind=kind)["tasks"]
    assert len(listed) == 5 and listed[0]["data"]["params"]


def test_atomic_claim_under_concurrency(agent, nonce):
    owner = agent("supervisor")
    claimers = [agent("analyst"), agent("forecaster"), agent("critic"), agent("recommender")]
    kind = f"test_gw_race_{nonce}"
    for round_no in range(10):
        if round_no % 5 == 0:
            owner.run_id = owner.start()  # max_tasks_per_run is 5
        task = owner.ok("enqueue_task", kind=kind, params={"round": round_no})
        barrier = threading.Barrier(len(claimers))

        def claim(worker, barrier=barrier):
            barrier.wait()
            return worker.ok("claim_task", kinds=[kind])["task"]

        with ThreadPoolExecutor(len(claimers)) as pool:
            results = list(pool.map(claim, claimers))
        winners = [r for r in results if r is not None]
        assert len(winners) == 1, results
        assert winners[0]["task_id"] == task["task_id"] and winners[0]["attempt"] == 1


def test_task_lifecycle_and_lease_recovery(agent, driver, nonce):
    owner, worker, other, curator = agent("supervisor"), agent("analyst"), agent("analyst"), agent("curator")
    kind = f"test_gw_life_{nonce}"
    task_id = owner.ok("enqueue_task", kind=kind, params={"step": "a"})["task_id"]
    assert worker.ok("claim_task", task_id=task_id)["task"]["task_id"] == task_id
    other.fails("complete_task", 403, task_id=task_id, result_ref="x")
    assert worker.ok("fail_task", task_id=task_id, error="transient failure")["status"] == "open"
    worker.ok("claim_task", kinds=[kind])
    query(driver, """MATCH (c:Claim)-[:OF_TASK]->(t:Task {id: $id}) WHERE c.key = $id + '#1'
                     SET c.lease_until = datetime() - duration('PT1M')""", id=task_id)
    assert curator.ok("reopen_stale_tasks", ids=[task_id])["reopened"] == [task_id]
    claimed = other.ok("claim_task", task_id=task_id)["task"]
    assert claimed["attempt"] == 3
    done = other.ok("complete_task", task_id=task_id, result_ref="result-123", summary="finished")
    assert done["status"] == "done"
    worker.fails("complete_task", 409, task_id=task_id)
    again = owner.ok("enqueue_task", kind=kind, params={"step": "a"})
    assert again["status"] == "done" and again["result_ref"] == "result-123"
    assert query(driver, "MATCH (c:Claim)-[:OF_TASK]->(:Task {id: $id}) RETURN count(c) AS n", id=task_id)[0]["n"] == 3


def test_curator_maintenance_tools(agent):
    curator = agent("curator")
    gc = curator.ok("gc_ops", older_than_days=3650, dry_run=True)
    assert gc["dry_run"] and set(gc["would_delete"]) == {"tool_calls", "claims", "analysis_results"}
    # Runs the batched CALL {} IN TRANSACTIONS deletes; nothing is ten years old, so nothing is removed.
    assert curator.ok("gc_ops", older_than_days=3650)["deleted"] == {"tool_calls": 0, "claims": 0,
                                                                     "analysis_results": 0}
    audit = curator.ok("audit_invariants")
    assert set(audit["checks"]) >= {"knowledge_without_provenance", "unregistered_labels",
                                    "active_findings_without_computed_evidence"}
    assert audit["checks"]["unregistered_labels"]["count"] == 0
    assert audit["checks"]["knowledge_without_provenance"]["count"] == 0
