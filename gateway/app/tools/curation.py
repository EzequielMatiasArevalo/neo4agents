"""Curator tools: status transitions, expiry, re-verification, quarantine, garbage collection of
operational exhaust, invariant audit and task lease recovery. Knowledge is never deleted."""

from __future__ import annotations

import json
import uuid
from typing import Any

from neo4j import ManagedTransaction
from pydantic import Field

from ..catalog import Args, Out, tool
from ..errors import ToolError, invalid, not_found
from ..registry import ABOUT_TYPES, LAYERS, STATUSES
from ..runtime import ID_PATTERN, Ctx
from ..text import clean, content_hash
from .common import KNOWLEDGE_ID, get_knowledge_or_404, lock, require_status, run_template, select_value, within

CURATOR = ("curator",)
LIVE = ("active", "proposed", "disputed")
REVERIFY_FLAG = "reverify failed:"


class Supersede(Args):
    old_id: str = Field(pattern=KNOWLEDGE_ID)
    new_id: str = Field(pattern=KNOWLEDGE_ID)
    reason: str = Field(min_length=3, max_length=300)


@tool("curation", CURATOR, writes=True)
def supersede(ctx: Ctx, args: Supersede) -> Out:
    """Mark old_id as superseded by new_id (same kind) because the world or the data changed. The old item
    keeps its history (valid_to, expired_at) and a SUPERSEDES edge; nothing is deleted."""
    if args.old_id == args.new_id:
        raise invalid("old_id and new_id must differ")
    old, new = get_knowledge_or_404(ctx, args.old_id), get_knowledge_or_404(ctx, args.new_id)
    if old["kind"] != new["kind"]:
        raise invalid(f"kinds differ ({old['kind']} vs {new['kind']}); supersede within one kind")
    require_status(old, LIVE, "supersede")
    require_status(new, ("active", "proposed"), "supersede with")

    def work(tx: ManagedTransaction) -> None:
        tx.run("""MATCH (old:Knowledge {id: $old}), (new:Knowledge {id: $new})
                  CREATE (new)-[:SUPERSEDES {reason: $reason, at: datetime()}]->(old)
                  SET old.status = 'superseded', old.valid_to = datetime(), old.expired_at = datetime()""",
               old=args.old_id, new=args.new_id, reason=clean(args.reason)).consume()
        ctx.record(tx, rows=1, outcome="superseded", target_id=args.old_id)

    ctx.db.write_tx(work, metadata=ctx.md())
    return Out({"old_id": args.old_id, "status": "superseded", "new_id": args.new_id}, rows=1,
               outcome="superseded", target_id=args.old_id, recorded=True)


class Retract(Args):
    id: str = Field(pattern=KNOWLEDGE_ID)
    reason: str = Field(min_length=3, max_length=300)


@tool("curation", CURATOR, writes=True)
def retract(ctx: Ctx, args: Retract) -> Out:
    """Retract a knowledge item that was simply wrong. It stays in the graph (status retracted) for audit."""
    require_status(get_knowledge_or_404(ctx, args.id), (*LIVE, "expired"), "retract")

    def work(tx: ManagedTransaction) -> None:
        tx.run("""MATCH (k:Knowledge {id: $id})
                  SET k.status = 'retracted', k.review_reason = left('retracted: ' + $reason, 300),
                      k.valid_to = datetime(), k.expired_at = datetime()""",
               id=args.id, reason=clean(args.reason)).consume()
        ctx.record(tx, rows=1, outcome="retracted", target_id=args.id)

    ctx.db.write_tx(work, metadata=ctx.md())
    return Out({"id": args.id, "status": "retracted"}, rows=1, outcome="retracted", target_id=args.id, recorded=True)


class ScopedBatch(Args):
    ids: list[str] | None = Field(default=None, max_length=200, description="Only these items (default: all due)")
    limit: int = Field(default=500, ge=1, le=5000)


