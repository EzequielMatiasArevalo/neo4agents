"""Per-call context, run lifecycle and the tool dispatcher: role check, kill switch, validation, execution
with transaction metadata and timeouts, and a ToolCall audit node for every call."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from neo4j import ManagedTransaction
from neo4j.exceptions import ClientError, Neo4jError, ServiceUnavailable, TransientError
from pydantic import Field, ValidationError

from .catalog import TOOLS, Args
from .config import Settings
from .db import DB
from .embed import Embedder
from .errors import ToolError, conflict, disabled, forbidden, invalid, not_found
from .registry import POLICY_DEFAULTS, ROLES, Registry, RegistryCache
from .text import canonical_json, clean

ID_PATTERN = r"^[A-Za-z0-9_.:\-]{1,64}$"
ARGS_JSON_MAX = 4000
# Tools whose arguments reach Cypher evaluation (ad-hoc query, template params): a database client error
# there is the caller's input, not a gateway fault.
CYPHER_INPUT_TOOLS = ("run_readonly_cypher", "run_template", "record_finding")


@dataclass
class Services:
    settings: Settings
    db: DB
    embedder: Embedder
    registry: RegistryCache


@dataclass
class Ctx:
    svc: Services
    reg: Registry
    tool: str
    run_id: str
    agent_id: str
    role: str
    tool_call_id: str
    started_at: datetime
    t0: float
    data_version: str
    policy: dict[str, Any]
    args_json: str

    @property
    def db(self) -> DB:
        return self.svc.db

    @property
    def settings(self) -> Settings:
        return self.svc.settings

    def md(self) -> dict[str, Any]:
        return {"tool": self.tool, "agent_id": self.agent_id, "run_id": self.run_id,
                "tool_call_id": self.tool_call_id}

    def policy_int(self, key: str) -> int:
        return int(self.policy.get(key, POLICY_DEFAULTS[key]))

    def record(self, tx: ManagedTransaction, *, status: str = "ok", rows: int = 0, cache_hit: bool = False,
               outcome: str | None = None, target_id: str | None = None, error: str | None = None) -> None:
        """Write this call's ToolCall node. Write tools call it inside their own transaction (step 7)."""
        tx.run(
            """
            MATCH (r:Run:Ops {id: $run_id})
            CREATE (c:ToolCall:Ops:Evidence {id: $id, tool: $tool, args_json: $args_json,
                    started_at: datetime($started_at), duration_ms: $duration_ms, status: $status, rows: $rows,
                    cache_hit: $cache_hit, outcome: $outcome, target_id: $target_id, error: $error})
            CREATE (r)-[:HAS_CALL]->(c)
            SET r.tool_calls = coalesce(r.tool_calls, 0) + 1
            """,
            run_id=self.run_id, id=self.tool_call_id, tool=self.tool, args_json=self.args_json,
            started_at=self.started_at.isoformat(), duration_ms=int((time.perf_counter() - self.t0) * 1000),
            status=status, rows=rows, cache_hit=cache_hit, outcome=outcome, target_id=target_id,
            error=error[:500] if error else None,
        ).consume()


# --- runs -----------------------------------------------------------------------------------------

class RunStart(Args):
    goal: str = Field(min_length=1, max_length=2000)
    role: Literal[ROLES]  # type: ignore[valid-type]
    agent_id: str = Field(pattern=ID_PATTERN)
    thread_id: str | None = Field(default=None, max_length=128)
    parent_run_id: str | None = Field(default=None, pattern=ID_PATTERN)
    arm: str | None = Field(default=None, max_length=16)
    experiment: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=64)


class RunEnd(Args):
    status: str = Field(default="completed", pattern=r"^[a-z_]{2,20}$",
                        description="completed, failed or cancelled")
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)
    summary: str | None = Field(default=None, max_length=2000)


