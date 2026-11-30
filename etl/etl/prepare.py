"""Stage the H&M files with DuckDB: sample, taxonomy, weekly sales and hold-out parquet files.

Outputs (all deterministic for a given input and SAMPLE_HEX_MAX):
  data/import/   customers, articles, taxonomy tables, purchases_train, weekly_sales, manifest.json
  data/holdout/  val, test, weekly_sales_holdout
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import UTC, date, datetime
from pathlib import Path

import duckdb

from .config import TEST_END, TRAIN_END, TRAIN_START, VAL_END, WEEKLY_START, Settings

log = logging.getLogger(__name__)

PURCHASE_COLUMNS = (
    "{'t_dat': 'DATE', 'customer_id': 'VARCHAR', 'article_id': 'VARCHAR', "
    "'price': 'DOUBLE', 'sales_channel_id': 'INTEGER'}"
)

# Functional dependencies the graph model relies on (key column -> dependent column).
REQUIRED_DEPENDENCIES: tuple[tuple[str, str], ...] = (
    ("product_type_no", "product_type_name"),
    ("product_type_no", "product_group_name"),
    ("department_no", "department_name"),
    ("department_no", "section_no"),
    ("department_no", "index_code"),
    ("department_no", "garment_group_no"),
    ("section_no", "section_name"),
    ("index_code", "index_name"),
    ("index_code", "index_group_no"),
    ("index_group_no", "index_group_name"),
    ("garment_group_no", "garment_group_name"),
    ("colour_group_code", "colour_group_name"),
)

TAXONOMY_KEYS: tuple[str, ...] = (
    "product_code", "product_type_no", "product_group_name", "department_no", "section_no",
    "index_code", "index_group_no", "garment_group_no", "colour_group_code",
)

# Staged taxonomy tables: file stem -> SELECT over the cleaned articles table.
TAXONOMY_TABLES: dict[str, str] = {
    "products": "SELECT DISTINCT product_code FROM articles",
    "product_groups": "SELECT DISTINCT product_group_name AS name FROM articles",
    "product_types": (
        "SELECT DISTINCT product_type_no, product_type_name AS name, product_group_name FROM articles"
    ),
    "index_groups": "SELECT DISTINCT index_group_no, index_group_name AS name FROM articles",
    "indexes": "SELECT DISTINCT index_code, index_name AS name, index_group_no FROM articles",
    "sections": "SELECT DISTINCT section_no, section_name AS name FROM articles",
    "garment_groups": "SELECT DISTINCT garment_group_no, garment_group_name AS name FROM articles",
    "colours": "SELECT DISTINCT colour_group_code, colour_group_name AS name FROM articles",
    "departments": (
        "SELECT DISTINCT department_no, department_name AS name, section_no, index_code, "
        "garment_group_no FROM articles"
    ),
}

ARTICLES_SQL = """
CREATE TABLE articles AS
SELECT
  article_id,
  product_code,
  trim(prod_name) AS prod_name,
  nullif(trim(detail_desc), '') AS detail_desc,
  concat_ws('. ', trim(prod_name), product_type_name, colour_group_name,
            nullif(trim(detail_desc), '')) AS text,
  product_type_no, product_type_name, product_group_name,
  graphical_appearance_name,
  colour_group_code, colour_group_name,
  department_no, department_name,
  index_code, index_name,
  index_group_no, index_group_name,
  section_no, section_name,
  garment_group_no, garment_group_name
FROM read_csv(?, header = true, all_varchar = true)
"""

CUSTOMERS_SQL = """
CREATE TABLE customers AS
SELECT
  customer_id,
  TRY_CAST(age AS INTEGER) AS age,
  club_member_status,
  CASE WHEN fashion_news_frequency = 'None' THEN 'NONE' ELSE fashion_news_frequency END
    AS fashion_news_frequency,
  coalesce(TRY_CAST(Active AS DOUBLE) = 1, false) AS active
FROM read_csv(?, header = true, all_varchar = true)
WHERE right(customer_id, 2) < ?
"""

PURCHASES_SQL = f"""
CREATE TABLE purchases AS
SELECT t_dat, customer_id, article_id, price, sales_channel_id
FROM read_csv(?, header = true, columns = {PURCHASE_COLUMNS})
WHERE t_dat >= ? AND right(customer_id, 2) < ?
"""

# One pass over the full file (all customers, all dates). Revenue is summed as DECIMAL so the
# result does not depend on thread order.
WEEKLY_BASE_SQL = f"""
CREATE TABLE weekly_base AS
SELECT
  CAST(date_trunc('week', t.t_dat) AS DATE) AS week_start,
  a.product_type_no, a.department_no, a.index_group_no,
  count(*) AS units,
  sum(CAST(t.price AS DECIMAL(24, 18))) AS revenue,
  max(t.t_dat) AS max_t_dat
