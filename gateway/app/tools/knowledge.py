"""Knowledge writes. Every record_* call runs the seven-step pipeline:
(1) Pydantic validation, (2) registry check, (3) referential check, (4) policy check (kill switch in the
dispatcher, per-run quota, confidence > 0.8 needs computed evidence), (5) text hygiene, (6) dedup
(exact content_hash -> reinforce or revive; cosine >= 0.92 with same kind and scope -> reinforce; else add),
(7) one transaction for the node, its provenance edges and the ToolCall."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from neo4j import ManagedTransaction
from neo4j.exceptions import ConstraintError
from pydantic import Field

from ..catalog import Args, Out, tool
from ..errors import conflict, forbidden, invalid
from ..registry import KIND_WRITERS, ROLES
from ..runtime import Ctx
from ..text import (
    canonical_json,
    claim_signature,
    clean,
    content_hash,
    identifier,
    instruction_like,
    mentions_customer,
)
from .common import (
    KNOWLEDGE_ID,
    AboutRef,
    EvidenceRef,
    check_refs,
    get_knowledge_or_404,
    knowledge_exists,
    knowledge_quota,
    link_refs,
    run_template,
    select_value,
    within,
)

DUP_COSINE = 0.92
SIMILAR_COSINE = 0.80
REINFORCEABLE = ("active", "proposed", "disputed")
REVIVABLE = ("expired",)
MAX_TOLERANCE = 0.1  # a wider relative tolerance would let almost any observed_value pass verification


class KnowledgeIn(Args):
    title: str = Field(min_length=3, max_length=120)
    statement: str = Field(min_length=10, max_length=500, description="One self-contained claim, <= 500 chars")
    confidence: float = Field(ge=0, le=1, description="> 0.8 requires computed evidence")
    confidence_basis: Literal["computed", "llm_inferred", "human"] = "llm_inferred"
    about: list[AboutRef] = Field(default_factory=list, max_length=10,
                                  description="Scope: articles, product types, departments, index groups, segments. "
                                              "Empty = global. Never individual customers")
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=10)


class VerifySpec(Args):
    template: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$", description="Query template that recomputes the value")
    params: dict[str, Any] = Field(default_factory=dict)
    column: str = Field(min_length=1, max_length=64, description="Numeric result column holding the value")
    row: int = Field(default=0, ge=0, le=199, description="Row index, when `where` is not given")
    where: dict[str, str | int] | None = Field(default=None, max_length=3,
                                               description="Pick the row whose columns equal these values")


class FindingIn(KnowledgeIn):
    verify: VerifySpec = Field(description="How the gateway (and later the curator) recomputes observed_value")
    observed_value: float = Field(allow_inf_nan=False)
    tolerance: float = Field(default=0.02, ge=0, le=MAX_TOLERANCE,
                             description="Relative tolerance for verification and re-verification")


class InsightIn(KnowledgeIn):
    scope: Literal["article", "product_type", "department", "index_group", "segment", "global"] = "global"
    derived_from: list[str] = Field(default_factory=list, max_length=20, description="Knowledge ids generalised")


class HypothesisIn(KnowledgeIn):
    test_plan: str | None = Field(default=None, max_length=500)


class DecisionIn(KnowledgeIn):
    alternatives: list[str] = Field(default_factory=list, max_length=5)
    based_on: list[str] = Field(default_factory=list, max_length=20, description="Knowledge ids the choice rests on")


class ProcedureIn(KnowledgeIn):
    trigger_condition: str = Field(min_length=5, max_length=300, description="When to apply it")
    steps: list[str] = Field(min_length=1, max_length=10)


@dataclass
class Draft:
    kind: str
    args: KnowledgeIn
    extra: dict[str, Any] = field(default_factory=dict)
    links: dict[str, list[str]] = field(default_factory=dict)  # rel type -> knowledge ids
    extra_text: str = ""
    verified_evidence: list[EvidenceRef] = field(default_factory=list)
    verification: dict[str, Any] | None = None


def record(ctx: Ctx, draft: Draft) -> Out:
    args, kind = draft.args, draft.kind
    # (2) registry: the role must be allowed to write this node type.
    spec = ctx.reg.node_types.get(kind)
    if spec is None or ctx.role not in spec.writable_by:
        raise forbidden(f"role {ctx.role} may not write {kind}")
    # (5) hygiene first, so every later step sees the cleaned text.
    title, statement = clean(args.title), clean(args.statement)
    if len(statement) < 10 or len(title) < 3:
        raise invalid("title or statement is (nearly) empty after removing control characters and markup")
    text = f"{title}\n{statement}\n{draft.extra_text}"
    if mentions_customer(text):
        raise invalid("knowledge about individual customers is not allowed; scope it to articles, types, "
                      "departments, index groups, segments or global")
    flagged = instruction_like(text)
    # (3) referential checks.
    evidence = [*args.evidence, *draft.verified_evidence]
    found = check_refs(ctx, evidence) if evidence else {}
    if args.about:
        check_refs(ctx, args.about)
    linked = [i for ids in draft.links.values() for i in ids]
    missing = sorted(set(linked) - set(knowledge_exists(ctx, linked))) if linked else []
    if missing:
        raise invalid(f"linked knowledge ids do not exist: {', '.join(missing[:5])}")
    # (4) policy.
    computed = any(found.values())
    if args.confidence_basis == "human" and ctx.role != "human":
        raise forbidden("confidence_basis 'human' is reserved for human reviewers")
    if args.confidence_basis == "computed" and not computed:
        raise invalid("confidence_basis 'computed' needs computed evidence: cite an AnalysisResult (run_template "
                      "result_id), a run_template/run_readonly_cypher ToolCall, an EvalRun, Forecast or AnalyticsRun")
    if args.confidence > 0.8 and not computed:
        raise invalid("confidence > 0.8 needs computed evidence; cite one or lower the confidence")
    status = "active" if computed and not flagged else "proposed"
    # (6) dedup.
    scope_keys = sorted({f"{ref.type}:{ref.id}" for ref in args.about})
    chash = content_hash(kind, statement, scope_keys)
    item = {"title": title, "statement": statement, "scope_keys": scope_keys, "content_hash": chash,
            "status": status, "flagged": flagged, "computed": computed, "evidence": evidence}
    try:
        return _dedup_and_write(ctx, draft, item)
    except ConstraintError:  # a concurrent writer created the same statement: now it is an exact hit
        return _dedup_and_write(ctx, draft, item)


def _dedup_and_write(ctx: Ctx, draft: Draft, item: dict[str, Any]) -> Out:
    kind = draft.kind
    existing = ctx.db.read("MATCH (k:Knowledge {content_hash: $h}) RETURN k.id AS id, k.status AS status",
                           {"h": item["content_hash"]}, metadata=ctx.md())
    if existing:
        hit = existing[0]
        if hit["status"] in REINFORCEABLE:
            return _reinforce(ctx, draft, item, hit["id"], "reinforced", None)
        if hit["status"] in REVIVABLE:
            return _reinforce(ctx, draft, item, hit["id"], "revived", None)
        raise conflict(f"this exact statement exists as {hit['id']} with status {hit['status']}; it cannot be "
                       f"re-asserted. Cite or supersede it, or ask a critic to review it")
    vector = ctx.svc.embedder.passages([f"{item['title']}. {item['statement']}"])[0]
    neighbours = ctx.db.read(
        """
        CYPHER 25 MATCH (k:Knowledge)
        SEARCH k IN (VECTOR INDEX knowledge_vec FOR $vec
                     WHERE k.kind = $kind AND k.status IN ['active', 'proposed', 'disputed'] LIMIT 5) SCORE AS score
        RETURN k.id AS id, 2 * score - 1 AS cosine, coalesce(k.scope_keys, []) AS scope_keys,
               k.statement AS statement
        ORDER BY cosine DESC
        """, {"vec": vector, "kind": kind}, metadata=ctx.md())
    signature = claim_signature(item["statement"])
    similar = []
    for n in neighbours:
        if n["cosine"] < SIMILAR_COSINE:
            continue
        same_claim = claim_signature(n["statement"]) == signature
        if n["cosine"] >= DUP_COSINE and same_claim and sorted(n["scope_keys"]) == item["scope_keys"]:
            return _reinforce(ctx, draft, item, n["id"], "reinforced", round(n["cosine"], 4))
        similar.append({"id": n["id"], "cosine": round(n["cosine"], 3),
                        **({} if same_claim else {"note": "numbers or direction differ: possible contradiction"})})
    return _create(ctx, draft, item, vector, similar)


def _create(ctx: Ctx, draft: Draft, item: dict[str, Any], vector: list[float],
            similar: list[dict[str, Any]]) -> Out:
    kind, args = draft.kind, draft.args
    knowledge_id = str(uuid.uuid4())
    ttl = ctx.reg.node_types[kind].ttl_days
    review_reason = "instruction-like text" if item["flagged"] else None
    props = {
        "id": knowledge_id, "kind": kind, "title": item["title"], "statement": item["statement"],
        "content_hash": item["content_hash"], "scope_keys": item["scope_keys"], "confidence": args.confidence,
        "confidence_basis": args.confidence_basis, "support_count": 1, "contradict_count": 0,
        "status": item["status"], "needs_review": item["flagged"], "review_reason": review_reason,
        "created_by": ctx.agent_id, "run_id": ctx.run_id, "data_version": ctx.data_version,
        "source_trust": "human" if ctx.role == "human" else ("system" if ctx.role == "curator" else "agent"),
        "embedding": vector, "embedding_model": ctx.svc.embedder.model_name, "access_count": 0, **draft.extra,
    }

    def work(tx: ManagedTransaction) -> None:
        knowledge_quota(tx, ctx)
        tx.run(
            f"""
            MATCH (r:Run:Ops {{id: $run_id}})-[:BY]->(a:Agent:Ops)
            CREATE (k:Knowledge:{identifier(kind)})
            SET k = $props, k.created_at = datetime(), k.valid_from = datetime(), k.last_confirmed_at = datetime(),
                k.expires_at = CASE WHEN $ttl IS NULL THEN null ELSE datetime() + duration({{days: $ttl}}) END
            CREATE (a)-[:AUTHORED]->(k), (r)-[:PRODUCED]->(k)
            """, run_id=ctx.run_id, props=props, ttl=ttl).consume()
        link_refs(tx, ctx, knowledge_id, "SUPPORTED_BY", item["evidence"])
        link_refs(tx, ctx, knowledge_id, "ABOUT", args.about)
        for rel, ids in draft.links.items():
            tx.run(f"""MATCH (k:Knowledge {{id: $kid}}) UNWIND $ids AS id MATCH (o:Knowledge {{id: id}})
                       MERGE (k)-[:{identifier(rel)}]->(o)""", kid=knowledge_id, ids=ids).consume()
        ctx.record(tx, rows=1, outcome="created", target_id=knowledge_id)

    ctx.db.write_tx(work, metadata=ctx.md())
    result: dict[str, Any] = {"action": "created", "id": knowledge_id, "kind": kind, "status": item["status"]}
    if item["flagged"]:
        result.update(needs_review=True, review_reason=review_reason)
    elif item["status"] == "proposed":
        result["hint"] = "stays proposed until computed evidence is linked or a critic approves it"
    if similar:
        result["similar"] = similar
    if draft.verification:
        result["verification"] = draft.verification
    return Out(result, rows=1, outcome="created", target_id=knowledge_id, recorded=True)


def _reinforce(ctx: Ctx, draft: Draft, item: dict[str, Any], knowledge_id: str, action: str,
               cosine: float | None) -> Out:
    ttl = ctx.reg.node_types[draft.kind].ttl_days

    def work(tx: ManagedTransaction) -> dict[str, Any]:
        knowledge_quota(tx, ctx)
        row = tx.run(
            """
            MATCH (k:Knowledge {id: $id})
            WITH k, k.status AS before
            SET k.support_count = coalesce(k.support_count, 0) + 1, k.last_confirmed_at = datetime(),
                k.expires_at = CASE WHEN $ttl IS NULL THEN k.expires_at ELSE datetime() + duration({days: $ttl}) END,
                k.confidence = CASE WHEN $computed AND $confidence > k.confidence THEN $confidence ELSE k.confidence END
            WITH k, before, before = 'expired' AS revive
            SET k.status = CASE
                  WHEN revive THEN $status
                  WHEN before = 'proposed' AND $computed AND NOT coalesce(k.needs_review, false) THEN 'active'
                  ELSE before END,
                k.expired_at = CASE WHEN revive THEN null ELSE k.expired_at END,
                k.valid_to = CASE WHEN revive THEN null ELSE k.valid_to END,
                k.data_version = CASE WHEN revive THEN $data_version ELSE k.data_version END,
                k.needs_review = CASE WHEN revive THEN $flagged ELSE k.needs_review END
            RETURN k.status AS status, k.support_count AS support
            """, id=knowledge_id, ttl=ttl, computed=item["computed"], confidence=draft.args.confidence,
            status=item["status"], data_version=ctx.data_version, flagged=item["flagged"]).single().data()
        link_refs(tx, ctx, knowledge_id, "SUPPORTED_BY", item["evidence"])
        ctx.record(tx, rows=1, outcome=action, target_id=knowledge_id)
        return row

    row = ctx.db.write_tx(work, metadata=ctx.md())
    result = {"action": action, "id": knowledge_id, "kind": draft.kind, "status": row["status"],
              "support": row["support"]}
    if cosine is not None:
        result["matched_by"] = f"near-duplicate (cosine {cosine})"
    else:
        result["matched_by"] = "identical statement and scope"
    if draft.verification:
        result["verification"] = draft.verification
    return Out(result, rows=1, outcome=action, target_id=knowledge_id, recorded=True)


# --- record_* tools ---------------------------------------------------------------------------------

@tool("knowledge_write", KIND_WRITERS["Finding"], writes=True)
def record_finding(ctx: Ctx, args: FindingIn) -> Out:
    """Record an atomic, computed, re-verifiable observation (e.g. a sales total, a metric). The gateway runs
    `verify` (a query template) now: if the value matches observed_value within tolerance the Finding is
    active with the cached result as evidence; otherwise the write is rejected with the actual value.
    Identical or near-identical findings reinforce the existing one instead of duplicating it."""
    v = args.verify
    result = run_template(ctx, v.template, v.params)
    value = select_value(result, v.column, v.row, v.where)
    if not within(value, args.observed_value, args.tolerance):
        raise invalid(f"verify: {v.template}.{v.column} is {value:g} on data version {ctx.data_version}, "
                      f"not {args.observed_value:g} (tolerance {args.tolerance:g}); correct observed_value")
    select = {"column": v.column, **({"where": v.where} if v.where else {"row": v.row})}
    draft = Draft(
        "Finding", args,
        extra={"verify_template": v.template, "verify_params_json": canonical_json(v.params),
               "verify_select_json": canonical_json(select), "observed_value": args.observed_value,
               "tolerance": args.tolerance},
        verified_evidence=[EvidenceRef(type="AnalysisResult", id=result["result_id"])],
        verification={"template": v.template, "value": value, "result_id": result["result_id"],
                      "cache_hit": result["cache_hit"]})
    return record(ctx, draft)


@tool("knowledge_write", KIND_WRITERS["Insight"], writes=True)
def record_insight(ctx: Ctx, args: InsightIn) -> Out:
    """Record a generalisation over several findings (cite them in derived_from and evidence). Active only
    with computed evidence or after a critic's approval."""
    return record(ctx, Draft("Insight", args, extra={"scope": args.scope},
                             links={"DERIVED_FROM": args.derived_from}))


