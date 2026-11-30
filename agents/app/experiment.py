"""KB benefit experiment (contract section 7): the same task list in arm A (no knowledge tools, no template
cache) and arm B (shared knowledge base), tagged with arm and experiment, compared from what the graph recorded.

Both arms share one database here; the rigorous variant (one volume per arm restored from the same dump) is
described in docs/build-notes/agents.md."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .agents import AgentSystem, AskResult
from .fixtures import Fixtures, load_fixtures
from .runs import open_run
from .tools.gateway_tools import invoke


@dataclass(frozen=True)
class Task:
    id: str
    kind: str  # new | overlap | trap
    question: str


def build_tasks(fx: Fixtures, seed: int) -> list[Task]:
    """10 tasks: 4 new, 5 overlapping (paraphrases), 1 trap (same department, window shifted by one week).
    The seed shifts the picked entities so a fresh experiment does not start from an earlier one's knowledge."""
    d1, d2 = fx.departments[(1 + 2 * seed) % len(fx.departments)], fx.departments[(2 + 2 * seed) % len(fx.departments)]
    p1 = fx.product_types[(1 + seed) % len(fx.product_types)]
    c = [fx.customers[(3 + 3 * seed + k) % len(fx.customers)] for k in range(3)]
    w, s = fx.window, fx.shifted

    def trend(dept: str, window: tuple[str, str]) -> str:
        return f"Analyse the sales trend of department {dept} for {window[0]} to {window[1]} versus the previous weeks."

    return [
        Task("t01", "new", trend(d1, w)),
        Task("t02", "new", f"Forecast demand for product type {p1} for the next four weeks."),
        Task("t03", "new", f"Recommend articles for customer {c[0]}."),
        Task("t04", "overlap", f"How did department {d1} sell from {w[0]} to {w[1]} compared with the weeks before? "
                               f"Give the trend."),
        Task("t05", "overlap", f"Which articles should we recommend next week to customer {c[1]}?"),
        Task("t06", "overlap", f"What is the demand outlook (forecast) for product type {p1}?"),
        Task("t07", "new", trend(d2, w)),
        Task("t08", "trap", trend(d1, s)),
        Task("t09", "overlap", f"Recommend articles for customer {c[2]}."),
        Task("t10", "overlap", f"Give me the sales trend of department {d2} between {w[0]} to {w[1]}."),
    ]


RUN_METRICS = """
MATCH (r:Run:Ops) WHERE r.experiment = $experiment
OPTIONAL MATCH (r)-[:HAS_CALL]->(c:ToolCall)
WITH r, count(c) AS calls, count(CASE WHEN c.cache_hit THEN 1 END) AS hits
OPTIONAL MATCH (r)-[:USED]->(u)
WITH r, calls, hits, count(DISTINCT u) AS used
OPTIONAL MATCH (r)-[:PRODUCED]->(p)
RETURN r.thread_id AS thread, r.arm AS arm, r.role AS role, r.status AS status, r.tokens_in AS tokens_in,
       r.tokens_out AS tokens_out, r.cache_read_tokens AS cache_read, calls, hits, used,
       count(DISTINCT p) AS produced, duration.inSeconds(r.started_at, r.ended_at).milliseconds AS ms
"""

METRICS = ("tokens_in", "tokens_out", "cache_read", "calls", "hits", "used", "produced")


@dataclass
class TaskRow:
    task: Task
    arm: str
    answer: str
    ml_calls: int
    graph: dict[str, int] = field(default_factory=dict)  # summed over the run tree, read from the graph
    latency_ms: int = 0
    runs: int = 0


def read_back(system: AgentSystem, experiment: str) -> list[dict[str, Any]]:
    with open_run(system.gateway, role="curator", agent_id=system.settings.agent_id("harness"), model=None,
                  goal=f"harness: read back experiment {experiment}") as h:
        rows = invoke(system.gateway, h, "run_readonly_cypher",
                      {"cypher": RUN_METRICS, "params": {"experiment": experiment}})["result"]["rows"]
        h.answer = f"{len(rows)} runs"
    return rows