FROM read_csv(?, header = true, columns = {PURCHASE_COLUMNS}) t
LEFT JOIN articles a USING (article_id)
GROUP BY ALL
"""

WEEKLY_SPARSE_SQL = """
CREATE TABLE weekly_sparse AS
SELECT 'product_type' AS level, product_type_no AS target_id, week_start,
       sum(units) AS units, sum(revenue) AS revenue
FROM weekly_base WHERE week_start BETWEEN $first_week AND $last_week GROUP BY ALL
UNION ALL
SELECT 'department', department_no, week_start, sum(units), sum(revenue)
FROM weekly_base WHERE week_start BETWEEN $first_week AND $last_week GROUP BY ALL
UNION ALL
SELECT 'index_group', index_group_no, week_start, sum(units), sum(revenue)
FROM weekly_base WHERE week_start BETWEEN $first_week AND $last_week GROUP BY ALL
UNION ALL
SELECT 'total', 'all', week_start, sum(units), sum(revenue)
FROM weekly_base WHERE week_start BETWEEN $first_week AND $last_week GROUP BY ALL
"""

# Dense series: every week from a series' first sale to the last complete week, zero-filled.
WEEKLY_SQL = """
CREATE TABLE weekly AS
WITH grid AS (
  SELECT level, target_id,
         CAST(unnest(generate_series(CAST(min(week_start) AS TIMESTAMP),
                                     CAST($last_week AS TIMESTAMP), INTERVAL 7 DAY)) AS DATE)
           AS week_start
  FROM weekly_sparse
  GROUP BY level, target_id
)
SELECT
  g.level || ':' || g.target_id || ':' || strftime(g.week_start, '%Y-%m-%d') AS key,
  g.level, g.target_id, g.week_start,
  CAST(coalesce(s.units, 0) AS BIGINT) AS units,
  coalesce(CAST(s.revenue AS DOUBLE), 0.0) AS revenue
