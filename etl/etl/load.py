"""Load the staged files into Neo4j (`load`) and append later data from the hold-out files (`ingest`).

Both commands are idempotent:
  - nodes and taxonomy/sales relationships are MERGEd on their unique keys;
  - PURCHASED has no natural key (H&M has no order id and repeats identical rows for multiple units),
    so purchases are reconciled per date: a date whose relationship count differs from the staged
    files is deleted and re-created in one transaction, a date that matches is left alone.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import duckdb
from neo4j import ManagedTransaction

from .config import TEST_END, TRAIN_END, TRAIN_START, Settings, dataset_version_id
from .graph import Graph, apply_schema, connect, domain_counts
from .prepare import read_manifest

log = logging.getLogger(__name__)

NODE_BATCH = 10_000
ARTICLE_BATCH = 5_000
PURCHASE_TX_ROWS = 20_000

# Staged table -> statement. Parents come before children so every MATCH finds its target.
DIMENSION_LOADS: tuple[tuple[str, int, str], ...] = (
    ("product_groups", NODE_BATCH, """
        UNWIND $rows AS row
        MERGE (n:ProductGroup {name: row.name})
        SET n:Domain
        RETURN count(*) AS n"""),
    ("product_types", NODE_BATCH, """
        UNWIND $rows AS row
        MERGE (n:ProductType {product_type_no: row.product_type_no})
        SET n:Domain, n.name = row.name
        WITH n, row
        MATCH (g:ProductGroup {name: row.product_group_name})
        MERGE (n)-[:IN_GROUP]->(g)
        RETURN count(*) AS n"""),
    ("index_groups", NODE_BATCH, """
        UNWIND $rows AS row
        MERGE (n:IndexGroup {index_group_no: row.index_group_no})
        SET n:Domain, n.name = row.name
        RETURN count(*) AS n"""),
    ("indexes", NODE_BATCH, """
        UNWIND $rows AS row
        MERGE (n:Index {index_code: row.index_code})
        SET n:Domain, n.name = row.name
        WITH n, row
        MATCH (g:IndexGroup {index_group_no: row.index_group_no})
        MERGE (n)-[:IN_INDEX_GROUP]->(g)
        RETURN count(*) AS n"""),
    ("sections", NODE_BATCH, """
        UNWIND $rows AS row
        MERGE (n:Section {section_no: row.section_no})
        SET n:Domain, n.name = row.name
        RETURN count(*) AS n"""),
    ("garment_groups", NODE_BATCH, """
        UNWIND $rows AS row
        MERGE (n:GarmentGroup {garment_group_no: row.garment_group_no})
        SET n:Domain, n.name = row.name
        RETURN count(*) AS n"""),
    ("colours", NODE_BATCH, """
        UNWIND $rows AS row
        MERGE (n:Colour {colour_group_code: row.colour_group_code})
        SET n:Domain, n.name = row.name
        RETURN count(*) AS n"""),
    ("departments", NODE_BATCH, """
        UNWIND $rows AS row
        MERGE (n:Department {department_no: row.department_no})
        SET n:Domain, n.name = row.name
        WITH n, row
        MATCH (s:Section {section_no: row.section_no})
        MATCH (i:Index {index_code: row.index_code})
        MATCH (g:GarmentGroup {garment_group_no: row.garment_group_no})
        MERGE (n)-[:IN_SECTION]->(s)
        MERGE (n)-[:IN_INDEX]->(i)
        MERGE (n)-[:IN_GARMENT_GROUP]->(g)
        RETURN count(*) AS n"""),
    ("products", NODE_BATCH, """
        UNWIND $rows AS row
        MERGE (n:Product {product_code: row.product_code})
        SET n:Domain
        RETURN count(*) AS n"""),
    ("articles", ARTICLE_BATCH, """
        UNWIND $rows AS row
        MERGE (n:Article {article_id: row.article_id})
        SET n:Domain,
            n.prod_name = row.prod_name, n.detail_desc = row.detail_desc, n.text = row.text,
            n.product_type_name = row.product_type_name,
            n.product_group_name = row.product_group_name,
            n.colour_group_name = row.colour_group_name,
            n.graphical_appearance_name = row.graphical_appearance_name,
            n.department_name = row.department_name, n.section_name = row.section_name,
            n.index_name = row.index_name, n.garment_group_name = row.garment_group_name
        WITH n, row
        MATCH (p:Product {product_code: row.product_code})
        MATCH (t:ProductType {product_type_no: row.product_type_no})
        MATCH (d:Department {department_no: row.department_no})
        MATCH (c:Colour {colour_group_code: row.colour_group_code})
        MERGE (n)-[:VARIANT_OF]->(p)
        MERGE (n)-[:OF_TYPE]->(t)
        MERGE (n)-[:IN_DEPARTMENT]->(d)
        MERGE (n)-[:HAS_COLOUR]->(c)
        RETURN count(*) AS n"""),
    ("customers", NODE_BATCH, """
        UNWIND $rows AS row
        MERGE (n:Customer {customer_id: row.customer_id})
        SET n:Domain, n.age = row.age, n.club_member_status = row.club_member_status,
            n.fashion_news_frequency = row.fashion_news_frequency, n.active = row.active
        RETURN count(*) AS n"""),
)

PURCHASE_COUNTS = """
    MATCH ()-[r:PURCHASED]->()
    WHERE r.date >= $first AND r.date <= $last
    RETURN r.date AS day, count(*) AS n"""

DELETE_PURCHASES = "MATCH ()-[r:PURCHASED]->() WHERE r.date IN $dates DELETE r"

CREATE_PURCHASES = """
    UNWIND $rows AS row
    MATCH (c:Customer {customer_id: row.customer_id})
    MATCH (a:Article {article_id: row.article_id})
    CREATE (c)-[:PURCHASED {date: row.t_dat, price: row.price, channel: row.sales_channel_id}]->(a)"""

# The owner of a weekly series, per level. Fixed text, never built from data.
SALES_OWNERS: dict[str, str] = {
    "product_type": "(t:ProductType {product_type_no: row.target_id})",
    "department": "(t:Department {department_no: row.target_id})",
    "index_group": "(t:IndexGroup {index_group_no: row.target_id})",
    "total": "(t:Total {id: row.target_id})",
}

MERGE_WEEKLY_SALES = """
    UNWIND $rows AS row
    MATCH {owner}
    MERGE (w:WeeklySales {{key: row.key}})
    SET w:Domain, w.level = row.level, w.target_id = row.target_id,
        w.week_start = row.week_start, w.units = row.units, w.revenue = row.revenue
    MERGE (t)-[:HAS_SALES]->(w)
    RETURN count(*) AS n"""

RECORD_VERSION = """
    MERGE (v:DatasetVersion {id: $id})
    ON CREATE SET v:Domain, v.loaded_at = datetime(), v.max_event_date = $max_event_date,
                  v.sample_hex_max = $sample_hex_max, v.row_counts_json = $row_counts_json
    WITH count(*) AS merged
    MATCH (latest:DatasetVersion)
    WITH max(latest.max_event_date) AS max_event_date
    MATCH (v:DatasetVersion)
    SET v.is_current = (v.max_event_date = max_event_date)"""

VERSIONS = """
    MATCH (v:DatasetVersion)
    RETURN v.id AS id, v.max_event_date AS max_event_date, v.sample_hex_max AS sample_hex_max,
           v.is_current AS is_current
    ORDER BY v.max_event_date"""


def read_batches(
    con: duckdb.DuckDBPyConnection, sql: str, params: list[Any], size: int
) -> Iterator[list[dict[str, Any]]]:
    cursor = con.execute(sql, params)
    columns = [column[0] for column in cursor.description]
    while rows := cursor.fetchmany(size):
        yield [dict(zip(columns, row, strict=True)) for row in rows]


def dataset_versions(graph: Graph) -> list[dict[str, Any]]:
    return [
        {**row, "max_event_date": row["max_event_date"].to_native()} for row in graph.query(VERSIONS)
    ]


def _staged_manifest(settings: Settings) -> dict:
    manifest = read_manifest(settings)
    if manifest["sample_hex_max"] != settings.sample_hex_max:
        raise RuntimeError(
            f"staged files were prepared with SAMPLE_HEX_MAX={manifest['sample_hex_max']!r} but "
            f"the environment says {settings.sample_hex_max!r}: run `etl prepare` again"
        )
    return manifest


def _require_same_sample(versions: list[dict[str, Any]], sample_hex_max: str) -> None:
    other = {v["sample_hex_max"] for v in versions} - {sample_hex_max}
    if other:
        raise RuntimeError(
            f"the graph holds a different customer sample ({sorted(other)}); "
            "`make reset` before loading another SAMPLE_HEX_MAX"
        )


def load_dimensions(graph: Graph, con: duckdb.DuckDBPyConnection, import_dir: Path) -> dict[str, int]:
    """MERGE customers, articles and the taxonomy. Properties owned by other layers are untouched."""
    written: dict[str, int] = {}
    for stem, batch_size, cypher in DIMENSION_LOADS:
        batches = read_batches(
            con, "SELECT * FROM read_parquet(?)", [str(import_dir / f"{stem}.parquet")], batch_size
        )
        written[stem] = graph.write_batches(stem, cypher, batches)
        log.info("merged %s: %d rows", stem, written[stem])
    return written


def _replace_dates(tx: ManagedTransaction, dates: list[date], rows: list[dict[str, Any]]) -> tuple[int, int]:
    deleted = tx.run(DELETE_PURCHASES, dates=dates).consume().counters.relationships_deleted
    created = tx.run(CREATE_PURCHASES, rows=rows).consume().counters.relationships_created
    if created != len(rows):
        raise RuntimeError(f"created {created} of {len(rows)} purchases: a customer or article is missing")
    return deleted, created


def _date_chunks(dates: list[date], staged: dict[date, int]) -> Iterator[list[date]]:
    chunk: list[date] = []
    rows = 0
    for day in dates:
        chunk.append(day)
        rows += staged.get(day, 0)
        if rows >= PURCHASE_TX_ROWS:
            yield chunk
            chunk, rows = [], 0
    if chunk:
        yield chunk


def sync_purchases(
    graph: Graph, con: duckdb.DuckDBPyConnection, files: list[Path], first: date, last: date
) -> dict[str, int]:
    """Make PURCHASED relationships dated first..last equal to the staged rows, date by date."""
    paths = [str(path) for path in files]
    staged: dict[date, int] = dict(
        con.execute(
            "SELECT t_dat, count(*) FROM read_parquet(?) WHERE t_dat BETWEEN ? AND ? GROUP BY t_dat",
            [paths, first, last],
        ).fetchall()
    )
    in_graph: dict[date, int] = {
        row["day"].to_native(): row["n"] for row in graph.query(PURCHASE_COUNTS, first=first, last=last)
    }
    stale = sorted(day for day in staged.keys() | in_graph.keys() if staged.get(day) != in_graph.get(day))
    deleted = created = 0
    with graph.session() as session:
        for dates in _date_chunks(stale, staged):
            batches = read_batches(
                con,
                "SELECT * FROM read_parquet(?) WHERE t_dat IN (SELECT unnest(?)) ORDER BY ALL",
                [paths, dates],
                PURCHASE_TX_ROWS,
            )
            rows = [row for batch in batches for row in batch]
            chunk_deleted, chunk_created = session.execute_write(_replace_dates, dates, rows)
            deleted += chunk_deleted
            created += chunk_created
    log.info("purchases %s..%s: %d dates reloaded, %d unchanged", first, last, len(stale),
             len(staged.keys() - set(stale)))
    return {
        "staged_rows": sum(staged.values()),
        "dates": len(staged),
        "dates_reloaded": len(stale),
        "created": created,
        "deleted": deleted,
    }


def sync_weekly_sales(graph: Graph, con: duckdb.DuckDBPyConnection, file: Path, through: date) -> int:
    """MERGE the weekly sales whose whole week (Monday..Sunday) is not after `through`."""
    graph.query("MERGE (t:Total {id: 'all'}) SET t:Domain")
    written = 0
    for level, owner in SALES_OWNERS.items():
        batches = read_batches(
            con,
            "SELECT * FROM read_parquet(?) WHERE level = ? AND week_start + 6 <= ? ORDER BY ALL",
            [str(file), level, through],
            NODE_BATCH,
        )
        written += graph.write_batches(
            f"weekly sales ({level})", MERGE_WEEKLY_SALES.format(owner=owner), batches
        )
    log.info("merged weekly sales through %s: %d rows", through, written)
    return written


def record_version(graph: Graph, sample_hex_max: str, max_event_date: date) -> str:
    """Create the DatasetVersion for this cutoff if it is new; the latest cutoff is the current one."""
    version_id = dataset_version_id(sample_hex_max, max_event_date)
    graph.query(
        RECORD_VERSION,
        id=version_id,
        max_event_date=max_event_date,
        sample_hex_max=sample_hex_max,
        row_counts_json=json.dumps(domain_counts(graph), sort_keys=True),
    )
    return version_id


def load(settings: Settings) -> dict[str, Any]:
    """Schema first, then the Domain layer up to the train cutoff."""
    manifest = _staged_manifest(settings)
    marks = [time.monotonic()]
    with connect(settings) as graph, duckdb.connect() as con:
        statements = apply_schema(graph, settings.schema_file)
        _require_same_sample(dataset_versions(graph), manifest["sample_hex_max"])
        marks.append(time.monotonic())
        dimensions = load_dimensions(graph, con, settings.import_dir)
        marks.append(time.monotonic())
        purchases = sync_purchases(
            graph, con, [settings.import_dir / "purchases_train.parquet"], TRAIN_START, TRAIN_END
        )
        marks.append(time.monotonic())
        weekly = sync_weekly_sales(graph, con, settings.import_dir / "weekly_sales.parquet", TRAIN_END)
        version_id = record_version(graph, manifest["sample_hex_max"], TRAIN_END)
        marks.append(time.monotonic())
        versions = dataset_versions(graph)
    steps = ("schema_s", "dimensions_s", "purchases_s", "weekly_sales_s")
    timings = {step: round(end - start, 1) for step, (start, end) in zip(steps, pairwise(marks), strict=True)}
    timings["total_s"] = round(marks[-1] - marks[0], 1)
    return {
        "command": "load",
        "dataset_version": version_id,
        "current_version": next(v["id"] for v in versions if v["is_current"]),
        "schema_statements": statements,
        "dimensions": dimensions,
        "purchases": purchases,
        "weekly_sales": weekly,
        "timings": timings,
    }


def ingest(settings: Settings, through: date) -> dict[str, Any]:
    """Append purchases and weekly sales after the train cutoff, up to `through`, from the hold-out files."""
    manifest = _staged_manifest(settings)
    if not TRAIN_END < through <= TEST_END:
        raise ValueError(f"--through must be after {TRAIN_END} and not after {TEST_END}")
    started = time.monotonic()
    with connect(settings) as graph, duckdb.connect() as con:
        versions = dataset_versions(graph)
        current = next((v for v in versions if v["is_current"]), None)
        if current is None:
            raise RuntimeError("the graph has no DatasetVersion: run `etl load` first")
        _require_same_sample(versions, manifest["sample_hex_max"])
        if through < current["max_event_date"]:
            raise ValueError(f"the graph is already at {current['max_event_date']}; cannot ingest backwards")
        purchases = sync_purchases(
            graph,
            con,
            [settings.holdout_dir / "val.parquet", settings.holdout_dir / "test.parquet"],
            TRAIN_END + timedelta(days=1),
            through,
        )
        weekly = sync_weekly_sales(
            graph, con, settings.holdout_dir / "weekly_sales_holdout.parquet", through
        )
        version_id = record_version(graph, manifest["sample_hex_max"], through)
    return {
        "command": "ingest",
        "previous_version": current["id"],
        "dataset_version": version_id,
        "max_event_date": through.isoformat(),
        "purchases": purchases,
        "weekly_sales": weekly,
        "timings": {"total_s": round(time.monotonic() - started, 1)},
    }
