"""Metrics, leak guards and the recorded evaluation runs."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from app import evaluation, recs
from app.db import ApiError


def test_average_precision_matches_kaggle_definition():
    # hits at ranks 1 and 3 of 3 relevant items: (1/1 + 2/3) / min(3, 12)
    assert evaluation.average_precision(["a", "x", "b"], {"a", "b", "c"}, 12) == pytest.approx((1 + 2 / 3) / 3)
    assert evaluation.average_precision(["x", "y"], {"a"}, 12) == 0.0


def test_metrics_at_k():
    m = evaluation.metrics_at_k({"u1": ["a", "b"], "u2": ["c"]}, {"u1": {"a"}, "u2": {"d", "e"}}, 12, 10)
    assert m["map"] == pytest.approx(0.5) and m["hit_rate"] == pytest.approx(0.5)
    assert m["recall"] == pytest.approx(0.5) and m["ndcg"] == pytest.approx(0.5)
    assert m["coverage"] == pytest.approx(0.3)


def test_guard_refuses_split_inside_graph(graph, monkeypatch, as_of):
    monkeypatch.setitem(evaluation.SPLITS, "val", (date(2020, 9, 1), as_of))
    with pytest.raises(ApiError) as err:
        evaluation.guard(graph, "val")
    assert err.value.status == 409 and "leak" in err.value.message


def test_guard_refuses_derived_artefacts_after_cutoff(graph, monkeypatch):
    # a split that starts well before the graph's derived as_of: the graph cutoff check fires first,
    # so test the derived check directly
    with pytest.raises(ApiError) as err:
        evaluation.check_derived(graph, date(2020, 1, 1))
    assert err.value.status == 409 and "derived artefacts newer" in err.value.message


def test_tuning_on_test_is_refused(api):
    response = api.post("/eval/run", json={"split": "test", "tune": True})
    assert response.status_code == 422 and "never on test" in response.json()["error"]


def test_recorded_val_runs_are_within_the_sanity_band(graph):
    rows = graph.query(
        "MATCH (e:EvalRun:Derived:Evidence {split: 'val'}) WHERE e.n_users > 1000 "
        "WITH e ORDER BY e.created_at DESC WITH e.strategy AS s, collect(e)[0] AS e "
        "RETURN s, e.map AS map, e.cutoff AS cutoff, e.as_of AS as_of")
    assert {r["s"] for r in rows} == {"popular", "repurchase", "item_cf", "emb_knn", "content", "hybrid"}
    for r in rows:
        assert 0 < r["map"] < evaluation.LEAK_ALARM_MAP, r
        assert r["as_of"] <= r["cutoff"] == date(2020, 9, 7)


def test_hybrid_weights_stored_on_model_version(graph):
    rows = graph.query("MATCH (m:ModelVersion:Derived {name: 'hybrid_rrf'}) "
                       "RETURN m.params_json AS p, m.train_cutoff AS cutoff ORDER BY m.trained_at DESC")
    assert rows and '"tuned_on": "val"' in rows[0]["p"]
    for row in rows:  # train_cutoff is the last day of the labels the weights saw
        assert row["cutoff"] == date.fromisoformat(json.loads(row["p"])["label_window"][1])


def test_val_tuned_weights_are_not_used_to_score_val(graph):
    start, end = evaluation.SPLITS["val"]
    assert recs.hybrid_model(graph, start - timedelta(days=1))[0] is None
    assert recs.hybrid_model(graph, end)[0] is not None
