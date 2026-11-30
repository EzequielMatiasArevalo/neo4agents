"""The staged files under data/import and data/holdout (output of `etl prepare`)."""

from __future__ import annotations

from datetime import date

import duckdb

from etl.config import TEST_END, TRAIN_END, TRAIN_START, VAL_END, WEEKLY_START, Settings


def _one(con: duckdb.DuckDBPyConnection, sql: str, params: list | None = None):
    return con.execute(sql, params or []).fetchone()


def test_all_articles_are_kept_with_10_char_ids(settings: Settings, con: duckdb.DuckDBPyConnection) -> None:
    rows, distinct, with_zero, shortest = _one(
        con,
        "SELECT count(*), count(DISTINCT article_id), count(*) FILTER (article_id LIKE '0%'), min(length(article_id)) "
        "FROM read_parquet(?)",
        [str(settings.import_dir / "articles.parquet")],
    )
    assert (rows, distinct, with_zero, shortest) == (105_542, 105_542, 105_542, 10)


def test_article_text_is_built_from_the_four_fields(settings: Settings, con: duckdb.DuckDBPyConnection) -> None:
    text, described = _one(
        con,
        "SELECT text, detail_desc FROM read_parquet(?) WHERE article_id = '0108775015'",
        [str(settings.import_dir / "articles.parquet")],
    )
    assert text == f"Strap top. Vest top. Black. {described}"
    no_description = _one(
        con,
        "SELECT count(*) FILTER (text LIKE '%. ') , count(*) FROM read_parquet(?) WHERE detail_desc IS NULL",
        [str(settings.import_dir / "articles.parquet")],
    )
    assert no_description[0] == 0 and no_description[1] > 0


def test_customer_sample_follows_the_hex_rule(settings: Settings, manifest: dict, con: duckdb.DuckDBPyConnection) -> None:
    hex_max = manifest["sample_hex_max"]
    for name in ("import/customers", "import/purchases_train", "holdout/val", "holdout/test"):
        outside = _one(
            con,
            "SELECT count(*) FROM read_parquet(?) WHERE right(customer_id, 2) >= ? OR length(customer_id) <> 64",
            [str(settings.data_dir / f"{name}.parquet"), hex_max],
        )[0]
        assert outside == 0, name


def test_splits_are_disjoint_and_cover_the_contract_ranges(settings: Settings, con: duckdb.DuckDBPyConnection) -> None:
    expected = {
        "import/purchases_train": (TRAIN_START, TRAIN_END),
        "holdout/val": (date(2020, 9, 8), VAL_END),
        "holdout/test": (date(2020, 9, 15), TEST_END),
    }
    for name, bounds in expected.items():
        observed = _one(con, "SELECT min(t_dat), max(t_dat) FROM read_parquet(?)", [str(settings.data_dir / f"{name}.parquet")])
        assert observed == bounds, name


def test_purchases_reference_staged_customers_and_articles(settings: Settings, con: duckdb.DuckDBPyConnection) -> None:
    files = [str(settings.import_dir / "purchases_train.parquet"), str(settings.holdout_dir / "val.parquet"),
             str(settings.holdout_dir / "test.parquet")]
    orphans = _one(
        con,
        "SELECT count(*) FROM read_parquet(?) p "
        "WHERE customer_id NOT IN (SELECT customer_id FROM read_parquet(?)) "
        "OR article_id NOT IN (SELECT article_id FROM read_parquet(?))",
        [files, str(settings.import_dir / "customers.parquet"), str(settings.import_dir / "articles.parquet")],
    )[0]
    assert orphans == 0


def test_weekly_series_are_dense_monday_weeks_split_at_the_train_cutoff(
    settings: Settings, manifest: dict, con: duckdb.DuckDBPyConnection
) -> None:
    train = str(settings.import_dir / "weekly_sales.parquet")
    holdout = str(settings.holdout_dir / "weekly_sales_holdout.parquet")
    last_week = date.fromisoformat(manifest["weekly_last_complete_week"])
    gaps, not_monday, bad_keys, first = _one(
        con,
        "WITH s AS (SELECT level, target_id, count(*) AS n, min(week_start) AS a, max(week_start) AS b "
        "           FROM read_parquet(?) GROUP BY ALL) "
        "SELECT (SELECT count(*) FROM s WHERE n <> datediff('week', a, b) + 1 OR b <> ?), "
        "       (SELECT count(*) FROM read_parquet(?) WHERE isodow(week_start) <> 1), "
        "       (SELECT count(*) FROM read_parquet(?) WHERE key <> level || ':' || target_id || ':' || strftime(week_start, '%Y-%m-%d')), "
        "       (SELECT min(a) FROM s)",
        [[train, holdout], last_week, [train, holdout], [train, holdout]],
    )
    assert (gaps, not_monday, bad_keys, first) == (0, 0, 0, WEEKLY_START)
    assert _one(con, "SELECT max(week_start + 6) FROM read_parquet(?)", [train])[0] <= TRAIN_END
    assert _one(con, "SELECT min(week_start + 6) FROM read_parquet(?)", [holdout])[0] > TRAIN_END


def test_weekly_levels_add_up_to_the_full_file(settings: Settings, manifest: dict, con: duckdb.DuckDBPyConnection) -> None:
    files = [str(settings.import_dir / "weekly_sales.parquet"), str(settings.holdout_dir / "weekly_sales_holdout.parquet")]
    units = dict(con.execute("SELECT level, sum(units) FROM read_parquet(?) GROUP BY level", [files]).fetchall())
    assert set(units) == {"product_type", "department", "index_group", "total"}
    assert len(set(units.values())) == 1
    # Only the days outside whole weeks (before the first Monday, after the last Sunday) are left out.
    assert 0 < manifest["raw_transaction_rows"] - units["total"] < 0.01 * manifest["raw_transaction_rows"]
