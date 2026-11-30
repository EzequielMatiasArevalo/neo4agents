"""python -m app.cli ask|demo|curate|work|experiment — each prints a compact trace."""

from __future__ import annotations

import argparse
import json
import sys

from .agents import AgentSystem
from .config import load_settings
from .demo import print_result, run_demo
from .experiment import run_experiment
from .worker import work


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    ask = sub.add_parser("ask", help="ask the supervisor one question")
    ask.add_argument("question")
    ask.add_argument("--thread", help="continue this supervisor thread")
    ask.add_argument("--arm", choices=["A", "B"], help="A = without the shared knowledge base")
    ask.add_argument("--json", action="store_true", help="print the full result as JSON")
    sub.add_parser("demo", help="scripted scenario: knowledge written by one agent, reused by another")
    sub.add_parser("curate", help="one curator maintenance pass")
    w = sub.add_parser("work", help="claim and execute queued tasks")
    w.add_argument("--max", type=int, default=5, help="maximum number of tasks")
    exp = sub.add_parser("experiment", help="KB benefit experiment")
    exp.add_argument("--arm", choices=["A", "B", "both"], default="both")
    exp.add_argument("--seed", type=int, default=1, help="shifts the picked departments, product types, customers")
    exp.add_argument("--id", help="experiment id (default: random)")
    args = parser.parse_args(argv)

    settings = load_settings()
    print(f"[agents] LLM_MODE={settings.llm_mode} models={sorted(set(settings.models.values()))}", file=sys.stderr)
    system = AgentSystem.open(settings)
    try:
        if args.command == "ask":
            result = system.ask(args.question, thread_id=args.thread, arm=args.arm)
            if args.json:
                print(json.dumps(result.as_dict(), indent=2))
            else:
                print_result(print, "ask", result)
        elif args.command == "demo":
            run_demo(system)
        elif args.command == "curate":
            ctx = system.curate()
            print(f"curator run {ctx.run_id}  usage {ctx.usage.as_dict()}")
            for step in ctx.trace:
                print("  " + step.line())
            print(ctx.answer)
        elif args.command == "work":
            worker, outcomes = work(system, max_tasks=args.max)
            print(f"worker run {worker.run_id}")
            for step in worker.trace:
                print("  " + step.line())
            for o in outcomes:
                print(f"task {o.task_id} {o.kind}: {o.status} (run {o.run_id}, result_ref {o.result_ref})")
            if not outcomes:
                print("no open task")
        else:
            arms = ["A", "B"] if args.arm == "both" else [args.arm]
            run_experiment(system, arms, seed=args.seed, experiment=args.id)
    finally:
        system.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
