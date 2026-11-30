"""Recommendation strategies against the live, populated graph."""

from __future__ import annotations

import pytest

from app import recs

STRATEGIES = ["popular", "repurchase", "item_cf", "emb_knn", "content", "hybrid"]


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_strategy_returns_k_items(api, active_customer, strategy):
    body = api.post("/recs", json={"customer_id": active_customer, "strategy": strategy, "k": 12}).json()
    assert body["strategy"] == strategy and body["customer_id"] == active_customer
    items = body["items"]
    assert 0 < len(items) <= 12
    assert len({i["article_id"] for i in items}) == len(items)
    assert all(i["prod_name"] and i["product_type_name"] and i["sources"] for i in items)
    scores = [i["score"] for i in items]
    assert scores == sorted(scores, reverse=True)
    if strategy != "hybrid":
        assert all(i["sources"] == [strategy] for i in items)
    else:
        assert all(set(i["sources"]) <= set(recs.BASE) for i in items)


def test_single_and_batch_share_one_implementation(graph, as_of, active_customer):
    others = [r["id"] for r in graph.query(
        "MATCH (c:Customer) WHERE c.fastrp IS NOT NULL AND c.customer_id <> $id "
        "RETURN c.customer_id AS id ORDER BY id LIMIT 5", id=active_customer)]
    for name in recs.BASE:
        single = recs.run_base(graph, name, [active_customer], as_of, 12)
        batch = recs.run_base(graph, name, [active_customer, *others], as_of, 12)
        assert [a for a, _ in single[active_customer]] == [a for a, _ in batch[active_customer]], name


def test_cold_customer_gets_popular_from_hybrid(api, graph):
    cold = graph.query("MATCH (c:Customer) WHERE NOT EXISTS { (c)-[:PURCHASED]->() } "
                       "RETURN c.customer_id AS id LIMIT 1")[0]["id"]
    body = api.post("/recs", json={"customer_id": cold, "strategy": "hybrid"}).json()
    assert len(body["items"]) == 12 and all(i["sources"] == ["popular"] for i in body["items"])
    assert api.post("/recs", json={"customer_id": cold, "strategy": "repurchase"}).json()["items"] == []


def test_persist_writes_recset(api, graph, active_customer):
    body = api.post("/recs", json={"customer_id": active_customer, "strategy": "popular", "k": 5,
                                   "persist": True}).json()
    rows = graph.query(
        "MATCH (r:RecSet:Derived {key: $key})-[:FOR]->(c:Customer) MATCH (r)-[i:ITEM]->(a:Article) "
        "RETURN c.customer_id AS cid, r.strategy AS strategy, r.k AS k, i.rank AS rank, a.article_id AS aid "
        "ORDER BY rank", key=body["rec_set_key"])
    assert [r["aid"] for r in rows] == [i["article_id"] for i in body["items"]]
    assert rows[0]["cid"] == active_customer and rows[0]["strategy"] == "popular" and rows[0]["k"] == 5
    # persisting again replaces the items instead of duplicating them
    api.post("/recs", json={"customer_id": active_customer, "strategy": "popular", "k": 5, "persist": True})
    count = graph.query("MATCH (:RecSet {key: $key})-[i:ITEM]->() RETURN count(i) AS n", key=body["rec_set_key"])
    assert count[0]["n"] == 5


def test_strategies_list_latest_eval(api):
    body = api.get("/recs/strategies").json()
    assert [s["name"] for s in body["strategies"]] == STRATEGIES
    for s in body["strategies"]:
        assert s["description"]
        assert s["latest_eval"] is not None and s["latest_eval"]["map"] < 0.04