@tool("curation", CURATOR, writes=True)
def expire_stale(ctx: Ctx, args: ScopedBatch) -> Out:
    """Expire live knowledge whose expires_at (TTL per kind) has passed. Expired items leave retrieval but
    can be revived when the same statement is recorded again."""
    def work(tx: ManagedTransaction) -> list[str]:
        ids = [r["id"] for r in tx.run(
            """
            MATCH (k:Knowledge)
            WHERE k.status IN ['active', 'proposed', 'disputed'] AND k.expires_at < datetime()
              AND ($ids IS NULL OR k.id IN $ids)
            WITH k LIMIT $limit
            SET k.status = 'expired', k.expired_at = datetime()
            RETURN k.id AS id
            """, ids=args.ids, limit=args.limit)]
        ctx.record(tx, rows=len(ids), outcome="expired")
        return ids

    ids = ctx.db.write_tx(work, metadata=ctx.md(), timeout=ctx.settings.curate_timeout_s)
    return Out({"expired": len(ids), "ids": ids[:20]}, rows=len(ids), outcome="expired", recorded=True)


class QuarantineRun(Args):
    run_id: str = Field(pattern=ID_PATTERN)
    reason: str = Field(min_length=3, max_length=300)
    include_spawned: bool = Field(default=False, description="Also quarantine runs spawned by it")


@tool("curation", CURATOR, writes=True)
def quarantine_run(ctx: Ctx, args: QuarantineRun) -> Out:
    """Quarantine everything a run (optionally with its spawned runs) produced, e.g. after poisoning or a
    bad model. Items leave retrieval, keep their previous status in status_before_quarantine and are flagged."""
    def work(tx: ManagedTransaction) -> dict[str, Any]:
        out = tx.run(
            """
            MATCH (root:Run:Ops {id: $run_id})
            MATCH (root)-[:SPAWNED]->{0,5}(r:Run)
            WHERE $spawned OR r = root
            SET r.quarantined = true
            WITH DISTINCT r
            OPTIONAL MATCH (r)-[:PRODUCED]->(k:Knowledge) WHERE NOT k:Review AND k.status <> 'quarantined'
            SET k.status_before_quarantine = k.status, k.status = 'quarantined', k.needs_review = true,
                k.review_reason = left('quarantined: ' + $reason, 300)
            RETURN count(DISTINCT r) AS runs, collect(DISTINCT k.id) AS ids
            """, run_id=args.run_id, spawned=args.include_spawned, reason=clean(args.reason)).single()
        if out is None or out["runs"] == 0:
            raise not_found(f"run {args.run_id} does not exist")
        ctx.record(tx, rows=len(out["ids"]), outcome="quarantined", target_id=args.run_id)
        return out.data()

    out = ctx.db.write_tx(work, metadata=ctx.md())
    return Out({"runs": out["runs"], "quarantined": len(out["ids"]), "ids": out["ids"][:20]},
               rows=len(out["ids"]), outcome="quarantined", target_id=args.run_id, recorded=True)


class Reverify(Args):
    ids: list[str] | None = Field(default=None, max_length=200,
                                  description="Re-check these active Findings now (default: every active Finding "
                                              "recorded on an older data version)")
    limit: int = Field(default=50, ge=1, le=200)


@tool("curation", CURATOR, writes=True)
def reverify_findings(ctx: Ctx, args: Reverify) -> Out:
    """Re-run each active Finding's verify_template against the current data version. Within tolerance the
    Finding is refreshed (last_confirmed_at, data_version, new evidence); otherwise a new Finding with the
    current value supersedes it. Failures are flagged for review."""
    findings = ctx.db.read(
        """
        MATCH (k:Knowledge:Finding {status: 'active'})
        WHERE CASE WHEN $ids IS NULL THEN k.data_version <> $dv ELSE k.id IN $ids END
        RETURN k.id AS id, k.title AS title, k.statement AS statement, k.scope_keys AS scope_keys,
               k.confidence AS confidence, k.verify_template AS template, k.verify_params_json AS params,
               k.verify_select_json AS select, k.observed_value AS observed, k.tolerance AS tolerance,
               k.data_version AS data_version
        ORDER BY k.created_at LIMIT $limit
        """, {"ids": args.ids, "dv": ctx.data_version, "limit": args.limit}, metadata=ctx.md())
    refreshed: list[str] = []
    superseded: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    for f in findings:
        try:
            if not f["template"]:
                raise ToolError(422, "finding has no verify_template")
            select = json.loads(f["select"] or '{"column": "value", "row": 0}')
            result = run_template(ctx, f["template"], json.loads(f["params"] or "{}"))
            value = select_value(result, select["column"], select.get("row", 0), select.get("where"))
        except ToolError as exc:
            _flag(ctx, f["id"], f"{REVERIFY_FLAG} {exc.message}")
            failed.append({"id": f["id"], "error": exc.message})
            continue
        if within(value, float(f["observed"]), float(f["tolerance"] or 0)):
            _refresh(ctx, f["id"], result["result_id"])
            refreshed.append(f["id"])
        else:
            new_id = _supersede_with_value(ctx, f, select["column"], value, result["result_id"])
            superseded.append({"old_id": f["id"], "new_id": new_id, "old_value": f["observed"], "new_value": value})
    out = {"data_version": ctx.data_version, "checked": len(findings), "refreshed": refreshed,
           "superseded": superseded, "failed": failed}
    return Out(out, rows=len(findings), outcome="reverified")