def start_run(svc: Services, body: dict[str, Any]) -> dict[str, Any]:
    args = _validate(RunStart, body)
    run_id = str(uuid.uuid4())

    def work(tx: ManagedTransaction) -> dict[str, Any]:
        agent = tx.run(
            """
            MERGE (a:Agent:Ops {id: $agent_id})
            ON CREATE SET a.role = $role, a.model = $model, a.active = true, a.created_at = datetime()
            RETURN a.role AS role, a.active AS active
            """, agent_id=args.agent_id, role=args.role, model=args.model).single()
        if agent["role"] != args.role:
            raise conflict(f"agent {args.agent_id} is registered with role {agent['role']}; use another agent_id")
        if agent["active"] is False:
            raise forbidden(f"agent {args.agent_id} is deactivated")
        parent = args.parent_run_id
        if parent and tx.run("MATCH (p:Run:Ops {id: $id}) RETURN p.id", id=parent).single() is None:
            raise not_found(f"parent_run_id {args.parent_run_id} does not exist")
        tx.run(
            """
            MATCH (a:Agent:Ops {id: $agent_id})
            CREATE (r:Run:Ops {id: $run_id, goal: $goal, role: $role, thread_id: $thread_id, arm: $arm,
                    experiment: $experiment, model: $model, started_at: datetime(), status: 'running',
                    tokens_in: 0, tokens_out: 0, cache_read_tokens: 0, tool_calls: 0, knowledge_writes: 0,
                    tasks_created: 0})
            CREATE (r)-[:BY]->(a)
            WITH r
            OPTIONAL MATCH (p:Run:Ops {id: $parent_run_id})
            FOREACH (_ IN CASE WHEN p IS NULL THEN [] ELSE [1] END | CREATE (p)-[:SPAWNED]->(r))
            """,
            agent_id=args.agent_id, run_id=run_id, goal=clean(args.goal), role=args.role,
            thread_id=args.thread_id, arm=args.arm, experiment=args.experiment, model=args.model,
            parent_run_id=args.parent_run_id,
        ).consume()
        return {"ok": True, "run_id": run_id}

    return svc.db.write_tx(work, metadata={"tool": "runs.start", "agent_id": args.agent_id, "run_id": run_id})


def end_run(svc: Services, run_id: str, body: dict[str, Any]) -> dict[str, Any]:
    args = _validate(RunEnd, body)
    rows = svc.db.write(
        """
        MATCH (r:Run:Ops {id: $run_id})
        WITH r, r.status AS before
        SET r += CASE WHEN before = 'running' THEN {status: $status, ended_at: datetime(), tokens_in: $tokens_in,
                 tokens_out: $tokens_out, cache_read_tokens: $cache_read_tokens, summary: $summary} ELSE {} END
        RETURN before, r.status AS status, r.tool_calls AS tool_calls,
               duration.inSeconds(r.started_at, coalesce(r.ended_at, datetime())).seconds AS duration_s
        """,
        {"run_id": run_id, **args.model_dump(), "summary": clean(args.summary) if args.summary else None},
        metadata={"tool": "runs.end", "run_id": run_id},
    )
    if not rows:
        raise not_found(f"run {run_id} does not exist")
    if rows[0]["before"] != "running":
        raise conflict(f"run {run_id} already ended with status {rows[0]['before']}")
    return {"ok": True, "run_id": run_id, "status": rows[0]["status"], "tool_calls": rows[0]["tool_calls"],
            "duration_s": rows[0]["duration_s"]}


# --- dispatch -------------------------------------------------------------------------------------