def run_experiment(system: AgentSystem, arms: list[str], *, seed: int = 1, experiment: str | None = None,
                   echo: Callable[[str], None] = print) -> dict[str, Any]:
    experiment = experiment or f"exp-{uuid.uuid4().hex[:8]}"
    fx = load_fixtures(system)
    tasks = build_tasks(fx, seed)
    echo(f"experiment {experiment}: {len(tasks)} tasks x arms {'+'.join(arms)}, data version {fx.data_version}, "
         f"window {fx.window[0]}..{fx.window[1]}, seed {seed}")
    echo(f"knowledge base at start: {_kb_brief(system)}")
    results: dict[tuple[str, str], TaskRow] = {}
    for arm in arms:
        for task in tasks:
            r: AskResult = system.ask(task.question, thread_id=f"{experiment}-{arm}-{task.id}", arm=arm,
                                      experiment=experiment)
            ml_calls = sum(1 for s in r.steps if s["service"] == "ml")
            results[(arm, task.id)] = TaskRow(task, arm, r.answer, ml_calls)
            echo(f"  [{arm}] {task.id} {task.kind:<7} {len(r.steps):>2} steps {r.latency_ms:>6} ms  "
                 f"{r.answer.splitlines()[0][:110] if r.answer else ''}")
    for row in read_back(system, experiment):
        arm, task_id = row["arm"], row["thread"].rsplit("-", 1)[-1]
        if (arm, task_id) not in results:
            continue
        tr = results[(arm, task_id)]
        for key in METRICS:
            tr.graph[key] = tr.graph.get(key, 0) + int(row[key] or 0)
        tr.runs += 1
        if row["role"] == "supervisor":
            tr.latency_ms = int(row["ms"] or 0)
    report = _report(experiment, arms, tasks, results, fx)
    for line in report["lines"]:
        echo(line)
    return report


def _kb_brief(system: AgentSystem) -> str:
    with open_run(system.gateway, role="curator", agent_id=system.settings.agent_id("harness"), model=None,
                  goal="harness: knowledge base size") as h:
        stats = invoke(system.gateway, h, "kb_stats", {})["result"]
        h.answer = "kb_stats"
    return f"knowledge by status {stats['knowledge']['by_status']}, template cache entries {stats['cache']['entries']}"


def _report(experiment: str, arms: list[str], tasks: list[Task], results: dict[tuple[str, str], TaskRow],
            fx: Fixtures) -> dict[str, Any]:
    head = f"{'task':<5}{'kind':<8}" + "".join(
        f"| {arm}: {'tok_in':>7} {'tok_out':>7} {'calls':>5} {'ml':>3} {'hits':>4} {'used':>4} {'wrote':>5} {'ms':>6} "
        for arm in arms)
    lines = ["", "per task (graph read-back; calls = gateway ToolCalls, ml = client-side ml calls)", head]
    totals = {arm: dict.fromkeys((*METRICS, "ml", "ms"), 0) for arm in arms}
    for task in tasks:
        line = f"{task.id:<5}{task.kind:<8}"
        for arm in arms:
            tr = results.get((arm, task.id))
            if tr is None:
                continue
            g = tr.graph
            line += (f"| {arm}: {g.get('tokens_in', 0):>7} {g.get('tokens_out', 0):>7} {g.get('calls', 0):>5} "
                     f"{tr.ml_calls:>3} {g.get('hits', 0):>4} {g.get('used', 0):>4} {g.get('produced', 0):>5} "
                     f"{tr.latency_ms:>6} ")
            for key in METRICS:
                totals[arm][key] += g.get(key, 0)
            totals[arm]["ml"] += tr.ml_calls
            totals[arm]["ms"] += tr.latency_ms
        lines.append(line)
    lines.append("")
    lines.append("totals: " + "; ".join(f"{arm}: " + ", ".join(f"{k} {v}" for k, v in totals[arm].items())
                                        for arm in arms))
    if len(arms) == 2:
        a, b = totals[arms[0]], totals[arms[1]]
        ratio = {k: round(b[k] / a[k], 3) if a[k] else None for k in ("tokens_in", "tokens_out", "calls", "ms")}
        lines.append(f"B/A ratios: {ratio}")
    if "B" in arms:
        curve, running = [], 0
        for n, task in enumerate(tasks, 1):
            running += results[("B", task.id)].graph.get("tokens_in", 0)
            curve.append(f"{task.id}:{running // n}")
        lines.append("arm B learning curve (cumulative mean tokens_in per task): " + " ".join(curve))
        trap = results[("B", "t08")]
        # A wrong reuse would quote the unshifted window; the shifted one's comparison weeks do not include it.
        passed = fx.shifted[0] in trap.answer and fx.window[0] not in trap.answer
        verdict = "passed: recomputed for the asked window" if passed else "FAILED: answered from other knowledge"
        lines.append(f"staleness trap t08 (window {fx.shifted[0]}..{fx.shifted[1]}): {verdict}")
    return {"experiment": experiment, "totals": totals, "lines": lines,
            "tasks": [{"id": t.id, "kind": t.kind, "question": t.question} for t in tasks],
            "rows": {f"{arm}:{tid}": {"graph": tr.graph, "ml_calls": tr.ml_calls, "latency_ms": tr.latency_ms,
                                      "runs": tr.runs} for (arm, tid), tr in results.items()}}
