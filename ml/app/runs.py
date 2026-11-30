"""AnalyticsRun lifecycle: one node per step execution, exactly one current run per algo."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .db import DataVersion, Graph

START = """
CREATE (r:AnalyticsRun:Derived:Evidence {
  id: $id, algo: $algo, params_json: $params_json, data_version: $data_version, as_of: $as_of,
  started_at: datetime(), status: 'running', is_current: false})"""

SUCCEED = """
MATCH (r:AnalyticsRun {id: $id})
SET r.status = 'succeeded', r.finished_at = datetime(), r.compute_ms = $compute_ms,
    r.summary = $summary, r.params_json = $params_json
WITH r
OPTIONAL MATCH (old:AnalyticsRun {algo: r.algo, is_current: true}) WHERE old <> r
SET old.is_current = false
WITH DISTINCT r
SET r.is_current = true"""

FAIL = """
MATCH (r:AnalyticsRun {id: $id})
SET r.status = 'failed', r.finished_at = datetime(), r.compute_ms = $compute_ms, r.summary = $summary"""

CURRENT = """
MATCH (r:AnalyticsRun {algo: $algo, is_current: true})
RETURN r.id AS id, r.as_of AS as_of, r.data_version AS data_version, r.params_json AS params_json"""


@dataclass
class Run:
    id: str
    algo: str
    as_of: date
    data_version: str
    params: dict[str, Any]
    summary: dict[str, Any] = field(default_factory=dict)


@contextmanager
def analytics_run(graph: Graph, algo: str, version: DataVersion, params: dict[str, Any],
                  as_of: date | None = None) -> Iterator[Run]:
    """Record a running AnalyticsRun, then mark it succeeded (and current) or failed."""
    run = Run(f"{algo}-{uuid.uuid4().hex[:12]}", algo, as_of or version.max_event_date, version.id, params)
    graph.query(START, id=run.id, algo=algo, params_json=json.dumps(params, sort_keys=True),
                data_version=version.id, as_of=run.as_of)
    started = time.monotonic()
    try:
        yield run
    except BaseException as exc:
        graph.query(FAIL, id=run.id, compute_ms=int((time.monotonic() - started) * 1000),
                    summary=f"{type(exc).__name__}: {exc}"[:2000])
        raise
    graph.query(SUCCEED, id=run.id, compute_ms=int((time.monotonic() - started) * 1000),
                summary=json.dumps(run.summary, sort_keys=True, default=str),
                params_json=json.dumps(run.params, sort_keys=True, default=str))


def current_run(graph: Graph, algo: str) -> dict[str, Any] | None:
    rows = graph.query(CURRENT, algo=algo)
    return rows[0] if rows else None
