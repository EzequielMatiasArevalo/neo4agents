"""The loaded graph on the shared stack. Everything here is read-only or idempotent."""

from __future__ import annotations

import duckdb
import pytest
from neo4j.exceptions import ConstraintError

from etl.config import Settings
from etl.graph import Graph, apply_schema, domain_counts, schema_names
from etl.load import dataset_versions, load
from etl.verify import verify


def test_verify_passes(settings: Settings, graph: Graph) -> None:
    failed = [check for check in verify(settings) if check.status == "FAIL"]
    assert not failed, failed


def test_schema_is_idempotent(settings: Settings, graph: Graph) -> None:
    before = graph.query("SHOW CONSTRAINTS YIELD name RETURN collect(name) AS names")[0]["names"]
    apply_schema(graph, settings.schema_file)
    after = graph.query("SHOW CONSTRAINTS YIELD name RETURN collect(name) AS names")[0]["names"]
    assert sorted(before) == sorted(after)
    assert {name for name in schema_names(settings.schema_file) if name.endswith("_unique")} <= set(after)


def test_load_is_idempotent(settings: Settings, graph: Graph) -> None:
    counts_before = domain_counts(graph)
    versions_before = graph.query("MATCH (v:DatasetVersion) RETURN v {.*} AS v ORDER BY v.id")
    summary = load(settings)
    assert summary["purchases"]["created"] == summary["purchases"]["deleted"] == 0
    assert domain_counts(graph) == counts_before
    assert graph.query("MATCH (v:DatasetVersion) RETURN v {.*} AS v ORDER BY v.id") == versions_before


def test_graph_holds_nothing_after_max_event_date(graph: Graph) -> None:
    current = [v for v in dataset_versions(graph) if v["is_current"]]
    assert len(current) == 1
    cutoff = current[0]["max_event_date"]
    last_purchase = graph.scalar("MATCH ()-[r:PURCHASED]->() RETURN max(r.date)").to_native()
    last_week_end = graph.scalar("MATCH (w:WeeklySales) RETURN max(w.week_start + duration('P6D'))").to_native()
    assert last_purchase <= cutoff and last_week_end <= cutoff


def test_article_ids_keep_their_leading_zero(graph: Graph) -> None:
    row = graph.query(
        "MATCH (a:Article {article_id: '0108775015'})-[:OF_TYPE]->(t:ProductType) "
        "RETURN a.prod_name AS prod_name, t.name AS type, t.product_type_no AS type_no, "
        "       valueType(a.article_id) AS id_type"
    )
    assert row == [{"prod_name": "Strap top", "type": "Vest top", "type_no": "253", "id_type": "STRING NOT NULL"}]
    assert graph.scalar("MATCH (a:Article {article_id: '108775015'}) RETURN count(a)") == 0


def test_repeated_purchase_rows_are_kept_as_separate_relationships(
    settings: Settings, graph: Graph, con: duckdb.DuckDBPyConnection
) -> None:
    customer_id, article_id, day, copies = con.execute(
        "SELECT customer_id, article_id, t_dat, count(*) AS n FROM read_parquet(?) "
        "GROUP BY ALL HAVING n > 1 ORDER BY n DESC, customer_id, article_id, t_dat LIMIT 1",
        [str(settings.import_dir / "purchases_train.parquet")],
    ).fetchone()
    in_graph = graph.scalar(
        "MATCH (:Customer {customer_id: $c})-[r:PURCHASED {date: $d}]->(:Article {article_id: $a}) RETURN count(r)",
        c=customer_id, a=article_id, d=day,
    )
    assert in_graph == copies > 1


def test_duplicate_key_is_rejected(graph: Graph) -> None:
    customer_id = graph.scalar("MATCH (c:Customer) RETURN c.customer_id LIMIT 1")
    with pytest.raises(ConstraintError):
        graph.query("CREATE (:Customer {customer_id: $id})", id=customer_id)
    assert graph.scalar("MATCH (c:Customer {customer_id: $id}) RETURN count(c)", id=customer_id) == 1


def test_weekly_series_is_reachable_from_its_owner(graph: Graph) -> None:
    rows = graph.query(
        "MATCH (:Total {id: 'all'})-[:HAS_SALES]->(w:WeeklySales) "
        "RETURN count(w) AS weeks, min(w.week_start) AS first, sum(w.units) AS units"
    )[0]
    by_type = graph.scalar("MATCH (:ProductType)-[:HAS_SALES]->(w:WeeklySales) RETURN sum(w.units)")
    assert rows["first"].to_native().isoformat() == "2018-09-24"
    assert rows["weeks"] >= 102 and rows["units"] == by_type