@tool("knowledge_write", KIND_WRITERS["Hypothesis"], writes=True)
def record_hypothesis(ctx: Ctx, args: HypothesisIn) -> Out:
    """Record an unverified conjecture with an optional test plan, so others can test it instead of
    re-deriving it. Stays proposed unless computed evidence is cited."""
    return record(ctx, Draft("Hypothesis", args, extra={"test_plan": clean(args.test_plan or "") or None,
                                                         "outcome": "open"}, extra_text=args.test_plan or ""))


@tool("knowledge_write", KIND_WRITERS["Decision"], writes=True)
def record_decision(ctx: Ctx, args: DecisionIn) -> Out:
    """Record a choice (plan, routing, strategy) with its alternatives and the knowledge it is based on."""
    alternatives = [clean(a)[:200] for a in args.alternatives if clean(a)]
    return record(ctx, Draft("Decision", args, extra={"alternatives_json": canonical_json(alternatives)},
                             links={"BASED_ON": args.based_on}, extra_text="\n".join(alternatives)))


@tool("knowledge_write", KIND_WRITERS["Procedure"], writes=True)
def record_procedure(ctx: Ctx, args: ProcedureIn) -> Out:
    """Record a reusable how-to: when trigger_condition holds, do these steps. Stays proposed until reviewed
    or backed by computed evidence."""
    steps = [clean(s)[:200] for s in args.steps if clean(s)]
    trigger = clean(args.trigger_condition)
    return record(ctx, Draft("Procedure", args, extra={"trigger_condition": trigger,
                                                        "steps_json": canonical_json(steps)},
                             extra_text="\n".join([trigger, *steps])))


