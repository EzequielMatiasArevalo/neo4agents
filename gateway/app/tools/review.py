"""Review tools: critic (or human) verdicts, contradictions, and the human review queue."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from neo4j import ManagedTransaction
from pydantic import Field

from ..catalog import Args, Out, tool
from ..errors import forbidden, invalid
from ..registry import ROLES
from ..runtime import Ctx
from ..text import clean
from .common import KNOWLEDGE_ID, get_knowledge_or_404, knowledge_quota, require_status

DISPUTE_CONFIDENCE = 0.6


class ReviewKnowledge(Args):
    id: str = Field(pattern=KNOWLEDGE_ID)
    verdict: Literal["approve", "reject", "needs_changes"] = Field(
        description="approve: proposed/disputed -> active; reject: -> retracted; needs_changes: flag for review")
    notes: str = Field(min_length=3, max_length=1000, description="Why; cite the evidence ids you checked")


@tool("review", ("critic", "human"), writes=True)
def review_knowledge(ctx: Ctx, args: ReviewKnowledge) -> Out:
    """Give a verdict on another agent's knowledge item after checking its evidence in a clean context.
    Authors cannot review their own items."""
    row = get_knowledge_or_404(ctx, args.id)
    if row["created_by"] == ctx.agent_id:
        raise forbidden("authors cannot review or approve their own knowledge; ask another critic")
    allowed = {"approve": ("proposed", "disputed"), "reject": ("proposed", "disputed", "active"),
               "needs_changes": ("proposed", "disputed", "active")}[args.verdict]
    require_status(row, allowed, args.verdict)
    review_id = str(uuid.uuid4())

    def work(tx: ManagedTransaction) -> dict[str, Any]:
        knowledge_quota(tx, ctx)
        out = tx.run(
            """
            MATCH (k:Knowledge {id: $id})
            MATCH (r:Run:Ops {id: $run_id})-[:BY]->(a:Agent:Ops)
            CREATE (v:Review:Knowledge {id: $review_id, verdict: $verdict, notes: $notes, reviewer: $reviewer,
                    at: datetime(), run_id: $run_id})
            CREATE (v)-[:REVIEWS]->(k), (a)-[:AUTHORED]->(v), (r)-[:PRODUCED]->(v)
            SET k.status = CASE $verdict WHEN 'approve' THEN 'active' WHEN 'reject' THEN 'retracted'
                                ELSE k.status END,
                k.needs_review = $verdict = 'needs_changes',
                k.review_reason = CASE $verdict WHEN 'needs_changes' THEN 'critic: needs changes'
                                       WHEN 'reject' THEN 'rejected by review' ELSE null END,
                k.last_confirmed_at = CASE $verdict WHEN 'approve' THEN datetime() ELSE k.last_confirmed_at END,
                k.expired_at = CASE $verdict WHEN 'reject' THEN datetime() ELSE k.expired_at END,
                k.valid_to = CASE $verdict WHEN 'reject' THEN datetime() ELSE k.valid_to END
            RETURN k.status AS status
            """, id=args.id, run_id=ctx.run_id, review_id=review_id, verdict=args.verdict,
            notes=clean(args.notes), reviewer=ctx.agent_id).single().data()
        ctx.record(tx, rows=1, outcome=args.verdict, target_id=args.id)
        return out

    out = ctx.db.write_tx(work, metadata=ctx.md())
    return Out({"review_id": review_id, "id": args.id, "verdict": args.verdict, "status": out["status"]},
               rows=1, outcome=args.verdict, target_id=args.id, recorded=True)


class ReportContradiction(Args):
    id: str = Field(pattern=KNOWLEDGE_ID, description="The item that contradicts")
    other_id: str = Field(pattern=KNOWLEDGE_ID, description="The item it contradicts")
    notes: str = Field(min_length=3, max_length=500)


@tool("review", ("critic",), writes=True)
def report_contradiction(ctx: Ctx, args: ReportContradiction) -> Out:
    """Record that two knowledge items contradict each other. Nothing is overwritten; when both have
    confidence >= 0.6 both become disputed until a review settles it."""
    if args.id == args.other_id:
        raise invalid("an item cannot contradict itself")
    for knowledge_id in (args.id, args.other_id):
        require_status(get_knowledge_or_404(ctx, knowledge_id), ("active", "proposed", "disputed"), "dispute")

    def work(tx: ManagedTransaction) -> dict[str, Any]:
        knowledge_quota(tx, ctx)
        out = tx.run(
            """
            MATCH (a:Knowledge {id: $a}), (b:Knowledge {id: $b})
            OPTIONAL MATCH (a)-[existing:CONTRADICTS]-(b)
            WITH a, b, existing IS NOT NULL AS known
            MERGE (a)-[c:CONTRADICTS]->(b)
            ON CREATE SET c.detected_by = $agent_id, c.at = datetime(), c.notes = $notes
            WITH a, b, known, a.confidence >= $threshold AND b.confidence >= $threshold AS dispute
            FOREACH (k IN CASE WHEN known THEN [] ELSE [a, b] END |
              SET k.contradict_count = coalesce(k.contradict_count, 0) + 1)
            FOREACH (k IN CASE WHEN dispute THEN [a, b] ELSE [] END | SET k.status = 'disputed')
            RETURN a.status AS status, b.status AS other_status, known
            """, a=args.id, b=args.other_id, agent_id=ctx.agent_id, notes=clean(args.notes),
            threshold=DISPUTE_CONFIDENCE).single().data()
        ctx.record(tx, rows=1, outcome="contradiction", target_id=args.id)
        return out

    out = ctx.db.write_tx(work, metadata=ctx.md())
    return Out({"id": args.id, "status": out["status"], "other_id": args.other_id,
                "other_status": out["other_status"], "already_reported": out["known"]},
               rows=1, outcome="contradiction", target_id=args.id, recorded=True)


class FlagForHuman(Args):
    id: str = Field(pattern=KNOWLEDGE_ID)
    reason: str = Field(min_length=3, max_length=300)


@tool("review", ROLES, writes=True)
def flag_for_human(ctx: Ctx, args: FlagForHuman) -> Out:
    """Put a knowledge item on the human review queue (suspicious, harmful or high-impact content)."""
    get_knowledge_or_404(ctx, args.id)

    def work(tx: ManagedTransaction) -> None:
        knowledge_quota(tx, ctx)
        tx.run("""MATCH (k:Knowledge {id: $id})
                  SET k.needs_review = true, k.review_reason = left('flagged: ' + $reason, 300)""",
               id=args.id, reason=clean(args.reason)).consume()
        ctx.record(tx, rows=1, outcome="flagged", target_id=args.id)

    ctx.db.write_tx(work, metadata=ctx.md())
    return Out({"id": args.id, "needs_review": True}, rows=1, outcome="flagged", target_id=args.id, recorded=True)
