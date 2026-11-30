"""Fixtures for tests that run inside the etl container against the live stack."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator

import duckdb
import pytest
from neo4j.exceptions import ServiceUnavailable

from etl.config import Settings
from etl.graph import Graph, connect
from etl.prepare import read_manifest

SCRATCH = os.environ.get("ETL_SCRATCH") == "1"


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings.from_env()


@pytest.fixture(scope="session")
def manifest(settings: Settings) -> dict:
    return read_manifest(settings)


@pytest.fixture(scope="session")
def graph(settings: Settings) -> Iterator[Graph]:
    deadline = time.monotonic() + 120
    while True:
        try:
            with connect(settings) as connected:
                yield connected
                return
        except ServiceUnavailable:
            if time.monotonic() > deadline:
                raise
            time.sleep(2)


@pytest.fixture()
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect() as connection:
        yield connection