# --- links ---------------------------------------------------------------------------------------

class LinkEvidence(Args):
    id: str = Field(pattern=KNOWLEDGE_ID)
    evidence: list[EvidenceRef] = Field(min_length=1, max_length=10)


@tool("knowledge_write", ROLES, writes=True)
def link_evidence(ctx: Ctx, args: LinkEvidence) -> Out:
    """Attach more evidence to a knowledge item you authored (critics and curators may link to any item).
    Linking computed evidence activates a proposed item that is not waiting for review."""
    row = get_knowledge_or_404(ctx, args.id)
    if row["created_by"] != ctx.agent_id and ctx.role not in ("critic", "curator", "human"):
        raise forbidden("only the author, a critic or a curator may link evidence to this item")
    if row["status"] not in REINFORCEABLE:
        raise conflict(f"knowledge {args.id} is {row['status']}; evidence can only be added to active, proposed "
                       f"or disputed items")
    if any(ref.type in KIND_WRITERS and ref.id == args.id for ref in args.evidence):
        raise invalid("an item cannot be its own evidence")
    found = check_refs(ctx, args.evidence)
    computed = any(found.values())

    def work(tx: ManagedTransaction) -> dict[str, Any]:
        knowledge_quota(tx, ctx)
        link_refs(tx, ctx, args.id, "SUPPORTED_BY", args.evidence)
        out = tx.run("""MATCH (k:Knowledge {id: $id})
                        SET k.status = CASE WHEN $computed AND k.status = 'proposed'
                                            AND NOT coalesce(k.needs_review, false) THEN 'active' ELSE k.status END
                        RETURN k.status AS status""", id=args.id, computed=computed).single().data()
        ctx.record(tx, rows=len(args.evidence), outcome="linked", target_id=args.id)
        return out

    out = ctx.db.write_tx(work, metadata=ctx.md())
    return Out({"id": args.id, "linked": len(args.evidence), "computed": computed, "status": out["status"]},
               rows=len(args.evidence), outcome="linked", target_id=args.id, recorded=True)


