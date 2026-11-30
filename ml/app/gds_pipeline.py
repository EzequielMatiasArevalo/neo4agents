"""GDS analytics pipeline (POST /graph/refresh), plain Cypher `CALL gds.*` through the driver.

Every projection is bounded by `as_of` (the current DatasetVersion.max_event_date), every heavy
algorithm is estimated first, outputs are stamped with run_id/as_of and replace the previous
outputs of the same step, and projections are always dropped.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from .config import GDS_CONCURRENCY, TX_ROWS
from .db import ApiError, Graph
from .runs import Run, analytics_run, current_run

log = logging.getLogger(__name__)

STEPS = ("similarity_cf", "fastrp", "knn_emb", "segments")
# Refuse a run whose estimate exceeds this share of the Neo4j heap (2 GB in compose).
MAX_ESTIMATE_BYTES = 1_200_000_000
FASTRP_MODEL = "gds-fastrp-128"

DROP_GRAPH = "CALL gds.graph.drop($g, false) YIELD graphName RETURN graphName"


@contextmanager
def projection(graph: Graph, name: str, cypher: str, **params: Any) -> Iterator[dict[str, Any]]:
    """Project an in-memory graph with a Cypher aggregation and always drop it afterwards."""
    graph.query(DROP_GRAPH, g=name)
    try:
        info = graph.query(cypher, g=name, **params)[0]
        log.info("projected %s: %s", name, info)
        yield info
    finally:
        graph.query(DROP_GRAPH, g=name)


def estimate(graph: Graph, procedure: str, name: str, config: dict[str, Any]) -> int:
    """Run `<procedure>.estimate` and refuse to continue when it would not fit comfortably."""
    row = graph.query(
        f"CALL {procedure}.estimate($g, $config) YIELD bytesMax, requiredMemory "
        "RETURN bytesMax, requiredMemory",
        g=name, config=config,
    )[0]
    if row["bytesMax"] > MAX_ESTIMATE_BYTES:
        raise ApiError(507, f"{procedure} needs up to {row['requiredMemory']}; refusing to run")
    return int(row["bytesMax"])


def replace_relationships(graph: Graph, rel_type: str, run: Run) -> dict[str, int]:
    """Stamp freshly written relationships of `rel_type`, then delete those of earlier runs."""
    stamped = graph.run_batched(
        f"MATCH ()-[s:{rel_type}]->() WHERE s.run_id IS NULL "
        f"CALL (s) {{ SET s.run_id = $run_id, s.as_of = $as_of }} IN TRANSACTIONS OF {TX_ROWS} ROWS",
        run_id=run.id, as_of=run.as_of,
    )
    deleted = graph.run_batched(
        f"MATCH ()-[s:{rel_type}]->() WHERE s.run_id <> $run_id "
        f"CALL (s) {{ DELETE s }} IN TRANSACTIONS OF {TX_ROWS} ROWS",
        run_id=run.id,
    )
    return {"stamped": stamped.get("properties_set", 0) // 2,
            "deleted_previous": deleted.get("relationships_deleted", 0)}


def drop_unstamped(graph: Graph, rel_type: str) -> None:
    """Remove leftovers of a run that crashed between GDS write and stamping."""
    graph.run_batched(
        f"MATCH ()-[s:{rel_type}]->() WHERE s.run_id IS NULL "
        f"CALL (s) {{ DELETE s }} IN TRANSACTIONS OF {TX_ROWS} ROWS"
    )


# --- similarity_cf: item-item co-purchase, Node Similarity weighted cosine -------------------

PROJECT_ARTICLE_CUSTOMER = """
MATCH (c:Customer)-[r:PURCHASED]->(a:Article)
WHERE r.date <= $as_of AND r.date > $as_of - duration({days: $window_days})
WITH a, c, count(r) AS n
WITH gds.graph.project($g, a, c, {
  sourceNodeLabels: 'Article', targetNodeLabels: 'Customer',
  relationshipType: 'BOUGHT_BY', relationshipProperties: {n: toFloat(n)}}) AS g
