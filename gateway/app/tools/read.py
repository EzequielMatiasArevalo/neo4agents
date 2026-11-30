"""Read tools available to every role."""

from __future__ import annotations

import json
from typing import Any, Literal

from neo4j import ManagedTransaction
from pydantic import Field

from ..catalog import Args, Out, tool
from ..db import jsonable
from ..errors import not_found
from ..registry import KINDS, LAYERS, ROLES, STATUSES, Registry
from ..runtime import Ctx
from .common import DATA_NOTICE, KNOWLEDGE_BRIEF, KNOWLEDGE_ID, brief, evidence_refs
from .common import run_template as execute

HIDDEN_PROPS = {"embedding", "text_embedding", "fastrp"}


class NoArgs(Args):
    pass


@tool("read", ROLES)
def get_schema_digest(ctx: Ctx, args: NoArgs) -> Out:
    """Compact, stable description of the graph: node types with keys and properties per layer,
    relationship types, query templates and knowledge enums. Read once at the start of a run."""
    return Out({"version": ctx.reg.version, "fingerprint": ctx.reg.fingerprint[:12], "digest": _digest(ctx.reg)})


_DIGESTS: dict[tuple[int, str], str] = {}


def _digest(reg: Registry) -> str:
    """Rendered once per (schema version, registry fingerprint): byte-stable for prompt caching."""
    key = (reg.version, reg.fingerprint)
    if key not in _DIGESTS:
        _DIGESTS.clear()
        _DIGESTS[key] = _render(reg)
    return _DIGESTS[key]


def _props(names: set[str]) -> str:
    return " ".join(sorted(p for p in names if p not in HIDDEN_PROPS))


def _render(reg: Registry) -> str:
    lines = [f"schema v{reg.version} registry {reg.fingerprint[:12]}",
             "NODES label key: required | optional (vector properties omitted)"]
    kinds = [reg.node_types[k] for k in KINDS if k in reg.node_types]
    common_req = set.intersection(*(set(t.required) for t in kinds)) if kinds else set()
    common_opt = set.intersection(*(set(t.optional) for t in kinds)) if kinds else set()
    for layer in LAYERS:
        lines.append(f"[{layer}]")
        if layer == "Knowledge" and kinds:
            lines.append(f"(every kind) id: {_props(common_req)} | {_props(common_opt)}")
        for t in sorted((t for t in reg.node_types.values() if t.layer == layer), key=lambda t: t.name):
            if t.name in KINDS:
                extra = set(t.required) - common_req | set(t.optional) - common_opt
                lines.append(f"{t.name} id: (every kind) {_props(extra)}".rstrip())
            else:
                lines.append(f"{t.name} {t.key}: {_props(set(t.required))} | {_props(set(t.optional))}".rstrip(" |"))
    lines.append("RELATIONSHIPS")
    for r in sorted(reg.rel_types.values(), key=lambda r: r.name):
        props = f" {{{','.join(sorted(r.properties))}}}" if r.properties else ""
        lines.append(f"(:{'|'.join(sorted(r.from_labels))})-[:{r.name}{props}]->(:{'|'.join(sorted(r.to_labels))})")
    lines.append("TEMPLATES name(params; * = required)")
    for q in sorted(reg.templates.values(), key=lambda q: q.name):
        required = set(q.params_schema.get("required", []))
        params = ",".join(f"{p}{'*' if p in required else ''}" for p in sorted(q.params_schema.get("properties", {})))
        lines.append(f"{q.name}({params})")
    lines.append(f"KNOWLEDGE kinds {'|'.join(KINDS)}; status {'|'.join(STATUSES)}")
    lines.append("Every node has one layer label. Dates are DATE, timestamps DATETIME, ids are strings.")
    return "\n".join(lines)


class GetKnowledge(Args):
    id: str = Field(pattern=KNOWLEDGE_ID)


