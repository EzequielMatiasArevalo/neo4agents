"""Pure functions: no database needed."""

from __future__ import annotations

from datetime import date

import pytest

from etl.config import Settings, dataset_version_id
from etl.graph import schema_names, split_statements
from etl.load import PURCHASE_TX_ROWS, _date_chunks, _require_same_sample


def test_split_statements_drops_comments_and_blank_statements() -> None:
    text = "// header\nCREATE INDEX a IF NOT EXISTS FOR (n:A) ON (n.x);\n\n// note\nRETURN 1;\n"
    assert split_statements(text) == ["CREATE INDEX a IF NOT EXISTS FOR (n:A) ON (n.x)", "RETURN 1"]


def test_schema_file_declares_every_domain_and_derived_object(settings: Settings) -> None:
    names = schema_names(settings.schema_file)
    assert len(names) == len(set(names)) == len(split_statements(settings.schema_file.read_text()))
    assert {"customer_customer_id_unique", "article_article_id_unique", "weekly_sales_key_unique",
            "dataset_version_id_unique", "forecast_key_unique", "purchased_date", "article_ft",
            "article_text_vec", "article_fastrp_vec"} <= set(names)
    assert all("IF NOT EXISTS" in statement for statement in split_statements(settings.schema_file.read_text()))


def test_dataset_version_id_is_deterministic() -> None:
    assert dataset_version_id("0d", date(2020, 9, 7)) == "hm-0d-2020-09-07"


@pytest.mark.parametrize("value", ["d", "0D0", "zz", "0x"])
def test_sample_hex_max_is_validated(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("SAMPLE_HEX_MAX", value)
    with pytest.raises(ValueError):
        Settings.from_env()


def test_password_is_not_in_the_settings_repr(settings: Settings) -> None:
    assert settings.neo4j_password and settings.neo4j_password not in repr(settings)


def test_date_chunks_cover_every_date_once_and_bound_transaction_size() -> None:
    dates = [date(2020, 1, day) for day in range(1, 11)]
    staged = {day: PURCHASE_TX_ROWS // 2 for day in dates[:-1]}  # the last date exists only in the graph
    chunks = list(_date_chunks(dates, staged))
    assert [day for chunk in chunks for day in chunk] == dates
    assert all(sum(staged.get(day, 0) for day in chunk) <= PURCHASE_TX_ROWS for chunk in chunks)


def test_a_different_customer_sample_in_the_graph_is_refused() -> None:
    _require_same_sample([{"sample_hex_max": "0d"}], "0d")
    with pytest.raises(RuntimeError, match="different customer sample"):
        _require_same_sample([{"sample_hex_max": "0d"}], "1a")