RETURN g.nodeCount AS nodes, g.relationshipCount AS relationships, g.projectMillis AS project_ms"""


def similarity_cf(graph: Graph, run: Run) -> None:
    p = run.params
    config = {
        "similarityMetric": "COSINE", "relationshipWeightProperty": "n", "topK": p["top_k"],
        "degreeCutoff": p["degree_cutoff"], "similarityCutoff": p["similarity_cutoff"],
        "concurrency": GDS_CONCURRENCY, "writeRelationshipType": "SIMILAR_CF", "writeProperty": "score",
    }
    drop_unstamped(graph, "SIMILAR_CF")
    name = f"ml_{run.id}"
    with projection(graph, name, PROJECT_ARTICLE_CUSTOMER, as_of=run.as_of,
                    window_days=p["window_days"]) as info:
        run.summary["projection"] = info
        run.summary["estimate_bytes_max"] = estimate(graph, "gds.nodeSimilarity.write", name, config)
        run.summary["result"] = graph.query(
            "CALL gds.nodeSimilarity.write($g, $config) "
            "YIELD nodesCompared, relationshipsWritten, computeMillis, writeMillis "
            "RETURN nodesCompared, relationshipsWritten, computeMillis, writeMillis",
            g=name, config=config,
        )[0]
    run.summary.update(replace_relationships(graph, "SIMILAR_CF", run))


# --- fastrp: customer + article embeddings on the recency-weighted bipartite graph -----------

PROJECT_BIPARTITE = """
MATCH (c:Customer)-[r:PURCHASED]->(a:Article)
WHERE r.date <= $as_of
WITH c, a, sum(0.5 ^ (toFloat(duration.inDays(r.date, $as_of).days) / $half_life_days)) AS w
WITH gds.graph.project($g, c, a, {
  sourceNodeLabels: 'Customer', targetNodeLabels: 'Article',
  relationshipType: 'BOUGHT', relationshipProperties: {w: w}},
  {undirectedRelationshipTypes: ['BOUGHT']}) AS g
RETURN g.nodeCount AS nodes, g.relationshipCount AS relationships, g.projectMillis AS project_ms"""

# The new embeddings land in fastrp_next first, so readers keep the previous ones until the swap.
SWAP_FASTRP = f"""
MATCH (n:Customer|Article) WHERE n.fastrp_next IS NOT NULL
CALL (n) {{
  SET n.fastrp = n.fastrp_next, n.fastrp_run_id = $run_id, n.fastrp_model = $model
  REMOVE n.fastrp_next
}} IN TRANSACTIONS OF {TX_ROWS} ROWS"""

REMOVE_STALE_FASTRP = f"""
MATCH (n:Customer|Article) WHERE n.fastrp IS NOT NULL AND n.fastrp_run_id <> $run_id
CALL (n) {{ REMOVE n.fastrp, n.fastrp_run_id, n.fastrp_model }} IN TRANSACTIONS OF {TX_ROWS} ROWS"""


def fastrp(graph: Graph, run: Run) -> None:
    p = run.params
    config = {
        "embeddingDimension": p["dimension"], "iterationWeights": p["iteration_weights"],
        "nodeSelfInfluence": p["node_self_influence"], "relationshipWeightProperty": "w",
        "randomSeed": p["random_seed"], "concurrency": GDS_CONCURRENCY, "writeProperty": "fastrp_next",
    }
    graph.run_batched(
        f"MATCH (n:Customer|Article) WHERE n.fastrp_next IS NOT NULL "
        f"CALL (n) {{ REMOVE n.fastrp_next }} IN TRANSACTIONS OF {TX_ROWS} ROWS"
    )
    name = f"ml_{run.id}"
    with projection(graph, name, PROJECT_BIPARTITE, as_of=run.as_of,
                    half_life_days=float(p["half_life_days"])) as info:
        run.summary["projection"] = info
        run.summary["estimate_bytes_max"] = estimate(graph, "gds.fastRP.write", name, config)
        run.summary["result"] = graph.query(
            "CALL gds.fastRP.write($g, $config) "
            "YIELD nodeCount, nodePropertiesWritten, computeMillis, writeMillis "
            "RETURN nodeCount, nodePropertiesWritten, computeMillis, writeMillis",
            g=name, config=config,
        )[0]
    swapped = graph.run_batched(SWAP_FASTRP, run_id=run.id, model=FASTRP_MODEL)
    removed = graph.run_batched(REMOVE_STALE_FASTRP, run_id=run.id)
    run.summary["swapped_properties"] = swapped.get("properties_set", 0)
    run.summary["removed_stale_properties"] = removed.get("properties_set", 0)


# --- knn_emb: article-article kNN over the current FastRP embeddings ------------------------

PROJECT_ARTICLE_EMB = """
MATCH (a:Article) WHERE a.fastrp IS NOT NULL AND a.fastrp_run_id = $fastrp_run_id
WITH gds.graph.project($g, a, null, {
  sourceNodeLabels: 'Article', targetNodeLabels: null,
  sourceNodeProperties: a {.fastrp}, targetNodeProperties: null}) AS g