@tool("read", ROLES)
def get_knowledge(ctx: Ctx, args: GetKnowledge) -> Out:
    """Full record of one knowledge item by id: status, confidence, provenance, evidence, scope, reviews,
    supersession and contradiction links. Use after search_knowledge when you need the details."""
    rows = ctx.db.read(
        f"""
        MATCH (k:Knowledge {{id: $id}}) WHERE NOT k:Review
        CALL (k) {{ OPTIONAL MATCH (k)-[:SUPPORTED_BY]->(e)
                    RETURN collect([labels(e), coalesce(e.id, e.key, e.cache_key)])[..20] AS ev }}
        CALL (k) {{ OPTIONAL MATCH (rv:Review)-[:REVIEWS]->(k)
                    RETURN collect(rv{{.id, .verdict, .reviewer, .at, .notes}})[..10] AS reviews }}
        CALL (k) {{ OPTIONAL MATCH (k)-[:SUPERSEDES]->(o) RETURN collect(o.id) AS supersedes }}
        CALL (k) {{ OPTIONAL MATCH (n)-[:SUPERSEDES]->(k) RETURN collect(n.id) AS superseded_by }}
        CALL (k) {{ OPTIONAL MATCH (k)-[:CONTRADICTS]-(c) RETURN collect(DISTINCT c.id) AS contradicts }}
        CALL (k) {{ OPTIONAL MATCH (k)-[:DERIVED_FROM|BASED_ON]->(d) RETURN collect(d.id) AS derived_from }}
        RETURN {KNOWLEDGE_BRIEF}, ev, reviews, supersedes, superseded_by, contradicts, derived_from,
               k{{.review_reason, .valid_from, .valid_to, .expires_at, .expired_at, .last_confirmed_at, .run_id,
                  .source_trust, .verify_template, .verify_params_json, .verify_select_json, .observed_value,
                  .tolerance, .scope, .test_plan, .outcome, .alternatives_json, .trigger_condition, .steps_json,
                  .access_count}} AS more
        """, {"id": args.id}, metadata=ctx.md())
    if not rows:
        raise not_found(f"knowledge {args.id} does not exist")
    row = rows[0]
    item = brief({**row, "evidence": evidence_refs(row["ev"])}, ctx.data_version)
    more = {k: v for k, v in row["more"].items() if v is not None}
    for key in ("valid_from", "valid_to", "expires_at", "expired_at", "last_confirmed_at"):
        if key in more:
            more[key] = more[key].isoformat()
    for key in ("verify_params_json", "verify_select_json", "alternatives_json", "steps_json"):
        if key in more:
            more[key[:-5]] = json.loads(more.pop(key))
    reviews = [{**r, "at": r["at"].isoformat() if r.get("at") else None, "data": {"notes": r.pop("notes", None)}}
               for r in row["reviews"]]
    item.update({"details": more, "reviews": reviews, "supersedes": row["supersedes"],
                 "superseded_by": row["superseded_by"], "contradicts": row["contradicts"],
                 "derived_from": row["derived_from"]})
    return Out({"item": item, "data_notice": DATA_NOTICE}, rows=1, target_id=args.id)


@tool("read", ROLES)
def list_templates(ctx: Ctx, args: NoArgs) -> Out:
    """List the read-only query templates with their parameters and an example call. Prefer a template
    over ad-hoc Cypher: results are cached and can be cited as computed evidence."""
    items = []
    for q in sorted(ctx.reg.templates.values(), key=lambda q: q.name):
        params = {}
        for name, spec in q.params_schema.get("properties", {}).items():
            params[name] = {k: v for k, v in spec.items() if k in ("type", "enum", "pattern", "default", "description",
                                                                     "minimum", "maximum")}
        items.append({"name": q.name, "description": q.description, "layers": list(q.layers), "params": params,
                      "required": q.params_schema.get("required", []), "example": q.example_params})
    return Out({"templates": items}, rows=len(items))


class RunTemplate(Args):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    params: dict[str, Any] = Field(default_factory=dict, description="Template parameters (see list_templates)")


@tool("read", ROLES)
def run_template(ctx: Ctx, args: RunTemplate) -> Out:
    """Run a named read-only query template. Results are cached per (template, params, data version) and
    shared by all agents. Cite the returned result_id as evidence {type: AnalysisResult, id: result_id}."""
    result = execute(ctx, args.name, args.params)
    return Out(result, rows=result["row_count"], cache_hit=result["cache_hit"], target_id=result["result_id"])


class CustomerProfile(Args):
    customer_id: str = Field(pattern=r"^[0-9a-f]{64}$")


