"""Health, embeddings and the error contract."""

from __future__ import annotations

import math


def test_health(api):
    body = api.get("/health").json()
    assert body["status"] == "ok" and body["neo4j"] is True
    assert body["data_version"].startswith("hm-")
    assert body["embed_model"] == "BAAI/bge-small-en-v1.5"


def test_embed_query_and_passage(api):
    for kind in ("query", "passage"):
        body = api.post("/embed", json={"texts": ["black jersey top", "red dress"], "kind": kind}).json()
        assert body["dims"] == 384 and len(body["vectors"]) == 2
        assert all(len(v) == 384 for v in body["vectors"])
        assert abs(math.sqrt(sum(x * x for x in body["vectors"][0])) - 1.0) < 1e-3  # unit-normalised


def test_validation_errors_use_error_shape(api):
    response = api.post("/embed", json={"texts": [], "kind": "query"})
    assert response.status_code == 422 and response.json()["ok"] is False
    response = api.post("/recs", json={"customer_id": "x", "unexpected": 1})
    assert response.status_code == 422 and "unexpected" in response.json()["error"]


def test_unknown_customer_is_404(api):
    response = api.post("/recs", json={"customer_id": "does-not-exist"})
    assert response.status_code == 404
    assert response.json() == {"ok": False, "error": "unknown customer_id 'does-not-exist'"}


def test_unknown_graph_step_is_422(api):
    response = api.post("/graph/refresh", json={"steps": ["pagerank"]})
    assert response.status_code == 422 and response.json()["ok"] is False