class MarkUsed(Args):
    ids: list[str] = Field(min_length=1, max_length=20)
    helpful: bool | None = Field(default=None, description="Did the item help with this run's goal?")


@tool("knowledge_write", ROLES, writes=True)
def mark_used(ctx: Ctx, args: MarkUsed) -> Out:
    """Record that this run used knowledge items (call it for every item that informed your answer).
    This drives reuse metrics and retrieval ranking."""
    ids = list(dict.fromkeys(args.ids))

    def work(tx: ManagedTransaction) -> list[str]:
        marked = [r["id"] for r in tx.run(
            """
            MATCH (r:Run:Ops {id: $run_id})
            UNWIND $ids AS id
            MATCH (k:Knowledge {id: id}) WHERE NOT k:Review
            MERGE (r)-[u:USED]->(k) ON CREATE SET u.at = datetime()
            SET u.helpful = $helpful, k.access_count = coalesce(k.access_count, 0) + 1,
                k.last_accessed_at = datetime()
            RETURN k.id AS id
            """, run_id=ctx.run_id, ids=ids, helpful=args.helpful)]
        ctx.record(tx, rows=len(marked), outcome="used")
        return marked

    marked = ctx.db.write_tx(work, metadata=ctx.md())
    missing = [i for i in ids if i not in marked]
    return Out({"marked": len(marked), **({"missing": missing} if missing else {})}, rows=len(marked),
               outcome="used", recorded=True)