RETURN g.nodeCount AS nodes, g.projectMillis AS project_ms"""


def require_fastrp(graph: Graph) -> dict[str, Any]:
    fast = current_run(graph, "fastrp")
    if fast is None:
        raise ApiError(409, "no current fastrp run: refresh step 'fastrp' first")
    return fast


def knn_emb(graph: Graph, run: Run) -> None:
    p = run.params
    config = {
        "nodeProperties": ["fastrp"], "topK": p["top_k"], "similarityCutoff": p["similarity_cutoff"],
        "sampleRate": p["sample_rate"], "randomSeed": p["random_seed"], "concurrency": 1,
        "writeRelationshipType": "SIMILAR_EMB", "writeProperty": "score",
    }
    drop_unstamped(graph, "SIMILAR_EMB")
    name = f"ml_{run.id}"
    with projection(graph, name, PROJECT_ARTICLE_EMB, fastrp_run_id=p["fastrp_run_id"]) as info:
        run.summary["projection"] = info
        run.summary["estimate_bytes_max"] = estimate(graph, "gds.knn.write", name, config)
        run.summary["result"] = graph.query(
            "CALL gds.knn.write($g, $config) "
            "YIELD nodesCompared, relationshipsWritten, didConverge, ranIterations, computeMillis, writeMillis "
            "RETURN nodesCompared, relationshipsWritten, didConverge, ranIterations, computeMillis, writeMillis",
            g=name, config=config,
        )[0]
    run.summary.update(replace_relationships(graph, "SIMILAR_EMB", run))


# --- segments: K-Means on customer FastRP, written as Segment nodes + IN_SEGMENT -------------

PROJECT_CUSTOMER_EMB = """
MATCH (c:Customer) WHERE c.fastrp IS NOT NULL AND c.fastrp_run_id = $fastrp_run_id
WITH gds.graph.project($g, c, null, {
  sourceNodeLabels: 'Customer', targetNodeLabels: null,
  sourceNodeProperties: c {.fastrp}, targetNodeProperties: null}) AS g
