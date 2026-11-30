"""Read-only invariants of the Derived layer left by /graph/refresh and the embedding refresh."""

from __future__ import annotations

import pytest

ALGOS = ["similarity_cf", "fastrp", "knn_emb", "segments", "text_embedding"]


@pytest.mark.parametrize("algo", ALGOS)
def test_exactly_one_current_succeeded_run(graph, as_of, algo):
    rows = graph.query("MATCH (r:AnalyticsRun:Derived:Evidence {algo: $algo, is_current: true}) "
                       "RETURN r.status AS status, r.as_of AS as_of, r.data_version AS dv, r.compute_ms AS ms",
                       algo=algo)
    assert len(rows) == 1
    assert rows[0]["status"] == "succeeded" and rows[0]["as_of"] <= as_of and rows[0]["ms"] > 0


@pytest.mark.parametrize("rel,algo", [("SIMILAR_CF", "similarity_cf"), ("SIMILAR_EMB", "knn_emb")])
def test_similarity_relationships_belong_to_the_current_run(graph, rel, algo):
    rows = graph.query(
        f"MATCH (:Article)-[s:{rel}]->(:Article) RETURN count(s) AS n, collect(DISTINCT s.run_id) AS runs, "
        "max(s.as_of) AS as_of, min(s.score) AS min_score")
    current = graph.query("MATCH (r:AnalyticsRun {algo: $algo, is_current: true}) RETURN r.id AS id, r.as_of AS as_of",
                          algo=algo)[0]
    assert rows[0]["n"] > 10_000
    assert rows[0]["runs"] == [current["id"]] and rows[0]["as_of"] == current["as_of"]
    assert rows[0]["min_score"] > 0


def test_fastrp_embeddings(graph):
    rows = graph.query(
        "MATCH (n:Customer|Article) WHERE n.fastrp IS NOT NULL "
        "RETURN count(n) AS n, collect(DISTINCT n.fastrp_run_id) AS runs, min(size(n.fastrp)) AS lo, "
        "max(size(n.fastrp)) AS hi, count(n.fastrp_next) AS leftovers")[0]
    assert rows["n"] > 50_000 and len(rows["runs"]) == 1 and rows["lo"] == rows["hi"] == 128
    assert rows["leftovers"] == 0


def test_text_embeddings_cover_the_catalogue(graph):
    rows = graph.query("MATCH (a:Article) RETURN count(a) AS n, count(a.text_embedding) AS emb, "
                       "count(DISTINCT a.text_embedding_model) AS models")[0]
    assert rows["emb"] == rows["n"] and rows["models"] == 1
    assert graph.query("MATCH (a:Article) WHERE a.text_embedding IS NOT NULL WITH a LIMIT 1 "
                       "RETURN size(a.text_embedding) AS d")[0]["d"] == 384


def test_segments(graph):
    current = graph.query("MATCH (r:AnalyticsRun {algo: 'segments', is_current: true}) RETURN r.id AS id")[0]["id"]
    rows = graph.query(
        "MATCH (s:Segment:Derived {run_id: $rid}) OPTIONAL MATCH (s)<-[m:IN_SEGMENT]-(:Customer) "
        "WITH s, count(m) AS members RETURN count(s) AS segments, sum(members) AS members, "
        "all(x IN collect(s.size = members) WHERE x) AS sizes_match, "
        "all(x IN collect(s.name) WHERE x IS NOT NULL) AS named",
        rid=current)[0]
    assert rows["segments"] == 12 and rows["sizes_match"] and rows["named"]
    stale = graph.query("MATCH ()-[m:IN_SEGMENT]->() WHERE m.run_id <> $rid RETURN count(m) AS n", rid=current)
    assert stale[0]["n"] == 0


def test_no_projection_left_behind(graph):
    assert graph.query("CALL gds.graph.list() YIELD graphName WHERE graphName STARTS WITH 'ml_' "
                       "RETURN count(*) AS n")[0]["n"] == 0


def test_nothing_after_the_graph_cutoff(graph, as_of):
    late = graph.query("MATCH ()-[r:PURCHASED]->() WHERE r.date > $as_of RETURN count(r) AS n", as_of=as_of)
    assert late[0]["n"] == 0
    assert graph.query("MATCH (r:AnalyticsRun) WHERE r.as_of > $as_of RETURN count(r) AS n", as_of=as_of)[0]["n"] == 0
