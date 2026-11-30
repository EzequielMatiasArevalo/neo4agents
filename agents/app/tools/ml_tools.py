"""Typed tools over the ml service (contract 5.1). ml does not record ToolCalls, so these calls appear only in
the client-side trace; what they persist (RecSet, Forecast, AnalyticsRun) is citable evidence in the graph."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Literal

from langchain_core.tools import BaseTool, StructuredTool, ToolException
from pydantic import BaseModel, ConfigDict, Field

from ..clients import Ml, ToolFailure
from ..runs import RunContext
from .render import render

Level = Literal["product_type", "department", "index_group", "total"]
Strategy = Literal["hybrid", "popular", "repurchase", "item_cf", "emb_knn", "content"]
TargetId = Field(pattern=r"^(-?\d{1,8}|all)$", description="product_type_no, department_no or index_group_no; "
                                                            "'all' for level total")


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Args):
    pass


class RecommendArgs(_Args):
    customer_id: str = Field(pattern=r"^[0-9a-f]{64}$", description="64-hex customer_id")
    strategy: Strategy = Field("hybrid", description="Strategy name from list_rec_strategies")
    k: int = Field(12, ge=1, le=50, description="Number of articles")
    persist: bool = Field(True, description="Store the list as a RecSet node (citable, reusable by others)")


class SeriesArgs(_Args):
    level: Level
    target_id: str = TargetId
    last_weeks: int = Field(26, ge=4, le=120, description="How many most recent weeks to return")


class ForecastArgs(_Args):
    level: Level
    ids: list[str] = Field(min_length=1, max_length=20, description="target ids of the level ('all' for total)")
    horizon_weeks: int = Field(4, ge=1, le=12)


class GraphRefreshArgs(_Args):
    steps: list[Literal["similarity_cf", "fastrp", "knn_emb", "segments"]] | None = Field(
        None, description="Steps to recompute (default all). Takes about a minute; run only when analytics are "
                          "missing or older than the current data version")


def _round(values: list[Any] | None, digits: int = 1) -> list[Any]:
    return [round(v, digits) if isinstance(v, float) else v for v in values or []]


def _strategies(ml: Ml, ctx: RunContext, _: NoArgs) -> Any:
    out = []
    for s in ml.request("GET", "/recs/strategies", ctx.caller)["strategies"]:
        ev = s.get("latest_eval") or {}
        out.append({"name": s["name"], "description": s["description"],
                    "latest_eval": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in ev.items()
                                    if k in ("key", "split", "k", "map", "recall", "ndcg", "hit_rate", "coverage",
                                             "n_users", "as_of", "data_version")} or None})
    return {"strategies": out, "evidence_hint": "cite an evaluation as {type: EvalRun, id: latest_eval.key}"}


def _recommend(ml: Ml, ctx: RunContext, args: RecommendArgs) -> Any:
    out = ml.request("POST", "/recs", ctx.caller, body=args.model_dump())
    for item in out.get("items", []):
        item["score"] = round(item.get("score") or 0.0, 5)
    return out


def _series(ml: Ml, ctx: RunContext, args: SeriesArgs) -> Any:
    out = ml.request("GET", "/series", ctx.caller, params={"level": args.level, "target_id": args.target_id})
    points = out.get("points", [])
    out["points"] = [{"week_start": p["week_start"], "units": p["units"]} for p in points[-args.last_weeks:]]
    out["weeks_available"] = len(points)
    return out


def _forecast(ml: Ml, ctx: RunContext, args: ForecastArgs) -> Any:
    out = ml.request("POST", "/forecast/demand", ctx.caller, body={**args.model_dump(), "refresh": False})
    keep = ("key", "level", "target_id", "as_of", "horizon", "ds", "yhat", "lo80", "hi80", "lo95", "hi95",
            "model_key", "backtest_mase", "backtest_wape", "valid_until")
    forecasts = [{k: _round(f[k]) if isinstance(f.get(k), list) else f.get(k) for k in keep}
                 for f in out.get("forecasts", [])]
    return {"as_of": out.get("as_of"), "forecasts": forecasts, "computed": out.get("computed", []),
            "evidence_hint": "cite a forecast as {type: Forecast, id: key}"}


def _refresh(ml: Ml, ctx: RunContext, args: GraphRefreshArgs) -> Any:
    return ml.request("POST", "/graph/refresh", ctx.caller, body={"steps": args.steps} if args.steps else {})


ML_TOOLS: dict[str, tuple[type[_Args], Callable[[Ml, RunContext, Any], Any], str]] = {
    "list_rec_strategies": (NoArgs, _strategies,
        "List the recommendation strategies with descriptions and their latest validation-week evaluation "
        "(MAP@12, recall, NDCG, hit rate, coverage, EvalRun key)."),
    "recommend_articles": (RecommendArgs, _recommend,
        "Next-week purchase recommendations for one customer from the ml service with the chosen strategy. "
        "With persist=true the list is stored as a RecSet node."),
    "get_sales_series": (SeriesArgs, _series,
        "Weekly unit sales history of one series (product type, department, index group or total) from the "
        "graph, most recent weeks last."),
    "forecast_demand": (ForecastArgs, _forecast,
        "Weekly demand forecast with 80/95% intervals for series of one level. Returns the stored current "
        "Forecast (computing and storing it if missing) with its model and backtest error; cite it by key."),
    "refresh_graph_analytics": (GraphRefreshArgs, _refresh,
        "Recompute the ml graph analytics (co-purchase similarity, FastRP embeddings, kNN, segments). "
        "Writes AnalyticsRun evidence. Slow; only when analytics_runs shows them missing or stale."),
}


def ml_tool(ml: Ml, ctx: RunContext, name: str) -> BaseTool:
    schema, fn, description = ML_TOOLS[name]

    def run(**kwargs: Any) -> str:
        started = time.perf_counter()
        try:
            result = fn(ml, ctx, schema(**kwargs))
        except ToolFailure as exc:
            ctx.record(name, False, started, "ml", note=exc.message[:80])
            raise ToolException(f"{name} failed: {exc}") from exc
        ctx.record(name, True, started, "ml")
        return render(result)

    return StructuredTool.from_function(func=run, name=name, description=description, args_schema=schema)
