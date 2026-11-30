"""Row-count and integrity checks: the graph must equal the staged files up to max_event_date."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb

from .checks import Check, expect
from .config import TEST_END, TRAIN_END, TRAIN_START, VAL_END, Settings
from .graph import DOMAIN_LABELS, Graph, connect, domain_counts, schema_names
from .load import ARTICLE_BATCH, dataset_versions, read_batches
from .prepare import read_manifest

# Staged table -> node label with one node per row.
NODE_FILES: dict[str, str] = {
    "customers": "Customer", "articles": "Article", "products": "Product",
    "product_types": "ProductType", "product_groups": "ProductGroup", "departments": "Department",
    "sections": "Section", "indexes": "Index", "index_groups": "IndexGroup",
    "garment_groups": "GarmentGroup", "colours": "Colour",
}

# (label, relationship type): every node of the label has exactly one outgoing relationship of the type.
SINGLE_PARENT: tuple[tuple[str, str], ...] = (
    ("Article", "VARIANT_OF"), ("Article", "OF_TYPE"), ("Article", "IN_DEPARTMENT"),
    ("Article", "HAS_COLOUR"), ("ProductType", "IN_GROUP"), ("Department", "IN_SECTION"),
    ("Department", "IN_INDEX"), ("Department", "IN_GARMENT_GROUP"), ("Index", "IN_INDEX_GROUP"),
)

# Staged table -> pattern that must match once per staged row (the taxonomy edges are the staged ones).
EDGE_PATTERNS: dict[str, str] = {
    "product_types": "(:ProductType {product_type_no: row.product_type_no})"
                     "-[:IN_GROUP]->(:ProductGroup {name: row.product_group_name})",
    "indexes": "(:Index {index_code: row.index_code})"
               "-[:IN_INDEX_GROUP]->(:IndexGroup {index_group_no: row.index_group_no})",
    "departments": "(d:Department {department_no: row.department_no})"
                   "-[:IN_SECTION]->(:Section {section_no: row.section_no}), "
                   "(d)-[:IN_INDEX]->(:Index {index_code: row.index_code}), "
                   "(d)-[:IN_GARMENT_GROUP]->(:GarmentGroup {garment_group_no: row.garment_group_no})",
    "articles": "(a:Article {article_id: row.article_id})"
                "-[:VARIANT_OF]->(:Product {product_code: row.product_code}), "
                "(a)-[:OF_TYPE]->(:ProductType {product_type_no: row.product_type_no}), "
                "(a)-[:IN_DEPARTMENT]->(:Department {department_no: row.department_no}), "
                "(a)-[:HAS_COLOUR]->(:Colour {colour_group_code: row.colour_group_code})",
}


def _one(con: duckdb.DuckDBPyConnection, sql: str, params: list[Any] | None = None) -> Any:
    return con.execute(sql, params or []).fetchone()[0]


def _staged_file_checks(settings: Settings, con: duckdb.DuckDBPyConnection, manifest: dict) -> list[Check]:
    mismatched = [
        name
        for name, meta in manifest["files"].items()
        if _one(con, "SELECT count(*) FROM read_parquet(?)", [str(settings.data_dir / name)]) != meta["rows"]
    ]
    ranges = {
        "import/purchases_train.parquet": (TRAIN_START, TRAIN_END),
        "holdout/val.parquet": (TRAIN_END + timedelta(days=1), VAL_END),
        "holdout/test.parquet": (VAL_END + timedelta(days=1), TEST_END),
    }
    out_of_range = {
        name: _one(
            con,
            "SELECT count(*) FROM read_parquet(?) WHERE t_dat < ? OR t_dat > ?",
            [str(settings.data_dir / name), first, last],
        )
        for name, (first, last) in ranges.items()
    }
    outside_sample = sum(
        _one(
            con,
            "SELECT count(*) FROM read_parquet(?) WHERE right(customer_id, 2) >= ?",
            [str(settings.data_dir / name), manifest["sample_hex_max"]],
        )
        for name in (*ranges, "import/customers.parquet")
    )
    return [
        expect("staged.files_match_manifest", not mismatched, mismatched or f"{len(manifest['files'])} files"),
        expect("staged.split_date_ranges", not any(out_of_range.values()), out_of_range),
        expect("staged.customer_sample", outside_sample == 0, f"{outside_sample} rows outside the sample"),
    ]


def _version_checks(versions: list[dict[str, Any]], manifest: dict) -> list[Check]:
    current = [v for v in versions if v["is_current"]]
    ok = (
        len(current) == 1
        and current[0]["sample_hex_max"] == manifest["sample_hex_max"]
        and TRAIN_END <= current[0]["max_event_date"] <= TEST_END
        and current[0]["max_event_date"] == max(v["max_event_date"] for v in versions)
    )
    return [expect("version.one_current", ok, [v["id"] for v in current] or "no current DatasetVersion")]


def _node_checks(graph: Graph, settings: Settings, con: duckdb.DuckDBPyConnection, counts: dict) -> list[Check]:
    checks = []
    for stem, label in NODE_FILES.items():
        staged = _one(con, "SELECT count(*) FROM read_parquet(?)", [str(settings.import_dir / f"{stem}.parquet")])
        checks.append(expect(f"nodes.{label}", counts["nodes"][label] == staged,
                             f"graph {counts['nodes'][label]}, staged {staged}"))
    checks.append(expect("nodes.Total", counts["nodes"]["Total"] == 1, f"graph {counts['nodes']['Total']}"))
    unlabelled = graph.scalar(
        "MATCH (n:" + "|".join(DOMAIN_LABELS) + ") WHERE NOT n:Domain RETURN count(n)"
    )
    checks.append(expect("nodes.domain_layer_label", unlabelled == 0, f"{unlabelled} nodes without :Domain"))
    bad_ids = graph.scalar(
        "MATCH (a:Article) WHERE NOT (a.article_id IS :: STRING NOT NULL AND a.article_id =~ '0[0-9]{9}') "
        "RETURN count(a)"
    )
    checks.append(expect("articles.id_is_10_char_string_with_leading_zero", bad_ids == 0,
                         f"{bad_ids} article ids malformed"))
    return checks


def _taxonomy_checks(graph: Graph, settings: Settings, con: duckdb.DuckDBPyConnection) -> list[Check]:
    checks = []
    for label, rel in SINGLE_PARENT:
        violations = graph.scalar(
            f"MATCH (n:{label}) WHERE COUNT {{ (n)-[:{rel}]->() }} <> 1 RETURN count(n)"
        )
        checks.append(expect(f"taxonomy.{label}.{rel}.exactly_one", violations == 0, f"{violations} violations"))
    for stem, pattern in EDGE_PATTERNS.items():
        path = str(settings.import_dir / f"{stem}.parquet")
        staged = _one(con, "SELECT count(*) FROM read_parquet(?)", [path])
        matched = sum(
            graph.scalar(f"UNWIND $rows AS row MATCH {pattern} RETURN count(*)", rows=rows)
            for rows in read_batches(con, "SELECT * FROM read_parquet(?)", [path], ARTICLE_BATCH)
        )
        checks.append(expect(f"taxonomy.{stem}.edges_match_staged", matched == staged,
                             f"graph {matched}, staged {staged}"))
    return checks


def _purchase_checks(
    graph: Graph, settings: Settings, con: duckdb.DuckDBPyConnection, counts: dict, max_event_date: date
) -> list[Check]:
    files = [
        str(settings.import_dir / "purchases_train.parquet"),
        str(settings.holdout_dir / "val.parquet"),
        str(settings.holdout_dir / "test.parquet"),
    ]
    staged: dict[date, int] = dict(
        con.execute(
            "SELECT t_dat, count(*) FROM read_parquet(?) WHERE t_dat <= ? GROUP BY t_dat", [files, max_event_date]
        ).fetchall()
    )
    in_graph = {
        row["day"].to_native(): row["n"]
        for row in graph.query("MATCH ()-[r:PURCHASED]->() RETURN r.date AS day, count(*) AS n")
    }
    differing = sorted(str(day) for day in staged.keys() | in_graph.keys() if staged.get(day) != in_graph.get(day))
    late = sum(n for day, n in in_graph.items() if day is None or day > max_event_date)
    early = sum(n for day, n in in_graph.items() if day is not None and day < TRAIN_START)
    malformed = graph.scalar(
        "MATCH (c)-[r:PURCHASED]->(a) "
        "WHERE NOT (c:Customer AND a:Article AND r.date IS :: DATE NOT NULL "
        "AND r.price IS :: FLOAT NOT NULL AND r.channel IS :: INTEGER NOT NULL) RETURN count(r)"
    )
    total = counts["relationships"]["PURCHASED"]
    return [
        expect("purchases.count", total == sum(staged.values()), f"graph {total}, staged {sum(staged.values())}"),
        expect("purchases.per_date_counts", not differing, f"{len(differing)} dates differ {differing[:5]}"),
        expect("purchases.none_after_max_event_date", late == 0, f"{late} after {max_event_date}"),
        expect("purchases.none_before_train_start", early == 0, f"{early} before {TRAIN_START}"),
        expect("purchases.endpoints_and_property_types", malformed == 0, f"{malformed} malformed"),
    ]


def _weekly_checks(
    graph: Graph, settings: Settings, con: duckdb.DuckDBPyConnection, counts: dict, max_event_date: date
) -> list[Check]:
    files = [
        str(settings.import_dir / "weekly_sales.parquet"),
        str(settings.holdout_dir / "weekly_sales_holdout.parquet"),
    ]
    staged = {
        level: (rows, int(units))
        for level, rows, units in con.execute(
            "SELECT level, count(*), sum(units) FROM read_parquet(?) WHERE week_start + 6 <= ? GROUP BY level",
            [files, max_event_date],
        ).fetchall()
    }
    in_graph = {
        row["level"]: (row["n"], row["units"])
        for row in graph.query(
            "MATCH (w:WeeklySales) RETURN w.level AS level, count(*) AS n, sum(w.units) AS units"
        )
    }
    units = {level: stats[1] for level, stats in in_graph.items()}
    late = graph.scalar(
        "MATCH (w:WeeklySales) WHERE w.week_start + duration('P6D') > $d OR w.week_start.dayOfWeek <> 1 "
        "RETURN count(w)", d=max_event_date,
    )
    unowned = graph.scalar(
        "MATCH (w:WeeklySales) "
        "WHERE COUNT { (w)<-[:HAS_SALES]-() } <> 1 OR w.key <> w.level + ':' + w.target_id + ':' + toString(w.week_start) "
        "RETURN count(w)"
    )
    total = counts["nodes"]["WeeklySales"]
    return [
        expect("weekly.rows_and_units_per_level", staged == in_graph, f"graph {in_graph}"),
        expect("weekly.levels_sum_to_the_same_total", len(in_graph) == 4 and len(set(units.values())) == 1, units),
        expect("weekly.whole_weeks_up_to_max_event_date", late == 0, f"{late} late or not starting on Monday"),
        expect("weekly.one_owner_and_consistent_key", unowned == 0, f"{unowned} of {total} violations"),
    ]


def _schema_checks(graph: Graph, schema_file: Path) -> list[Check]:
    constraints = {row["name"] for row in graph.query("SHOW CONSTRAINTS YIELD name")}
    indexes = {row["name"]: row["state"] for row in graph.query("SHOW INDEXES YIELD name, state")}
    declared = schema_names(schema_file)
    missing = [name for name in declared if name not in constraints and name not in indexes]
    offline = [name for name, state in indexes.items() if state != "ONLINE"]
    language = graph.query("SHOW DATABASES YIELD name, defaultLanguage WHERE name = $db", db=graph.database)
    return [
        expect("schema.declared_objects_exist", not missing, missing or f"{len(declared)} constraints and indexes"),
        expect("schema.indexes_online", not offline, offline or f"{len(indexes)} indexes ONLINE"),
        expect("schema.default_language_cypher_25", language[0]["defaultLanguage"] == "CYPHER 25",
               language[0]["defaultLanguage"]),
    ]


def verify(settings: Settings) -> list[Check]:
    manifest = read_manifest(settings)
    with connect(settings) as graph, duckdb.connect() as con:
        checks = _staged_file_checks(settings, con, manifest)
        versions = dataset_versions(graph)
        checks += _version_checks(versions, manifest)
        checks += _schema_checks(graph, settings.schema_file)
        if not versions:
            return checks
        max_event_date = max(v["max_event_date"] for v in versions)
        counts = domain_counts(graph)
        checks += _node_checks(graph, settings, con, counts)
        checks += _taxonomy_checks(graph, settings, con)
        checks += _purchase_checks(graph, settings, con, counts, max_event_date)
        checks += _weekly_checks(graph, settings, con, counts, max_event_date)
    return checks