@tool("read", ROLES)
def customer_profile(ctx: Ctx, args: CustomerProfile) -> Out:
    """Profile of one customer for recommendation reasoning: attributes, purchase counts, top product types
    and departments, five most recent articles, segments. Never record knowledge about one customer."""
    rows = ctx.db.read(
        """
        MATCH (c:Customer {customer_id: $id})
        CALL (c) {
          OPTIONAL MATCH (c)-[p:PURCHASED]->(:Article)
          RETURN count(p) AS purchases, max(p.date) AS last_purchase, min(p.date) AS first_purchase
        }
        CALL (c) {
          OPTIONAL MATCH (c)-[:PURCHASED]->(:Article)-[:OF_TYPE]->(t:ProductType)
          WITH t, count(t) AS n WHERE t IS NOT NULL ORDER BY n DESC, t.name LIMIT 5
          RETURN collect({product_type_no: t.product_type_no, name: t.name, units: n}) AS top_types
        }
        CALL (c) {
          OPTIONAL MATCH (c)-[:PURCHASED]->(:Article)-[:IN_DEPARTMENT]->(d:Department)
          WITH d, count(d) AS n WHERE d IS NOT NULL ORDER BY n DESC, d.name LIMIT 3
          RETURN collect({department_no: d.department_no, name: d.name, units: n}) AS top_departments
        }
        CALL (c) {
          OPTIONAL MATCH (c)-[p:PURCHASED]->(a:Article)
          WITH p, a WHERE a IS NOT NULL ORDER BY p.date DESC, a.article_id LIMIT 5
          RETURN collect({article_id: a.article_id, prod_name: a.prod_name, product_type: a.product_type_name,
                          date: p.date}) AS recent
        }
        CALL (c) {
          OPTIONAL MATCH (c)-[:IN_SEGMENT]->(s:Segment)
          RETURN collect({id: s.id, name: s.name, method: s.method})[..5] AS segments
        }
        RETURN c.customer_id AS customer_id, c.age AS age, c.club_member_status AS club_member_status,
               c.fashion_news_frequency AS fashion_news_frequency, purchases, first_purchase, last_purchase,
               top_types, top_departments, recent, [s IN segments WHERE s.id IS NOT NULL] AS segments
        """, {"id": args.customer_id}, metadata=ctx.md())
    if not rows:
        raise not_found(f"customer {args.customer_id} is not in the sampled graph")
    return Out({"profile": jsonable(rows[0]), "data_version": ctx.data_version}, rows=1)


class KbStats(Args):
    experiment: str | None = Field(default=None, max_length=64, description="Restrict run metrics to one experiment")
    arm: str | None = Field(default=None, max_length=16, description="Restrict run metrics to one arm")