def _flag(ctx: Ctx, knowledge_id: str, reason: str) -> None:
    ctx.db.write(
        """
        MATCH (k:Knowledge {id: $id})
        WITH k, coalesce(k.needs_review, false) AND NOT coalesce(k.review_reason STARTS WITH $own_flag, false)
                AS flagged_by_someone_else
        SET k.needs_review = true,
            k.review_reason = CASE WHEN flagged_by_someone_else THEN k.review_reason ELSE left($reason, 300) END
        """, {"id": knowledge_id, "reason": reason, "own_flag": REVERIFY_FLAG}, metadata=ctx.md())


def _refresh(ctx: Ctx, knowledge_id: str, result_id: str) -> None:
    ctx.db.write(
        """
        MATCH (k:Knowledge {id: $id}), (e:AnalysisResult {cache_key: $result_id})
        MERGE (k)-[:SUPPORTED_BY]->(e)
        SET k.last_confirmed_at = datetime(), k.data_version = $dv, k.support_count = k.support_count + 1,
            k.expires_at = datetime() + duration({days: $ttl})
        // Only a flag left by an earlier failed re-verification is cleared; a reviewer's or human flag stays.
        WITH k, coalesce(k.review_reason STARTS WITH $own_flag, false) AS own
        SET k.needs_review = CASE WHEN own THEN false ELSE k.needs_review END,
            k.review_reason = CASE WHEN own THEN null ELSE k.review_reason END
        """, {"id": knowledge_id, "own_flag": REVERIFY_FLAG, "result_id": result_id, "dv": ctx.data_version,
              "ttl": ctx.reg.node_types["Finding"].ttl_days or 30}, metadata=ctx.md())


def _supersede_with_value(ctx: Ctx, old: dict[str, Any], column: str, value: float, result_id: str) -> str:
    suffix = f" [Re-verified on {ctx.data_version}: {column} = {value:g}, previously {old['observed']:g}.]"
    statement = old["statement"][: 500 - len(suffix)].rstrip() + suffix
    scope_keys = old["scope_keys"] or []
    chash = content_hash("Finding", statement, scope_keys)
    existing = ctx.db.read("MATCH (k:Knowledge {content_hash: $h}) RETURN k.id AS id", {"h": chash}, metadata=ctx.md())
    new_id = existing[0]["id"] if existing else str(uuid.uuid4())
    vector = None if existing else ctx.svc.embedder.passages([f"{old['title']}. {statement}"])[0]
    props = {
        "id": new_id, "kind": "Finding", "title": old["title"], "statement": statement, "content_hash": chash,
        "scope_keys": scope_keys, "confidence": old["confidence"], "confidence_basis": "computed",
        "support_count": 1, "contradict_count": 0, "status": "active", "needs_review": False,
        "created_by": ctx.agent_id, "run_id": ctx.run_id, "data_version": ctx.data_version,
        "source_trust": "system", "embedding": vector, "embedding_model": ctx.svc.embedder.model_name,
        "access_count": 0, "verify_template": old["template"], "verify_params_json": old["params"],
        "verify_select_json": old["select"], "observed_value": value, "tolerance": old["tolerance"],
    }

    def work(tx: ManagedTransaction) -> None:
        if not existing:
            tx.run(
                """
                MATCH (old:Knowledge {id: $old_id}), (r:Run:Ops {id: $run_id})-[:BY]->(a:Agent:Ops)
                CREATE (n:Knowledge:Finding)
                SET n = $props, n.created_at = datetime(), n.valid_from = datetime(), n.last_confirmed_at = datetime(),
                    n.expires_at = datetime() + duration({days: $ttl})
                CREATE (a)-[:AUTHORED]->(n), (r)-[:PRODUCED]->(n)
                WITH old, n
                CALL (old, n) { MATCH (old)-[:ABOUT]->(t) MERGE (n)-[:ABOUT]->(t) }
                """, old_id=old["id"], run_id=ctx.run_id, props=props,
                ttl=ctx.reg.node_types["Finding"].ttl_days or 30).consume()
        tx.run(
            """
            MATCH (old:Knowledge {id: $old_id}), (n:Knowledge {id: $new_id}), (e:AnalysisResult {cache_key: $result_id})
            MERGE (n)-[:SUPPORTED_BY]->(e)
            CREATE (n)-[:SUPERSEDES {reason: $reason, at: datetime()}]->(old)
            SET old.status = 'superseded', old.valid_to = datetime(), old.expired_at = datetime()
            """, old_id=old["id"], new_id=new_id, result_id=result_id,
            reason=f"reverify: {column} changed from {old['observed']:g} to {value:g}").consume()

    ctx.db.write_tx(work, metadata=ctx.md())
    return new_id


