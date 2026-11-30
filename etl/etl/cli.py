"""Command line: python -m etl {schema,prepare,load,ingest,verify,smoke,stats}."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from typing import Any

from .config import Settings


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, default=str))


def _print_checks(checks: list) -> int:
    width = max(len(check.name) for check in checks)
    for check in checks:
        print(f"{check.status:<5} {check.name:<{width}}  {check.detail}")
    tally = {status: sum(check.status == status for check in checks) for status in ("PASS", "INFO", "FAIL")}
    print(f"{tally['PASS']} passed, {tally['FAIL']} failed, {tally['INFO']} informational")
    return 1 if tally["FAIL"] else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="etl", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("schema", help="apply neo4j/init/schema.cypher (idempotent)")
    commands.add_parser("prepare", help="stage the raw H&M files into data/import and data/holdout")
    commands.add_parser("load", help="load the staged train split into Neo4j (idempotent)")
    ingest_parser = commands.add_parser("ingest", help="append hold-out data up to a date")
    ingest_parser.add_argument("--through", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD")
    commands.add_parser("verify", help="row-count and integrity checks of the loaded graph")
    commands.add_parser("smoke", help="runtime checks of Neo4j features the docs could not confirm")
    commands.add_parser("stats", help="node and relationship counts of the Domain layer")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    settings = Settings.from_env()

    # Imports are per command so that `prepare` does not need the driver and vice versa.
    if args.command == "prepare":
        from .prepare import prepare

        _print_json(prepare(settings))
    elif args.command == "schema":
        from .graph import apply_schema, connect

        with connect(settings) as graph:
            _print_json({"command": "schema", "statements": apply_schema(graph, settings.schema_file)})
    elif args.command == "load":
        from .load import load

        _print_json(load(settings))
    elif args.command == "ingest":
        from .load import ingest

        _print_json(ingest(settings, args.through))
    elif args.command == "verify":
        from .verify import verify

        return _print_checks(verify(settings))
    elif args.command == "smoke":
        from .smoke import smoke

        return _print_checks(smoke(settings))
    elif args.command == "stats":
        from .graph import connect, domain_counts
        from .load import dataset_versions

        with connect(settings) as graph:
            _print_json({"versions": dataset_versions(graph), **domain_counts(graph)})
    return 0
