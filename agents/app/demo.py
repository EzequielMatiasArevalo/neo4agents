"""Scripted multi-step scenario: knowledge written by one agent is reused by another.

1. the analyst records a verified trend Finding (and a Hypothesis when the change is large);
2. the forecaster records a demand-outlook Finding backed by a Forecast node;
3. the recommender chooses a strategy on EvalRun evidence and records it as a Decision;
4. the same trend question again: the supervisor answers from the analyst's Finding (USED edge, no recompute);
5. another customer: the recommender follows the recorded Decision instead of re-comparing strategies;
6. a forecast is queued on the blackboard and 7. a worker claims and executes it;
8. the critic reviews what is still proposed (e.g. the analyst's Hypothesis); 9. knowledge base statistics."""

from __future__ import annotations

import uuid
from collections.abc import Callable

from .agents import AgentSystem, AskResult
from .fixtures import load_fixtures
from .runs import Step, open_run
from .tools.gateway_tools import invoke
from .worker import work


def print_result(echo: Callable[[str], None], title: str, r: AskResult) -> None:
    echo(f"\n== {title}")
    echo(f"   run {r.run_id}  thread {r.thread_id}  {r.latency_ms} ms  usage {r.usage}")
    for s in r.steps:
        echo("   " + Step(**s).line())
    for line in r.answer.splitlines():
        echo(f"   > {line}")


def run_demo(system: AgentSystem, echo: Callable[[str], None] = print) -> None:
    fx = load_fixtures(system)
    thread = f"demo-{uuid.uuid4().hex[:8]}"
    # Rank 0 and the last ranks are reserved for the demo; experiment seeds pick ranks in between.
    dept, ptype, queued_type = fx.departments[0], fx.product_types[0], fx.product_types[-1]
    w = fx.window
    echo(f"demo on data version {fx.data_version}: department {dept}, product types {ptype}/{queued_type}, "
         f"window {w[0]}..{w[1]}")
    steps = [
        ("1 analyst records a trend Finding",
         f"Analyse the sales trend of department {dept} for {w[0]} to {w[1]} versus the previous weeks."),
        ("2 forecaster records an outlook Finding",
         f"Forecast demand for product type {ptype} for the next four weeks."),
        ("3 recommender records its strategy Decision", f"Recommend articles for customer {fx.customers[0]}."),
        ("4 supervisor reuses the analyst's Finding",
         f"How did department {dept} sell from {w[0]} to {w[1]} compared with the weeks before?"),
        ("5 recommender reuses the strategy Decision", f"Recommend articles for customer {fx.customers[1]}."),
        ("6 supervisor queues background work",
         f"Queue a demand forecast for product type {queued_type} in the background."),
    ]
    for title, question in steps:
        print_result(echo, title, system.ask(question, thread_id=thread))

    worker, outcomes = work(system, max_tasks=3)
    echo(f"\n== 7 worker claims and executes queued tasks (run {worker.run_id})")
    for s in worker.trace:
        echo("   " + s.line())
    for o in outcomes:
        echo(f"   task {o.task_id} {o.kind}: {o.status}, result_ref {o.result_ref}")

    print_result(echo, "8 critic reviews proposed knowledge",
                 system.ask("Review the knowledge that is waiting for review.", thread_id=thread))

    with open_run(system.gateway, role="curator", agent_id=system.settings.agent_id("harness"), model=None,
                  goal="harness: demo summary") as h:
        stats = invoke(system.gateway, h, "kb_stats", {})["result"]
        h.answer = "kb_stats"
    echo("\n== 9 knowledge base")
    echo(f"   knowledge by status {stats['knowledge']['by_status']}, by kind {stats['knowledge']['by_kind']}")
    echo(f"   template cache hit rate {stats['cache']['hit_rate']}, cross-agent reuse rate "
         f"{stats['reuse']['cross_agent_reuse_rate']}, runs {stats['reuse']['runs']}, tasks {stats['tasks']}")