@tool("read", ROLES)
def kb_stats(ctx: Ctx, args: KbStats) -> Out:
    """Health and benefit metrics of the shared knowledge base: knowledge by kind and status, review queue,
    stale findings, template cache-hit rate, cross-agent reuse rate, duplicate-work rate, tasks, run totals."""
    p = {"exp": args.experiment, "arm": args.arm, "dv": ctx.data_version}
    run_filter = "($exp IS NULL OR r.experiment = $exp) AND ($arm IS NULL OR r.arm = $arm)"

    def work(tx: ManagedTransaction) -> dict[str, Any]:
        knowledge = tx.run("""
            MATCH (k:Knowledge) WHERE NOT k:Review
            RETURN k.kind AS kind, k.status AS status, count(*) AS n,
                   sum(CASE WHEN k.needs_review THEN 1 ELSE 0 END) AS review,
                   sum(CASE WHEN k.kind = 'Finding' AND k.status = 'active' AND k.data_version <> $dv
                            THEN 1 ELSE 0 END) AS stale""", p).data()
        calls = tx.run(f"""
            MATCH (r:Run:Ops)-[:HAS_CALL]->(c:ToolCall) WHERE {run_filter}
            RETURN sum(CASE WHEN c.tool = 'run_template' AND c.status = 'ok' THEN 1 ELSE 0 END) AS template_calls,
                   sum(CASE WHEN c.tool = 'run_template' AND c.cache_hit THEN 1 ELSE 0 END) AS template_hits,
                   sum(CASE WHEN c.tool STARTS WITH 'record_' AND c.status = 'ok' THEN 1 ELSE 0 END) AS writes,
                   sum(CASE WHEN c.tool STARTS WITH 'record_' AND c.outcome = 'reinforced' THEN 1 ELSE 0 END)
                     AS reinforced,
                   sum(CASE WHEN c.tool = 'enqueue_task' AND c.status = 'ok' THEN 1 ELSE 0 END) AS enqueues,
                   sum(CASE WHEN c.tool = 'enqueue_task' AND c.outcome = 'existing' THEN 1 ELSE 0 END) AS dup_tasks,
                   count(c) AS tool_calls,
                   sum(CASE WHEN c.status <> 'ok' THEN 1 ELSE 0 END) AS failed_calls""", p).single().data()
        runs = tx.run(f"""
            MATCH (r:Run:Ops)-[:BY]->(a:Agent) WHERE {run_filter}
            OPTIONAL MATCH (r)-[:USED]->(k:Knowledge)
            WITH r, a, count(k) AS used, count(CASE WHEN k.created_by <> a.id THEN 1 END) AS foreign
            RETURN count(r) AS runs, sum(CASE WHEN used > 0 THEN 1 ELSE 0 END) AS runs_using_kb,
                   sum(CASE WHEN foreign > 0 THEN 1 ELSE 0 END) AS runs_reusing_others,
                   sum(r.tokens_in) AS tokens_in, sum(r.tokens_out) AS tokens_out,
                   sum(r.cache_read_tokens) AS cache_read_tokens""", p).single().data()
        saved = tx.run("""MATCH (a:AnalysisResult)
                          RETURN count(a) AS entries, sum(coalesce(a.hits, 0)) AS hits,
                                 sum(coalesce(a.hits, 0) * coalesce(a.compute_ms, 0)) AS ms_saved""").single().data()
        tasks = tx.run("MATCH (t:Task:Ops) RETURN t.status AS status, count(*) AS n").data()
        return {"knowledge": knowledge, "calls": calls, "runs": runs, "cache": saved, "tasks": tasks}

    s = ctx.db.read_tx(work, metadata=ctx.md())
    by_status: dict[str, int] = {}
    by_kind: dict[str, dict[str, int]] = {}
    for row in s["knowledge"]:
        by_status[row["status"]] = by_status.get(row["status"], 0) + row["n"]
        by_kind.setdefault(row["kind"], {})[row["status"]] = row["n"]
    c, r = s["calls"], s["runs"]

    def rate(a: int | None, b: int | None) -> float | None:
        return round((a or 0) / b, 4) if b else None

    result = {
        "data_version": ctx.data_version,
        "knowledge": {"by_status": by_status, "by_kind": by_kind,
                      "needs_review": sum(x["review"] for x in s["knowledge"]),
                      "stale_findings": sum(x["stale"] for x in s["knowledge"])},
        "cache": {"template_calls": c["template_calls"], "hit_rate": rate(c["template_hits"], c["template_calls"]),
                  "entries": s["cache"]["entries"], "total_hits": s["cache"]["hits"],
                  "compute_ms_saved": s["cache"]["ms_saved"]},
        "reuse": {"runs": r["runs"], "runs_using_kb": r["runs_using_kb"],
                  "cross_agent_reuse_rate": rate(r["runs_reusing_others"], r["runs"])},
        "duplicate_work_rate": rate((c["reinforced"] or 0) + (c["dup_tasks"] or 0),
                                    (c["writes"] or 0) + (c["enqueues"] or 0)),
        "tasks": {row["status"]: row["n"] for row in s["tasks"]},
        "totals": {"tool_calls": c["tool_calls"], "failed_calls": c["failed_calls"], "tokens_in": r["tokens_in"],
                   "tokens_out": r["tokens_out"], "cache_read_tokens": r["cache_read_tokens"]},
    }
    return Out(result, rows=1)


class ListTasks(Args):
    status: Literal["open", "claimed", "done", "failed"] = "open"
    kind: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,40}$")
    limit: int = Field(default=20, ge=1, le=50)


@tool("read", ROLES)
def list_tasks(ctx: Ctx, args: ListTasks) -> Out:
    """List blackboard tasks by status (default open), highest priority first. Use claim_task to take one."""
    rows = ctx.db.read(
        """
        MATCH (t:Task:Ops {status: $status}) WHERE $kind IS NULL OR t.kind = $kind
        RETURN t.id AS id, t.kind AS kind, t.priority AS priority, t.attempts AS attempts,
               t.params_json AS params_json, t.created_by AS created_by, t.result_ref AS result_ref,
               t.summary AS summary, duration.inSeconds(t.created_at, datetime()).minutes AS age_min
        ORDER BY t.priority DESC, t.created_at ASC LIMIT $limit
        """, args.model_dump(), metadata=ctx.md())
    items = [{**{k: v for k, v in r.items() if k not in ("params_json", "summary") and v is not None},
              "data": {"params": json.loads(r["params_json"] or "{}"), "summary": r["summary"]}} for r in rows]
    return Out({"tasks": items, "data_notice": DATA_NOTICE}, rows=len(items))