class GcOps(Args):
    older_than_days: int = Field(default=30, ge=1, le=3650, description="Age threshold for ToolCalls and Claims")
    dry_run: bool = Field(default=False, description="Only count what would be deleted")


_GC = {
    "tool_calls": """
        MATCH (c:ToolCall) WHERE c.started_at < datetime() - duration({days: $days})
          AND NOT EXISTS { (c)<-[:SUPPORTED_BY]-() }""",
    "claims": """
        MATCH (c:Claim)-[:OF_TASK]->(t:Task)
        WHERE c.lease_until < datetime() - duration({days: $days})
          AND (t.status IN ['done', 'failed'] OR c.key <> t.id + '#' + toString(t.attempts - 1))""",
    "analysis_results": """
        MATCH (c:AnalysisResult) WHERE c.expires_at < datetime() - duration({days: $days})
          AND NOT EXISTS { (c)<-[:SUPPORTED_BY]-() }""",
}


@tool("curation", CURATOR, writes=True)
def gc_ops(ctx: Ctx, args: GcOps) -> Out:
    """Delete operational exhaust older than older_than_days: ToolCalls (counts rolled up onto their Run
    first), Claims of finished tasks, and expired AnalysisResults. Anything cited as evidence is kept and
    knowledge is never deleted."""
    params = {"days": args.older_than_days}
    counts = {name: ctx.db.read(match + " RETURN count(c) AS n", params, metadata=ctx.md())[0]["n"]
              for name, match in _GC.items()}
    if not args.dry_run:
        ctx.db.write("""MATCH (r:Run)-[:HAS_CALL]->(c:ToolCall)
                        WHERE c.started_at < datetime() - duration({days: $days})
                          AND NOT EXISTS { (c)<-[:SUPPORTED_BY]-() }
                        WITH r, count(c) AS n SET r.gc_tool_calls = coalesce(r.gc_tool_calls, 0) + n""",
                     params, metadata=ctx.md(), timeout=ctx.settings.curate_timeout_s)
        for match in _GC.values():
            ctx.db.autocommit(f"{match} CALL (c) {{ DETACH DELETE c }} IN TRANSACTIONS OF 5000 ROWS", params,
                              metadata=ctx.md())
    return Out({"dry_run": args.dry_run, "deleted" if not args.dry_run else "would_delete": counts},
               rows=sum(counts.values()), outcome="gc")


class NoArgs(Args):
    pass


