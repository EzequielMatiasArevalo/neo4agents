"""The running agents API (uvicorn in this container, port 8000)."""

from __future__ import annotations

import os

import httpx
import pytest

BASE_URL = os.environ.get("AGENTS_URL", "http://127.0.0.1:8000")


@pytest.fixture(scope="module")
def api() -> httpx.Client:
    with httpx.Client(base_url=BASE_URL, timeout=120) as client:
        yield client


def test_health_reports_mode_and_dependencies(api: httpx.Client) -> None:
    body = api.get("/health").json()
    assert body["status"] == "ok" and body["gateway"] == "ok" and body["ml"] == "ok"
    assert body["llm_mode"] in ("mock", "anthropic")
    assert set(body["efforts"]) == {"supervisor", "analyst", "recommender", "forecaster", "critic", "curator"}


def test_ask_returns_answer_run_usage_and_steps(api: httpx.Client) -> None:
    response = api.post("/ask", json={"question": "What can you help me with?", "arm": "B"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer"] and body["run_id"] and body["thread_id"] and body["arm"] == "B"
    assert body["usage"]["model_calls"] >= 1 and isinstance(body["steps"], list)


def test_ask_rejects_invalid_bodies(api: httpx.Client) -> None:
    for payload in ({}, {"question": ""}, {"question": "x", "arm": "C"}, {"question": "x", "extra": 1}):
        response = api.post("/ask", json=payload)
        assert response.status_code == 422 and response.json()["ok"] is False
