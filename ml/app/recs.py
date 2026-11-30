"""Recommendation strategies. Each base strategy is one Cypher statement over `UNWIND $customer_ids`,
so a single customer and a whole evaluation batch run the same code. `hybrid` fuses the base
strategies by weighted reciprocal rank.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any

from .db import ApiError, Graph

RRF_K0 = 60
HYBRID_CANDIDATES = 50  # per base strategy, fused by hybrid
BATCH = 250             # customers per Cypher call
REPURCHASE_HALF_LIFE = 30.0
SEED_HALF_LIFE = 30.0
SEEDS = 10              # most recent distinct articles used as seeds (item_cf, content)

# Global top-N computed once, then fanned out to every requested customer.
POPULAR = """
CALL () {
  MATCH (:Customer)-[r:PURCHASED]->(a:Article)
  WHERE r.date > $as_of - duration({days: 28}) AND r.date <= $as_of
  WITH a, sum(0.5 ^ (toFloat(duration.inDays(r.date, $as_of).days) / 7.0)) AS score
  ORDER BY score DESC, a.article_id LIMIT $n
  RETURN collect({article_id: a.article_id, score: score}) AS top
}
UNWIND $customer_ids AS customer_id
UNWIND top AS t
RETURN customer_id, t.article_id AS article_id, t.score AS score"""

REPURCHASE = """
UNWIND $customer_ids AS customer_id
MATCH (:Customer {customer_id: customer_id})-[r:PURCHASED]->(a:Article)
WHERE r.date <= $as_of
WITH customer_id, a, sum(0.5 ^ (toFloat(duration.inDays(r.date, $as_of).days) / $half_life)) AS score
ORDER BY customer_id, score DESC, a.article_id
WITH customer_id, collect({article_id: a.article_id, score: score})[..$n] AS top
UNWIND top AS t
RETURN customer_id, t.article_id AS article_id, t.score AS score"""

# Seeds: the customer's most recent distinct articles, weighted by recency.
_SEEDS = """
UNWIND $customer_ids AS customer_id
MATCH (:Customer {customer_id: customer_id})-[r:PURCHASED]->(seed:Article)
WHERE r.date <= $as_of
WITH customer_id, seed, max(r.date) AS last
ORDER BY customer_id, last DESC, seed.article_id
WITH customer_id, collect({seed: seed, last: last})[..$seeds] AS seeds
UNWIND seeds AS s
WITH customer_id, s.seed AS seed, 0.5 ^ (toFloat(duration.inDays(s.last, $as_of).days) / $half_life) AS w
"""

_TOP_N = """
WITH customer_id, a, sum(w * sim) AS score
ORDER BY customer_id, score DESC, a.article_id
WITH customer_id, collect({article_id: a.article_id, score: score})[..$n] AS top
UNWIND top AS t
RETURN customer_id, t.article_id AS article_id, t.score AS score"""

ITEM_CF = _SEEDS + """
MATCH (seed)-[s:SIMILAR_CF]->(a:Article)
WHERE s.as_of <= $as_of
WITH customer_id, a, w, s.score AS sim""" + _TOP_N

EMB_KNN = """
UNWIND $customer_ids AS customer_id
MATCH (c:Customer {customer_id: customer_id})
WHERE c.fastrp IS NOT NULL
CALL (c) {
  MATCH (a:Article)
  SEARCH a IN (VECTOR INDEX article_fastrp_vec FOR c.fastrp LIMIT $n) SCORE AS score
  RETURN a.article_id AS article_id, score
}
RETURN customer_id, article_id, score"""

CONTENT = _SEEDS + """
WHERE seed.text_embedding IS NOT NULL
CALL (seed) {
  MATCH (a:Article)
  SEARCH a IN (VECTOR INDEX article_text_vec FOR seed.text_embedding LIMIT $per_seed) SCORE AS score
  RETURN a, score
}
WITH customer_id, seed, a, w, score AS sim WHERE a <> seed""" + _TOP_N

ARTICLES = """
UNWIND $ids AS id
MATCH (a:Article {article_id: id})
RETURN a.article_id AS article_id, a.prod_name AS prod_name, a.product_type_name AS product_type_name"""


@dataclass(frozen=True)
class Strategy:
    name: str
    description: str
    cypher: str
    derived_algo: str | None  # AnalyticsRun step whose output the strategy reads


BASE: dict[str, Strategy] = {s.name: s for s in (
    Strategy("popular", "Time-decayed popularity over the last 4 weeks before as_of (half-life 7 days); "
             "the same list for everyone.", POPULAR, None),
    Strategy("repurchase", "The customer's own past purchases, recency-weighted (half-life 30 days).",
             REPURCHASE, None),
    Strategy("item_cf", "Item-item co-purchase neighbours (SIMILAR_CF, GDS Node Similarity, weighted cosine) "
             "of the customer's 10 most recent articles, recency-weighted.", ITEM_CF, "similarity_cf"),
    Strategy("emb_knn", "Articles nearest to the customer's FastRP embedding in article_fastrp_vec.",
             EMB_KNN, "fastrp"),
    Strategy("content", "Text-embedding neighbours (article_text_vec) of the customer's 10 most recent "
             "articles; also reaches never-purchased articles (cold start).", CONTENT, "text_embedding"),
)}
HYBRID_DESCRIPTION = ("Weighted reciprocal-rank fusion (k0=60) of the five base strategies, weights tuned on "
                      "the validation week and stored on a ModelVersion; equal weights while the graph's "
                      "as_of is before the end of that week.")
STRATEGIES = (*BASE, "hybrid")
DEFAULT_WEIGHTS = {name: 1.0 for name in BASE}

Ranked = dict[str, list[tuple[str, float]]]  # customer_id -> [(article_id, score)] best first


def check_derived(graph: Graph, as_of: date) -> None:
    """Refuse when a current derived artefact was computed after as_of (would leak the future)."""
    rows = graph.query(
        "MATCH (r:AnalyticsRun {is_current: true}) WHERE r.as_of > $as_of RETURN r.algo AS algo, r.as_of AS as_of",
        as_of=as_of,
    )
    if rows:
        raise ApiError(409, f"derived artefacts newer than as_of {as_of}: {rows}")


def run_base(graph: Graph, name: str, customer_ids: list[str], as_of: date, n: int) -> Ranked:
    """One base strategy for many customers; batches of BATCH ids through the same statement."""
    ranked: Ranked = defaultdict(list)
    for start in range(0, len(customer_ids), BATCH):
        rows = graph.query(
            BASE[name].cypher, customer_ids=customer_ids[start:start + BATCH], as_of=as_of, n=n,
            half_life=REPURCHASE_HALF_LIFE if name == "repurchase" else SEED_HALF_LIFE,
            seeds=SEEDS, per_seed=max(n, 20),
        )
        for row in rows:
            ranked[row["customer_id"]].append((row["article_id"], row["score"]))
    return ranked


def fuse(candidates: dict[str, Ranked], weights: dict[str, float], customer_ids: list[str],
         k: int) -> dict[str, list[tuple[str, float, list[str]]]]:
    """Weighted RRF: score(a) = sum_s w_s / (k0 + rank_s(a)); sources = strategies that proposed a."""
    fused: dict[str, list[tuple[str, float, list[str]]]] = {}
    for cid in customer_ids:
        scores: dict[str, float] = defaultdict(float)
        sources: dict[str, list[str]] = defaultdict(list)
        for name, ranked in candidates.items():
            w = weights.get(name, 0.0)
            if w <= 0:
                continue
            for rank, (article_id, _) in enumerate(ranked.get(cid, []), start=1):
                scores[article_id] += w / (RRF_K0 + rank)
                sources[article_id].append(name)
        top = sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:k]
        fused[cid] = [(a, s, sources[a]) for a, s in top]
    return fused


def hybrid_model(graph: Graph, cutoff: date) -> tuple[str | None, dict[str, float]]:
    """Latest tuned hybrid weights whose training labels end on or before cutoff, else equal weights."""
    rows = graph.query(
        "MATCH (m:ModelVersion {name: 'hybrid_rrf'}) WHERE m.train_cutoff <= $cutoff "
        "RETURN m.key AS key, m.params_json AS params_json ORDER BY m.trained_at DESC LIMIT 1",
        cutoff=cutoff,
    )
    if not rows:
        return None, dict(DEFAULT_WEIGHTS)
    return rows[0]["key"], json.loads(rows[0]["params_json"])["weights"]


def save_hybrid_model(graph: Graph, weights: dict[str, float], as_of: date, train_cutoff: date,
                      params: dict[str, Any]) -> str:
    """Store tuned weights; train_cutoff is the last day of the labels they were tuned on."""
    body = json.dumps({"weights": weights, **params}, sort_keys=True)
    key = f"recs-hybrid_rrf-{as_of.isoformat()}-{hashlib.sha256(body.encode()).hexdigest()[:10]}"
    graph.query(
        "MERGE (m:ModelVersion {key: $key}) "
        "SET m:Derived, m.name = 'hybrid_rrf', m.family = 'rank_fusion', m.library = 'ml-service', "
        "m.library_version = '1', m.params_json = $params_json, m.train_cutoff = $train_cutoff, "
        "m.trained_at = datetime()",
        key=key, params_json=body, train_cutoff=train_cutoff,
    )
    return key


def recommend(graph: Graph, customer_ids: list[str], strategy: str, k: int,
              as_of: date) -> tuple[dict[str, list[tuple[str, float, list[str]]]], str | None]:
    """Top-k per customer for any strategy; returns (recs, hybrid model key or None)."""
    if strategy not in STRATEGIES:
        raise ApiError(422, f"unknown strategy {strategy!r}; allowed: {list(STRATEGIES)}")
    check_derived(graph, as_of)
    if strategy != "hybrid":
        ranked = run_base(graph, strategy, customer_ids, as_of, k)
        return {cid: [(a, s, [strategy]) for a, s in ranked.get(cid, [])] for cid in customer_ids}, None
    model_key, weights = hybrid_model(graph, as_of)
    candidates = {name: run_base(graph, name, customer_ids, as_of, HYBRID_CANDIDATES)
                  for name, w in weights.items() if w > 0}
    return fuse(candidates, weights, customer_ids, k), model_key


def article_details(graph: Graph, article_ids: list[str]) -> dict[str, dict[str, Any]]:
    return {row["article_id"]: row for row in graph.query(ARTICLES, ids=article_ids)}


PERSIST = """
MATCH (c:Customer {customer_id: $customer_id})
MERGE (r:RecSet {key: $key})
SET r:Derived, r.customer_id = $customer_id, r.strategy = $strategy, r.as_of = $as_of, r.k = $k,
    r.created_at = datetime(), r.model_key = $model_key
MERGE (r)-[:FOR]->(c)
WITH r
OPTIONAL MATCH (r)-[old:ITEM]->()
DELETE old
WITH DISTINCT r
UNWIND $items AS item
MATCH (a:Article {article_id: item.article_id})
CREATE (r)-[:ITEM {rank: item.rank, score: item.score, sources: item.sources}]->(a)"""


def persist(graph: Graph, customer_id: str, strategy: str, k: int, as_of: date,
            items: list[dict[str, Any]], model_key: str | None) -> str:
    key = f"{customer_id}|{strategy}|{as_of.isoformat()}|{k}"
    graph.query(PERSIST, key=key, customer_id=customer_id, strategy=strategy, as_of=as_of, k=k,
                model_key=model_key,
                items=[{"article_id": i["article_id"], "rank": n, "score": i["score"], "sources": i["sources"]}
                       for n, i in enumerate(items, start=1)])
    return key