@tool("curation", CURATOR)
def audit_invariants(ctx: Ctx, args: NoArgs) -> Out:
    """Check the rules Community Edition cannot enforce: provenance on knowledge, computed evidence on active
    Findings, labels/types outside the registry, ABOUT targets, evidence chains, layer labels, required fields."""
    reg = ctx.reg
    checks = {
        "knowledge_without_provenance": """
            MATCH (k:Knowledge) WHERE NOT k:Review
              AND (NOT EXISTS { (:Run)-[:PRODUCED]->(k) } OR NOT EXISTS { (:Agent)-[:AUTHORED]->(k) })
            RETURN k.id AS id""",
        "active_findings_without_computed_evidence": """
            MATCH (k:Knowledge:Finding {status: 'active'}) WHERE NOT EXISTS { (k)-[:SUPPORTED_BY]->(:Evidence) }
            RETURN k.id AS id""",
        "evidence_chains_not_reaching_evidence": """
            MATCH (k:Knowledge {status: 'active'}) WHERE EXISTS { (k)-[:SUPPORTED_BY]->() }
              AND NOT EXISTS { (k)-[:SUPPORTED_BY]->{1,4}(:Evidence) }
            RETURN k.id AS id""",
        "bad_about_targets": """
            MATCH (k:Knowledge)-[:ABOUT]->(t) WHERE none(l IN labels(t) WHERE l IN $about)
            RETURN k.id AS id""",
        "knowledge_missing_required": """
            MATCH (k:Knowledge) WHERE NOT k:Review
              AND (k.title IS NULL OR k.statement IS NULL OR k.status IS NULL OR k.confidence IS NULL
                   OR k.kind IS NULL OR k.created_by IS NULL OR NOT k.status IN $statuses)
            RETURN k.id AS id""",
        "nodes_without_one_layer_label": """
            MATCH (n) WHERE size([l IN labels(n) WHERE l IN $layers]) <> 1
            RETURN coalesce(n.id, n.key, elementId(n)) AS id""",
        "unregistered_labels": """
            CALL db.labels() YIELD label WHERE NOT label IN $labels RETURN label AS id""",
        "unregistered_relationship_types": """
            CALL db.relationshipTypes() YIELD relationshipType AS t WHERE NOT t IN $rels RETURN t AS id""",
        "multiple_current_dataset_versions": """
            MATCH (d:DatasetVersion {is_current: true}) WITH collect(d.id) AS ids WHERE size(ids) > 1
            UNWIND ids AS id RETURN id""",
    }
    params = {"about": list(ABOUT_TYPES), "layers": list(LAYERS), "labels": sorted(reg.labels),
              "rels": sorted(reg.rel_types), "statuses": list(STATUSES)}

    def work(tx: ManagedTransaction) -> dict[str, Any]:
        out = {}
        for name, query in checks.items():
            ids = [r["id"] for r in tx.run(query + " LIMIT 1000", params)]
            out[name] = {"count": len(ids), "sample": ids[:5]}
        return out

    results = ctx.db.read_tx(work, metadata=ctx.md(), timeout=ctx.settings.curate_timeout_s)
    violations = sum(r["count"] for r in results.values())
    return Out({"ok": violations == 0, "violations": violations, "checks": results}, rows=violations)


@tool("curation", CURATOR, writes=True)
def reopen_stale_tasks(ctx: Ctx, args: ScopedBatch) -> Out:
    """Recover claimed tasks whose lease expired: reopen them, or mark them failed after task_max_attempts."""
    expired = """
        MATCH (t:Task:Ops {status: 'claimed'})<-[:OF_TASK]-(c:Claim)
        WHERE c.key = t.id + '#' + toString(t.attempts - 1) AND c.lease_until < datetime()
          AND ($ids IS NULL OR t.id IN $ids)"""

    def work(tx: ManagedTransaction) -> list[dict[str, Any]]:
        candidates = [r["id"] for r in tx.run(expired + " RETURN t.id AS id LIMIT $limit",
                                              ids=args.ids, limit=args.limit)]
        rows = []
        for task_id in candidates:
            lock(tx, "Task", task_id)  # a concurrent complete_task must not be undone
            rows += tx.run(expired + """
                SET c.released_at = datetime(), t.updated_at = datetime(),
                    t.status = CASE WHEN t.attempts >= $max THEN 'failed' ELSE 'open' END,
                    t.error = CASE WHEN t.attempts >= $max THEN 'lease expired after max attempts' ELSE t.error END
                RETURN t.id AS id, t.status AS status""",
                ids=[task_id], max=ctx.policy_int("task_max_attempts")).data()
        ctx.record(tx, rows=len(rows), outcome="reopened")
        return rows

    rows = ctx.db.write_tx(work, metadata=ctx.md())
    return Out({"reopened": [r["id"] for r in rows if r["status"] == "open"],
                "failed": [r["id"] for r in rows if r["status"] == "failed"]},
               rows=len(rows), outcome="reopened", recorded=True)