def dispatch(svc: Services, name: str, headers: dict[str, str], body: Any) -> tuple[int, dict[str, Any]]:
    tool = TOOLS.get(name)
    if tool is None:
        raise not_found(f"unknown tool {name!r}; GET /tools lists the catalog")
    role, agent_id, run_id = (headers.get(h, "").strip() for h in ("x-agent-role", "x-agent-id", "x-run-id"))
    if not (role and agent_id and run_id):
        raise ToolError(400, "headers X-Agent-Role, X-Agent-Id and X-Run-Id are required; "
                             "start a run with POST /runs/start")
    state = _run_state(svc.db, run_id)
    if state is None:
        raise not_found(f"run {run_id} does not exist; start one with POST /runs/start")
    if state["status"] != "running":
        raise conflict(f"run {run_id} has ended (status {state['status']}); start a new run")
    if state["role"] != role or state["agent_id"] != agent_id:
        raise forbidden("X-Agent-Role / X-Agent-Id do not match the run's role and agent")

    ctx = Ctx(svc=svc, reg=svc.registry.get(), tool=name, run_id=run_id, agent_id=agent_id, role=role,
              tool_call_id=str(uuid.uuid4()), started_at=datetime.now(UTC), t0=time.perf_counter(),
              data_version=state["data_version"] or "none", policy=dict(state["policies"]),
              args_json=canonical_json(body)[:ARGS_JSON_MAX])
    try:
        if role not in tool.roles:
            raise forbidden(f"role {role} may not call {name}; allowed roles: {', '.join(tool.roles)}")
        if tool.writes and ctx.policy.get("writes_enabled", True) is not True:
            raise disabled("writes are disabled by policy (kill switch writes_enabled=false); read tools still work")
        if not isinstance(body, dict):
            raise invalid("the request body must be a JSON object with the tool arguments")
        out = tool.handler(ctx, _validate(tool.model, body))
    except ToolError as exc:
        _record_failure(ctx, "denied" if exc.status in (403, 429, 503) else "error", exc.message)
        raise _with_call_id(exc, ctx.tool_call_id) from None
    except Neo4jError as exc:
        error = _neo4j_error(exc, name)
        _record_failure(ctx, "error", error.message)
        raise _with_call_id(error, ctx.tool_call_id) from None
    except Exception as exc:
        _record_failure(ctx, "error", f"internal error ({type(exc).__name__})")
        raise
    if not out.recorded:
        svc.db.write_tx(lambda tx: ctx.record(tx, rows=out.rows, cache_hit=out.cache_hit, outcome=out.outcome,
                                              target_id=out.target_id), metadata=ctx.md())
    return 200, {"ok": True, "result": out.result, "tool_call_id": ctx.tool_call_id, "cache_hit": out.cache_hit}


class CallError(ToolError):
    def __init__(self, status: int, message: str, tool_call_id: str) -> None:
        super().__init__(status, message)
        self.tool_call_id = tool_call_id


def _with_call_id(exc: ToolError, tool_call_id: str) -> CallError:
    return CallError(exc.status, exc.message, tool_call_id)


def _record_failure(ctx: Ctx, status: str, error: str) -> None:
    try:
        ctx.db.write_tx(lambda tx: ctx.record(tx, status=status, error=error), metadata=ctx.md())
    except Neo4jError:
        pass  # the audit write must not mask the original error


def _neo4j_error(exc: Neo4jError, tool: str) -> ToolError:
    code = exc.code or ""
    message = (exc.message or str(exc)).split("\n")[0][:400]
    if "TransactionTimedOut" in code or "Terminated" in code:
        return ToolError(504, "the query exceeded its time limit; narrow the filters, add LIMIT or use a template")
    if isinstance(exc, (TransientError, ServiceUnavailable)):
        return ToolError(503, f"database temporarily unavailable ({code}); retry shortly")
    if isinstance(exc, ClientError) and tool in CYPHER_INPUT_TOOLS:
        return ToolError(400, f"Cypher error: {message}")
    return ToolError(500, f"database error {code}: {message}")


def _run_state(db: DB, run_id: str) -> dict[str, Any] | None:
    rows = db.read(
        """
        OPTIONAL MATCH (r:Run:Ops {id: $run_id})-[:BY]->(a:Agent:Ops)
        CALL () {
          OPTIONAL MATCH (d:DatasetVersion {is_current: true})
          RETURN d.id AS data_version ORDER BY d.loaded_at DESC LIMIT 1
        }
        CALL () { MATCH (p:Policy:Meta) RETURN collect([p.key, p.value]) AS policies }
        RETURN r.status AS status, r.role AS role, a.id AS agent_id, data_version, policies
        """,
        {"run_id": run_id},
    )
    if not rows or rows[0]["status"] is None:
        return None
    return rows[0]


def _validate[M: Args](model: type[M], body: Any) -> M:
    try:
        return model.model_validate(body if body is not None else {})
    except ValidationError as exc:
        problems = []
        for err in exc.errors()[:6]:
            where = ".".join(str(p) for p in err["loc"]) or "body"
            problems.append(f"{where}: {err['msg']}")
        raise invalid("invalid arguments: " + "; ".join(problems)) from None