RETURN g.nodeCount AS nodes, g.projectMillis AS project_ms"""

KMEANS_STREAM = """
CALL gds.kmeans.stream($g, $config) YIELD nodeId, communityId
RETURN gds.util.asNode(nodeId).customer_id AS customer_id, communityId AS community"""

CREATE_SEGMENTS = """
UNWIND $segments AS s
CREATE (:Segment:Derived {id: s.id, method: $method, run_id: $run_id, as_of: $as_of, size: s.size})"""

LINK_SEGMENT = """
UNWIND $rows AS row
MATCH (c:Customer {customer_id: row.customer_id})
MATCH (s:Segment {id: row.segment_id})
CREATE (c)-[:IN_SEGMENT {run_id: $run_id}]->(s)"""

PROFILE_SEGMENTS = """
MATCH (s:Segment {run_id: $run_id})
CALL (s) {
  MATCH (s)<-[:IN_SEGMENT]-(c:Customer)
  RETURN avg(c.age) AS avg_age, avg(CASE WHEN c.club_member_status = 'ACTIVE' THEN 1.0 ELSE 0.0 END) AS active_share
}
CALL (s) {
  MATCH (s)<-[:IN_SEGMENT]-(:Customer)-[r:PURCHASED]->(a:Article)
  WHERE r.date <= $as_of AND r.date > $as_of - duration({days: 90})
  WITH a.index_name AS idx, a.product_group_name AS grp, count(*) AS n
  ORDER BY n DESC
  RETURN collect({idx: idx, grp: grp, n: n})[..50] AS mix, sum(n) AS purchases_90d
}
RETURN s.id AS id, s.size AS size, avg_age, active_share, mix, purchases_90d"""

NAME_SEGMENT = "MATCH (s:Segment {id: $id}) SET s.name = $name, s.summary = $summary"

# Old segments are removed unless something (e.g. agent knowledge) still points at them.
DROP_OLD_SEGMENTS = f"""
MATCH (:Customer)-[m:IN_SEGMENT]->() WHERE m.run_id <> $run_id
CALL (m) {{ DELETE m }} IN TRANSACTIONS OF {TX_ROWS} ROWS"""

DROP_UNREFERENCED_SEGMENTS = """
MATCH (s:Segment) WHERE s.run_id <> $run_id AND NOT EXISTS { (s)--() }
DELETE s"""


def _mix(profile: dict[str, Any]) -> tuple[Counter[str], Counter[str]]:
    by_index: Counter[str] = Counter()
    by_group: Counter[str] = Counter()
    for m in profile["mix"]:
        by_index[m["idx"]] += m["n"]
        by_group[m["grp"]] += m["n"]
    return by_index, by_group


def _share(counter: Counter[str]) -> dict[str, float]:
    total = max(sum(counter.values()), 1)
    return {k: v / total for k, v in counter.items()}


def _lead(counter: Counter[str], overall: dict[str, float]) -> str:
    """The category most over-represented versus all customers (share >= 5 %), with its lift."""
    share = _share(counter)
    eligible = [k for k, v in share.items() if v >= 0.05 and overall.get(k)]
    if not eligible:
        return "-"
    best = max(eligible, key=lambda k: share[k] / overall[k])
    return f"{best} x{share[best] / overall[best]:.2f}"


def _describe(profile: dict[str, Any], overall_index: dict[str, float],
              overall_group: dict[str, float]) -> tuple[str, str]:
    by_index, by_group = _mix(profile)
    top = lambda c: ", ".join(f"{k} {v:.0%}" for k, v in sorted(_share(c).items(), key=lambda x: -x[1])[:2])  # noqa: E731
    age = f"avg age {profile['avg_age']:.1f}" if profile["avg_age"] else "age unknown"
    name = f"{_lead(by_index, overall_index)} / {_lead(by_group, overall_group)}"
    summary = (f"{profile['size']} customers; {age}; club ACTIVE {profile['active_share']:.0%}; "
               f"{profile['purchases_90d']} purchases in the 90 days before as_of; index mix: {top(by_index)}; "
               f"product groups: {top(by_group)}; name = most over-represented index / product group (lift)")
    return name, summary


def segments(graph: Graph, run: Run) -> None:
    p = run.params
    config = {
        "nodeProperty": "fastrp", "k": p["k"], "numberOfRestarts": p["restarts"],
        "initialSampler": "kmeans++", "randomSeed": p["random_seed"], "concurrency": 1,
    }
    name = f"ml_{run.id}"
    with projection(graph, name, PROJECT_CUSTOMER_EMB, fastrp_run_id=p["fastrp_run_id"]) as info:
        run.summary["projection"] = info
        run.summary["estimate_bytes_max"] = estimate(graph, "gds.kmeans.stream", name, config)
        members = graph.query(KMEANS_STREAM, g=name, config=config)
    sizes = Counter(m["community"] for m in members)
    seg_ids = {c: f"seg-{run.id}-{c:02d}" for c in sizes}
    graph.query(CREATE_SEGMENTS, method=p["method"], run_id=run.id, as_of=run.as_of,
                segments=[{"id": seg_ids[c], "size": n} for c, n in sizes.items()])
    rows = [{"customer_id": m["customer_id"], "segment_id": seg_ids[m["community"]]} for m in members]
    for start in range(0, len(rows), 10_000):
        graph.query(LINK_SEGMENT, rows=rows[start:start + 10_000], run_id=run.id)
    profiles = graph.query(PROFILE_SEGMENTS, run_id=run.id, as_of=run.as_of)
    mixes = [_mix(p_) for p_ in profiles]
    overall_index = _share(sum((m[0] for m in mixes), Counter()))
    overall_group = _share(sum((m[1] for m in mixes), Counter()))
    for profile in profiles:
        seg_name, summary = _describe(profile, overall_index, overall_group)
        graph.query(NAME_SEGMENT, id=profile["id"], name=seg_name, summary=summary)
    removed = graph.run_batched(DROP_OLD_SEGMENTS, run_id=run.id)
    graph.query(DROP_UNREFERENCED_SEGMENTS, run_id=run.id)
    run.summary.update({"segments": len(sizes), "members": len(members),
                        "sizes": sorted(sizes.values(), reverse=True),
                        "previous_memberships_deleted": removed.get("relationships_deleted", 0)})


# --- orchestration ----------------------------------------------------------------------------

DEFAULT_PARAMS: dict[str, dict[str, Any]] = {
    "similarity_cf": {"window_days": 180, "top_k": 20, "degree_cutoff": 2, "similarity_cutoff": 0.05},
    "fastrp": {"dimension": 128, "iteration_weights": [1.0, 1.0, 0.5], "node_self_influence": 0.0,
               "half_life_days": 60, "random_seed": 42},
    "knn_emb": {"top_k": 10, "similarity_cutoff": 0.5, "sample_rate": 0.5, "random_seed": 42},
    "segments": {"method": "kmeans_fastrp", "k": 12, "restarts": 3, "random_seed": 42},
}

STEP_FUNCS: dict[str, Callable[[Graph, Run], None]] = {
    "similarity_cf": similarity_cf, "fastrp": fastrp, "knn_emb": knn_emb, "segments": segments,
}


def validate_steps(steps: list[str]) -> None:
    unknown = set(steps) - set(STEPS)
    if unknown:
        raise ApiError(422, f"unknown steps {sorted(unknown)}; allowed: {list(STEPS)}")


def refresh(graph: Graph, steps: list[str]) -> list[dict[str, Any]]:
    """Run the requested steps in pipeline order; one AnalyticsRun per step."""
    validate_steps(steps)
    version = graph.data_version()
    results = []
    for step in (s for s in STEPS if s in steps):
        params = dict(DEFAULT_PARAMS[step])
        as_of = version.max_event_date
        if step in ("knn_emb", "segments"):
            fast = require_fastrp(graph)
            params["fastrp_run_id"] = fast["id"]
            as_of = fast["as_of"]  # these steps inherit the cutoff of the embeddings they use
        with analytics_run(graph, step, version, params, as_of=as_of) as run:
            log.info("graph refresh step %s (%s) as_of %s", step, run.id, run.as_of)
            STEP_FUNCS[step](graph, run)
        results.append({"step": step, "run_id": run.id, "as_of": run.as_of.isoformat(),
                        "summary": run.summary})
    return results