FROM grid g
LEFT JOIN weekly_sparse s USING (level, target_id, week_start)
"""


def _connect(tmp_dir: Path) -> duckdb.DuckDBPyConnection:
    tmp_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("SET memory_limit = '1400MB'")
    con.execute("SET threads = 6")
    con.execute("SET temp_directory = ?", [str(tmp_dir)])
    return con


def _scalar(con: duckdb.DuckDBPyConnection, sql: str, params: list | dict | None = None):
    return con.execute(sql, params or []).fetchone()[0]


def _check_articles(con: duckdb.DuckDBPyConnection) -> None:
    bad_ids = _scalar(
        con, "SELECT count(*) FROM articles WHERE NOT regexp_full_match(article_id, '[0-9]{10}')"
    )
    duplicates = _scalar(con, "SELECT count(*) - count(DISTINCT article_id) FROM articles")
    if bad_ids or duplicates:
        raise ValueError(f"articles.csv: {bad_ids} malformed and {duplicates} duplicate article_id")
    null_keys = _scalar(
        con, "SELECT count(*) FROM articles WHERE " + " OR ".join(f"{k} IS NULL" for k in TAXONOMY_KEYS)
    )
    if null_keys:
        raise ValueError(f"articles.csv: {null_keys} rows with a null taxonomy key")
    for key, dependent in REQUIRED_DEPENDENCIES:
        violations = _scalar(
            con,
            f"SELECT count(*) FROM (SELECT {key} FROM articles GROUP BY {key} "
            f"HAVING count(DISTINCT {dependent}) > 1)",
        )
        if violations:
            raise ValueError(f"articles.csv: {key} -> {dependent} fails for {violations} keys")


def _check_purchases(con: duckdb.DuckDBPyConnection) -> None:
    orphans = _scalar(
        con,
        "SELECT (SELECT count(*) FROM purchases p ANTI JOIN customers c USING (customer_id)) + "
        "(SELECT count(*) FROM purchases p ANTI JOIN articles a USING (article_id))",
    )
    nulls = _scalar(
        con,
        "SELECT count(*) FROM purchases WHERE t_dat IS NULL OR customer_id IS NULL "
        "OR article_id IS NULL OR price IS NULL OR sales_channel_id IS NULL",
    )
    if orphans or nulls:
        raise ValueError(f"transactions: {orphans} rows without customer/article, {nulls} with nulls")


def _write(con: duckdb.DuckDBPyConnection, select_sql: str, path: Path, params: list | None = None) -> int:
    """Write a fully ordered SELECT to parquet through a temp file; return the row count."""
    tmp = path.with_suffix(".parquet.tmp")
    con.execute(
        f"COPY ({select_sql} ORDER BY ALL) TO '{tmp}' (FORMAT parquet, COMPRESSION zstd)", params or []
    )
    tmp.replace(path)
    return _scalar(con, "SELECT count(*) FROM read_parquet(?)", [str(path)])


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def prepare(settings: Settings) -> dict:
    """Run the whole staging step and return the manifest that is also written to disk."""
    started = time.monotonic()
    raw = settings.raw_dir
    sources = {name: raw / f"{name}.csv" for name in ("articles", "customers", "transactions_train")}
    for path in sources.values():
        if not path.is_file():
            raise FileNotFoundError(f"missing raw file {path}")
    settings.import_dir.mkdir(parents=True, exist_ok=True)
    settings.holdout_dir.mkdir(parents=True, exist_ok=True)
    tx_csv = str(sources["transactions_train"])
    hex_max = settings.sample_hex_max
    con = _connect(settings.tmp_dir)
    files: dict[str, dict] = {}

    def stage(stem: str, select_sql: str, directory: Path, params: list | None = None) -> None:
        path = directory / f"{stem}.parquet"
        rows = _write(con, select_sql, path, params)
        files[f"{directory.name}/{path.name}"] = {"rows": rows, "sha256": _sha256(path)}
        log.info("staged %s: %d rows", path, rows)

    con.execute(ARTICLES_SQL, [str(sources["articles"])])
    _check_articles(con)
    stage("articles", "SELECT * FROM articles", settings.import_dir)
    for stem, sql in TAXONOMY_TABLES.items():
        stage(stem, sql, settings.import_dir)

    con.execute(CUSTOMERS_SQL, [str(sources["customers"]), hex_max])
    stage("customers", "SELECT * FROM customers", settings.import_dir)

    log.info("scanning transactions for the customer sample (ids ending below '%s')", hex_max)
    con.execute(PURCHASES_SQL, [tx_csv, TRAIN_START, hex_max])
    _check_purchases(con)
    stage("purchases_train", "SELECT * FROM purchases WHERE t_dat <= ?", settings.import_dir, [TRAIN_END])
    stage("val", "SELECT * FROM purchases WHERE t_dat > ? AND t_dat <= ?", settings.holdout_dir,
          [TRAIN_END, VAL_END])
    stage("test", "SELECT * FROM purchases WHERE t_dat > ? AND t_dat <= ?", settings.holdout_dir,
          [VAL_END, TEST_END])

    log.info("scanning the full transaction file for weekly sales")
    con.execute(WEEKLY_BASE_SQL, [tx_csv])
    unknown_articles = _scalar(con, "SELECT count(*) FROM weekly_base WHERE product_type_no IS NULL")
    if unknown_articles:
        raise ValueError("transactions reference article ids that are missing from articles.csv")
    max_t_dat: date = _scalar(con, "SELECT max(max_t_dat) FROM weekly_base")
    # Monday of the last week whose seven days are all present in the file.
    last_week: date = _scalar(
        con, "SELECT CAST(date_trunc('week', CAST(? AS DATE) + 1) - INTERVAL 7 DAY AS DATE)", [max_t_dat]
    )
    con.execute(WEEKLY_SPARSE_SQL, {"first_week": WEEKLY_START, "last_week": last_week})
    con.execute(WEEKLY_SQL, {"last_week": last_week})
    # A week belongs to the graph once its last day (Sunday) is not after the train cutoff.
    stage("weekly_sales", "SELECT * FROM weekly WHERE week_start + 6 <= ?", settings.import_dir, [TRAIN_END])
    stage("weekly_sales_holdout", "SELECT * FROM weekly WHERE week_start + 6 > ?", settings.holdout_dir,
          [TRAIN_END])

    manifest = {
        "source": "hm",
        "sample_hex_max": hex_max,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "duckdb_version": duckdb.__version__,
        "train_start": TRAIN_START.isoformat(),
        "train_end": TRAIN_END.isoformat(),
        "val_end": VAL_END.isoformat(),
        "test_end": TEST_END.isoformat(),
        "weekly_start": WEEKLY_START.isoformat(),
        "weekly_last_complete_week": last_week.isoformat(),
        "raw_max_t_dat": max_t_dat.isoformat(),
        "raw_bytes": {name: path.stat().st_size for name, path in sources.items()},
        "raw_transaction_rows": int(_scalar(con, "SELECT sum(units) FROM weekly_base")),
        "files": files,
        "elapsed_s": round(time.monotonic() - started, 1),
    }
    con.close()
    settings.manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def read_manifest(settings: Settings) -> dict:
    if not settings.manifest_path.is_file():
        raise FileNotFoundError(f"{settings.manifest_path} not found: run `etl prepare` first")
    return json.loads(settings.manifest_path.read_text())
