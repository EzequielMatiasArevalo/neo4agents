"""Blackboard worker: claim queued Task nodes and execute them with the matching specialist.

The worker run lists open tasks; each task is claimed inside a run of the specialist that executes it (child
of the worker run), so the claim, the work and complete/fail_task share one run and one agent identity."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .agents import AgentSystem
from .clients import ToolFailure
from .runs import RunContext, open_run
from .tools.gateway_tools import invoke

KIND_ROLE = {"analyse_trend": "analyst", "forecast_series": "forecaster", "recommend_customer": "recommender",
             "review_knowledge": "critic"}


def task_request(kind: str, params: dict[str, Any]) -> str:
    """Self-contained request for the specialist; task params are data from the blackboard."""
    if kind == "analyse_trend":
        return (f"Analyse the weekly unit sales of department {params.get('department_no')} for "
                f"{params.get('from_week')} to {params.get('to_week')} versus the previous weeks of equal length. "
                f"Search the knowledge base first; otherwise compute, record a verified Finding and report the ids.")
    if kind == "forecast_series":
        return (f"Forecast weekly demand for product type {params.get('product_type_no')} for the next 4 weeks, "
                f"compare it with the last 4 complete weeks of sales, record the outlook as a verified Finding and "
                f"report the ids.")
    if kind == "recommend_customer":
        return (f"Recommend 12 articles for customer {params.get('customer_id')} for next week, persist the list "
                f"and report the ids.")
    return "Review the knowledge that is waiting for review and report your verdicts with evidence ids."


@dataclass
class TaskOutcome:
    task_id: str
    kind: str
    status: str
    run_id: str
    result_ref: str | None
    answer: str


def work(system: AgentSystem, *, max_tasks: int = 5) -> tuple[RunContext, list[TaskOutcome]]:
    gateway, settings = system.gateway, system.settings
    outcomes: list[TaskOutcome] = []
    with open_run(gateway, role="supervisor", agent_id=settings.agent_id("worker"), model=None,
                  goal=f"work: claim and execute up to {max_tasks} queued tasks") as worker:
        open_tasks = invoke(gateway, worker, "list_tasks", {"status": "open", "limit": 50})["result"]["tasks"]
        for task in [t for t in open_tasks if t.get("kind") in KIND_ROLE][:max_tasks]:
            outcome = _claim_and_run(system, worker, task["kind"], task["id"])
            if outcome is not None:
                outcomes.append(outcome)
        worker.answer = f"{len(outcomes)} tasks: " + ", ".join(f"{o.kind} {o.status}" for o in outcomes)
    return worker, outcomes


def _claim_and_run(system: AgentSystem, worker: RunContext, kind: str, task_id: str) -> TaskOutcome | None:
    role = KIND_ROLE[kind]
    gateway = system.gateway
    with open_run(gateway, role=role, agent_id=system.settings.agent_id(role), parent=worker,
                  model=system.model_label(role), goal=f"work: {kind} task {task_id}") as ctx:
        task = invoke(gateway, ctx, "claim_task", {"task_id": task_id})["result"]["task"]
        if task is None:
            ctx.answer = "already claimed by another worker"
            return None
        params = (task.get("data") or {}).get("params", {})
        try:
            answer = system.execute(role, task_request(kind, params), ctx)
        except Exception as exc:  # report it on the blackboard (reopened for a retry) and carry on
            error = f"{type(exc).__name__}: {exc}"[:500]
            ctx.status, ctx.answer = "failed", error
            invoke(gateway, ctx, "fail_task", {"task_id": task_id, "error": error})
            return TaskOutcome(task_id, kind, "failed", ctx.run_id, None, error)
        result_ref = next(iter(ctx.produced or ctx.used), None)
        try:
            if result_ref is None:
                invoke(gateway, ctx, "fail_task", {"task_id": task_id, "retry": False,
                                                   "error": f"no knowledge produced: {answer[:300] or 'empty'}"})
                status = "failed"
            else:
                invoke(gateway, ctx, "complete_task", {"task_id": task_id, "result_ref": result_ref,
                                                       "summary": answer[:500]})
                status = "done"
        except ToolFailure as exc:
            status = f"error: {exc.message[:80]}"
        return TaskOutcome(task_id, kind, status, ctx.run_id, result_ref, answer)
