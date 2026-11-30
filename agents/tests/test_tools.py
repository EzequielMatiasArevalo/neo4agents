"""Tool wrappers against the live gateway and ml services."""

from __future__ import annotations

import json

import pytest
from langchain_core.tools import ToolException
from pydantic import ValidationError

from app.agents import AgentSystem, on_tool_error
from app.clients import ToolFailure
from app.fixtures import Fixtures
from app.runs import RunContext
from app.tools.gateway_tools import gateway_tool
from app.tools.ml_tools import ml_tool
from app.tools.toolsets import GATEWAY_TOOLS, ML_TOOLS


def test_catalog_has_every_gateway_tool_and_allows_its_roles(system: AgentSystem) -> None:
    catalog = system.gateway.catalog()
    for role, names in GATEWAY_TOOLS.items():
        for name in names:
            assert name in catalog, f"{name} missing from the gateway catalog"
            assert role in catalog[name]["roles"], f"gateway does not allow {role} to call {name}"


def test_gateway_tool_returns_result_with_citable_tool_call_id(system: AgentSystem, run_ctx: RunContext) -> None:
    tool = gateway_tool(system.gateway, run_ctx, system.gateway.catalog()["run_template"])
    out = json.loads(tool.invoke({"name": "data_version_info"}))
    assert out["tool_call_id"] and out["result"]["rows"][0]["id"]
    assert out["result"]["result_id"]
    step = run_ctx.trace[-1]
    assert (step.tool, step.ok, step.service) == ("run_template", True, "gateway")
    assert step.tool_call_id == out["tool_call_id"]


def test_template_cache_hit_is_reported(system: AgentSystem, run_ctx: RunContext, fx: Fixtures) -> None:
    tool = gateway_tool(system.gateway, run_ctx, system.gateway.catalog()["run_template"])
    args = {"name": "sales_total", "params": {"level": "total", "target_id": "all", "from_week": fx.window[0],
                                              "to_week": fx.window[1]}}
    tool.invoke(args)
    second = json.loads(tool.invoke(args))
    assert second["cache_hit"] is True and run_ctx.trace[-1].cache_hit


def test_gateway_error_becomes_tool_exception_with_status(system: AgentSystem, run_ctx: RunContext) -> None:
    tool = gateway_tool(system.gateway, run_ctx, system.gateway.catalog()["get_knowledge"])
    with pytest.raises(ToolException) as err:
        tool.invoke({"id": "00000000-0000-0000-0000-000000000000"})
    assert "HTTP 404" in str(err.value) and "tool_call_id" in str(err.value)
    assert run_ctx.trace[-1].ok is False


def test_gateway_validates_arguments_and_roles(system: AgentSystem, run_ctx: RunContext) -> None:
    catalog = system.gateway.catalog()
    with pytest.raises(ToolException, match="HTTP 422"):
        gateway_tool(system.gateway, run_ctx, catalog["search_knowledge"]).invoke({"query": "x" * 600})
    # Wrapping a tool the role may not call does not bypass the gateway's role check.
    with pytest.raises(ToolException, match="HTTP 403"):
        gateway_tool(system.gateway, run_ctx, catalog["review_knowledge"]).invoke(
            {"id": "00000000-0000-0000-0000-000000000000", "verdict": "approve", "notes": "test"})


def test_ml_tools_against_live_service(system: AgentSystem, run_ctx: RunContext, fx: Fixtures) -> None:
    strategies = json.loads(ml_tool(system.ml, run_ctx, "list_rec_strategies").invoke({}))["strategies"]
    assert {s["name"] for s in strategies} >= {"hybrid", "popular", "repurchase"}
    series = json.loads(ml_tool(system.ml, run_ctx, "get_sales_series").invoke(
        {"level": "product_type", "target_id": fx.product_types[0], "last_weeks": 6}))
    assert len(series["points"]) == 6 and series["weeks_available"] > 6
    forecast = json.loads(ml_tool(system.ml, run_ctx, "forecast_demand").invoke(
        {"level": "product_type", "ids": [fx.product_types[0]]}))["forecasts"][0]
    assert forecast["key"].startswith(f"product_type:{fx.product_types[0]}:") and len(forecast["yhat"]) >= 4
    recs = json.loads(ml_tool(system.ml, run_ctx, "recommend_articles").invoke(
        {"customer_id": fx.customers[0], "k": 5, "persist": False}))
    assert len(recs["items"]) == 5 and all(len(i["article_id"]) == 10 for i in recs["items"])
    assert [s.service for s in run_ctx.trace[-4:]] == ["ml"] * 4


def test_ml_tool_input_validation_and_upstream_errors(system: AgentSystem, run_ctx: RunContext) -> None:
    with pytest.raises(ValidationError):
        ml_tool(system.ml, run_ctx, "recommend_articles").invoke({"customer_id": "not-a-customer"})
    with pytest.raises(ToolException, match="get_sales_series failed: HTTP 4"):
        ml_tool(system.ml, run_ctx, "get_sales_series").invoke({"level": "department", "target_id": "99999999"})


def test_tool_errors_are_returned_to_the_model_not_raised() -> None:
    class Request:
        tool_call = {"name": "get_knowledge"}

    assert on_tool_error(ToolException("boom"), Request()) == "ERROR from get_knowledge: boom"
    assert "HTTP 409" in on_tool_error(ToolFailure(409, "conflict"), Request())  # type: ignore[operator]
    assert on_tool_error(RuntimeError("bug"), Request()) is None  # programming errors propagate


def test_every_ml_tool_is_used_by_some_role() -> None:
    from app.tools.ml_tools import ML_TOOLS as DEFINED

    assert set(DEFINED) == {n for names in ML_TOOLS.values() for n in names}
