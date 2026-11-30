"""Blackboard tasks. Enqueue is idempotent by dedup_key = sha256(kind + params + data_version); a claim
is atomic because Claim.key = task_id#attempt is unique, so of two racing claimers exactly one commits."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from neo4j import ManagedTransaction
from neo4j.exceptions import ConstraintError
from pydantic import Field, field_validator

from ..catalog import Args, Out, tool
from ..errors import conflict, forbidden, not_found, quota
from ..registry import ROLES
from ..runtime import Ctx
from ..text import canonical_json, clean, sha256
from .common import lock

KIND = r"^[a-z][a-z0-9_]{1,40}$"
TASK_ID = r"^[A-Za-z0-9\-]{8,64}$"
CLAIM_RETRIES = 5


class EnqueueTask(Args):
    kind: str = Field(pattern=KIND, description="Capability needed, e.g. forecast_series, analyse_segment")
    params: dict[str, Any] = Field(default_factory=dict, description="What exactly to do (JSON, <= 4000 chars)")
    priority: int = Field(default=5, ge=0, le=9, description="9 = most urgent")

    @field_validator("params")
    @classmethod
    def _size(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(canonical_json(value)) > 4000:
            raise ValueError("params must serialise to at most 4000 characters")
        return value


@tool("task", ROLES, writes=True)
def enqueue_task(ctx: Ctx, args: EnqueueTask) -> Out:
    """Post work to the shared blackboard. Idempotent: the same kind and params on the same data version
    return the existing task (with its status and result_ref) instead of creating a duplicate."""
    params_json = canonical_json(args.params)
    dedup_key = sha256("task", args.kind, params_json, ctx.data_version)
    task_id = str(uuid.uuid4())
    limit = ctx.policy_int("max_tasks_per_run")

    def work(tx: ManagedTransaction) -> dict[str, Any]:
        row = tx.run(
            """
            MERGE (t:Task:Ops {dedup_key: $dedup_key})
            ON CREATE SET t.id = $task_id, t.kind = $kind, t.params_json = $params_json, t.priority = $priority,
                          t.status = 'open', t.attempts = 0, t.created_by = $agent_id, t.run_id = $run_id,
                          t.created_at = datetime(), t.updated_at = datetime(), t.data_version = $dv
            RETURN t.id AS id, t.status AS status, t.result_ref AS result_ref, t.attempts AS attempts,
                   t.id = $task_id AS created
            """, dedup_key=dedup_key, task_id=task_id, kind=args.kind, params_json=params_json,
            priority=args.priority, agent_id=ctx.agent_id, run_id=ctx.run_id, dv=ctx.data_version).single().data()
        if row["created"]:
            lock(tx, "Run", ctx.run_id)
            used = tx.run("""MATCH (r:Run:Ops {id: $run_id}) SET r.tasks_created = coalesce(r.tasks_created, 0) + 1
                             RETURN r.tasks_created AS n""", run_id=ctx.run_id).single()["n"]
            if used > limit:
                raise quota(f"this run reached its limit of {limit} new tasks")
        ctx.record(tx, rows=1, outcome="created" if row["created"] else "existing", target_id=row["id"])
        return row

    row = ctx.db.write_tx(work, metadata=ctx.md())
    outcome = "created" if row["created"] else "existing"
    return Out({"task_id": row["id"], "created": row["created"], "status": row["status"],
                "result_ref": row["result_ref"], "attempts": row["attempts"]},
               rows=1, outcome=outcome, target_id=row["id"], recorded=True)


class ClaimTask(Args):
    kinds: list[str] | None = Field(default=None, max_length=10, description="Task kinds you can do")
    task_id: str | None = Field(default=None, pattern=TASK_ID, description="Claim this task only")

    @field_validator("kinds")
    @classmethod
    def _kinds(cls, value: list[str] | None) -> list[str] | None:
        if value and not all(re.fullmatch(KIND, k) for k in value):
            raise ValueError("kinds must match " + KIND)
        return value


@tool("task", ROLES, writes=True)
def claim_task(ctx: Ctx, args: ClaimTask) -> Out:
    """Take the highest-priority open task (optionally of given kinds, or one task by id) with a lease of
    task_lease_minutes. Atomic: concurrent claimers never get the same task. Returns task null if none."""
    lease = ctx.policy_int("task_lease_minutes")

    def work(tx: ManagedTransaction) -> dict[str, Any] | None:
        skip: list[str] = []
        record = None
        while record is None and len(skip) < CLAIM_RETRIES:
            candidate = tx.run(
                """
                MATCH (t:Task:Ops {status: 'open'})
                WHERE ($task_id IS NULL OR t.id = $task_id) AND ($kinds IS NULL OR t.kind IN $kinds)
                  AND NOT t.id IN $skip
                RETURN t.id AS id ORDER BY t.priority DESC, t.created_at ASC LIMIT 1
                """, task_id=args.task_id, kinds=args.kinds, skip=skip).single()
            if candidate is None:
                break
            lock(tx, "Task", candidate["id"])
            # The Claim key uses the attempt count read after the lock; the unique key is the backstop.
            record = tx.run(
                """
                MATCH (t:Task:Ops {id: $id}) WHERE t.status = 'open'
                CREATE (c:Claim:Ops {key: t.id + '#' + toString(t.attempts), agent_id: $agent_id, run_id: $run_id,
                        claimed_at: datetime(), lease_until: datetime() + duration({minutes: $lease})})
                CREATE (c)-[:OF_TASK]->(t)
                SET t.status = 'claimed', t.attempts = t.attempts + 1, t.updated_at = datetime()
                RETURN t.id AS task_id, t.kind AS kind, t.params_json AS params_json, t.priority AS priority,
                       t.attempts AS attempt, c.lease_until AS lease_until
                """, id=candidate["id"], agent_id=ctx.agent_id, run_id=ctx.run_id, lease=lease).single()
            skip.append(candidate["id"])
        ctx.record(tx, rows=0 if record is None else 1, outcome="claimed" if record else "none",
                   target_id=record["task_id"] if record else None)
        return None if record is None else record.data()

    for _ in range(CLAIM_RETRIES):
        try:
            task = ctx.db.write_tx(work, metadata=ctx.md())
            break
        except ConstraintError:
            continue  # another agent claimed that task first; try the next one
    else:
        raise conflict("tasks are being claimed concurrently; retry")
    if task is None:
        return Out({"task": None, "hint": "no open task matches"}, outcome="none", recorded=True)
    task["lease_until"] = task["lease_until"].isoformat()
    task["data"] = {"params": json.loads(task.pop("params_json") or "{}")}
    return Out({"task": task}, rows=1, outcome="claimed", target_id=task["task_id"], recorded=True)


class CompleteTask(Args):
    task_id: str = Field(pattern=TASK_ID)
    result_ref: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_:#.\-]{1,128}$",
                                   description="Id of the node holding the result (knowledge id, result_id ...)")
    summary: str | None = Field(default=None, max_length=500)


class FailTask(Args):
    task_id: str = Field(pattern=TASK_ID)
    error: str = Field(min_length=3, max_length=500)
    retry: bool = Field(default=True, description="Reopen for another attempt (until task_max_attempts)")


def _finish(ctx: Ctx, task_id: str, set_clause: str, params: dict[str, Any], outcome: str) -> dict[str, Any]:
    def work(tx: ManagedTransaction) -> dict[str, Any]:
        lock(tx, "Task", task_id)
        row = tx.run(
            """
            MATCH (t:Task:Ops {id: $task_id})
            OPTIONAL MATCH (c:Claim)-[:OF_TASK]->(t) WHERE c.key = t.id + '#' + toString(t.attempts - 1)
            RETURN t.status AS status, c.agent_id AS holder
            """, task_id=task_id).single()
        if row is None:
            raise not_found(f"task {task_id} does not exist")
        if row["status"] != "claimed":
            raise conflict(f"task {task_id} is {row['status']}, not claimed")
        if row["holder"] != ctx.agent_id:
            raise forbidden(f"task {task_id} is claimed by another agent")
        out = tx.run(
            f"""
            MATCH (t:Task:Ops {{id: $task_id}})<-[:OF_TASK]-(c:Claim)
            WHERE c.key = t.id + '#' + toString(t.attempts - 1)
            SET c.released_at = datetime(), t.updated_at = datetime(), {set_clause}
            RETURN t.status AS status, t.attempts AS attempts
            """, task_id=task_id, **params).single().data()
        ctx.record(tx, rows=1, outcome=outcome, target_id=task_id)
        return out

    return ctx.db.write_tx(work, metadata=ctx.md())


@tool("task", ROLES, writes=True)
def complete_task(ctx: Ctx, args: CompleteTask) -> Out:
    """Mark a task you claimed as done and point to its result (a node id), so requesters can reuse it."""
    out = _finish(ctx, args.task_id, "t.status = 'done', t.result_ref = $ref, t.summary = $summary",
                  {"ref": args.result_ref, "summary": clean(args.summary) if args.summary else None}, "done")
    return Out({"task_id": args.task_id, **out}, rows=1, outcome="done", target_id=args.task_id, recorded=True)


@tool("task", ROLES, writes=True)
def fail_task(ctx: Ctx, args: FailTask) -> Out:
    """Report that a task you claimed failed. It is reopened for another attempt unless retry is false or
    task_max_attempts is reached."""
    out = _finish(ctx, args.task_id,
                  "t.error = $error, t.status = CASE WHEN $retry AND t.attempts < $max THEN 'open' ELSE 'failed' END",
                  {"error": clean(args.error), "retry": args.retry, "max": ctx.policy_int("task_max_attempts")},
                  "failed")
    return Out({"task_id": args.task_id, **out}, rows=1, outcome="failed", target_id=args.task_id, recorded=True)
