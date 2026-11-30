"""Destructive end-to-end tests: fresh load, repair, ingest. They only run against a throwaway
Neo4j (scripts/etl-scratch-test.sh sets ETL_SCRATCH=1), never against the shared stack."""

from __future__ import annotations

from datetime import date

import pytest

from etl.config import TEST_END, TRAIN_END, VAL_END, Settings
from etl.graph import Graph, domain_counts
from etl.load import dataset_versions, ingest, load
from etl.verify import verify

from .conftest import SCRATCH

pytestmark = pytest.mark.skipif(not SCRATCH, reason="needs a throwaway Neo4j (make test-etl-scratch)")


def _assert_verified(settings: Settings) -> None:
    failed = [check for check in verify(settings) if check.status == "FAIL"]
    assert not failed, failed


def _current(graph: Graph) -> dict:
    return next(v for v in dataset_versions(graph) if v["is_current"])


def test_1_fresh_load(settings: Settings, graph: Graph, manifest: dict) -> None:
    assert graph.scalar("MATCH (n) RETURN count(n)") == 0, "the scratch database must start empty"
    summary = load(settings)
    print("fresh load:", summary["timings"], summary["purchases"])
    assert summary["purchases"]["created"] == manifest["files"]["import/purchases_train.parquet"]["rows"]
    assert _current(graph)["id"] == "hm-0d-2020-09-07"
    _assert_verified(settings)


def test_2_load_repairs_missing_and_extra_purchases(settings: Settings, graph: Graph) -> None:
    before = domain_counts(graph)
    graph.query("MATCH ()-[r:PURCHASED {date: date('2020-03-03')}]->() DELETE r")
    graph.query(
        "MATCH (c:Customer) WITH c LIMIT 1 MATCH (a:Article) WITH c, a LIMIT 1 "
        "CREATE (c)-[:PURCHASED {date: date('2020-05-05'), price: 0.01, channel: 1}]->(a)"
    )
    assert any(check.status == "FAIL" for check in verify(settings))
    summary = load(settings)
    assert summary["purchases"]["dates_reloaded"] == 2
    assert domain_counts(graph) == before
    _assert_verified(settings)


def test_3_ingest_validation_week(settings: Settings, graph: Graph, manifest: dict) -> None:
    train = domain_counts(graph)
    summary = ingest(settings, VAL_END)
    after = domain_counts(graph)
    val_rows = manifest["files"]["holdout/val.parquet"]["rows"]
    assert summary["purchases"]["created"] == val_rows
    assert after["relationships"]["PURCHASED"] == train["relationships"]["PURCHASED"] + val_rows
    assert after["nodes"]["WeeklySales"] > train["nodes"]["WeeklySales"]
    assert after["nodes"]["Customer"] == train["nodes"]["Customer"]
    versions = dataset_versions(graph)
    assert [(v["id"], v["is_current"]) for v in versions] == [("hm-0d-2020-09-07", False), ("hm-0d-2020-09-14", True)]
    assert graph.scalar("MATCH ()-[r:PURCHASED]->() RETURN max(r.date)").to_native() == VAL_END
    # Monday-to-Sunday weeks: the week of 2020-09-07 is complete on the 13th, the next one is not yet.
    assert graph.scalar("MATCH (w:WeeklySales) RETURN max(w.week_start)").to_native() == date(2020, 9, 7)
    _assert_verified(settings)


def test_4_ingest_and_load_are_idempotent_after_ingest(settings: Settings, graph: Graph) -> None:
    before = domain_counts(graph)
    again = ingest(settings, VAL_END)
    assert again["purchases"]["created"] == again["purchases"]["deleted"] == 0
    reloaded = load(settings)
    assert reloaded["purchases"]["created"] == 0
    assert reloaded["current_version"] == "hm-0d-2020-09-14"
    assert domain_counts(graph) == before
    _assert_verified(settings)


def test_5_ingest_refuses_to_go_backwards_or_past_the_hold_out(settings: Settings, graph: Graph) -> None:
    with pytest.raises(ValueError, match="backwards"):
        ingest(settings, date(2020, 9, 10))
    with pytest.raises(ValueError, match="--through"):
        ingest(settings, date(2020, 9, 22))
    with pytest.raises(ValueError, match="--through"):
        ingest(settings, TRAIN_END)


def test_6_ingest_test_week(settings: Settings, graph: Graph, manifest: dict) -> None:
    summary = ingest(settings, TEST_END)
    assert summary["purchases"]["created"] == manifest["files"]["holdout/test.parquet"]["rows"]
    assert _current(graph)["id"] == "hm-0d-2020-09-21"
    assert graph.scalar("MATCH (v:DatasetVersion) RETURN count(v)") == 3
    _assert_verified(settings)
