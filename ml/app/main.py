"""ml service: GDS analytics, embeddings, recommenders, evaluation and forecasting (ARCHITECTURE.md s5.1)."""

from __future__ import annotations

import logging
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any, Literal

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException

from . import evaluation, forecasting, gds_pipeline, recs
from .config import Settings
from .db import ApiError, Graph
from .embeddings import Embedder, refresh_articles

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)  # schema-exists / unknown-property chatter
log = logging.getLogger("ml")

class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmbedRequest(Body):
    texts: list[str] = Field(min_length=1, max_length=256)
    kind: Literal["query", "passage"] = "query"


class ArticleEmbeddingRequest(Body):
    only_missing: bool = True


class GraphRefreshRequest(Body):
    steps: list[str] | None = None


class RecsRequest(Body):
    customer_id: str
    k: int = Field(12, ge=1, le=100)
    strategy: str = "hybrid"
    persist: bool = False


class EvalRequest(Body):
    split: Literal["val", "test"]
    strategies: list[str] | None = None
    k: int = Field(12, ge=1, le=100)
    max_users: int | None = Field(None, ge=1)
    tune: bool | None = None  # hybrid weight tuning; defaults to true on val, refused on test


class ForecastRefreshRequest(Body):
    levels: list[str] | None = None
    horizon_weeks: int = 4


class ForecastDemandRequest(Body):
    level: str
    ids: list[str] = Field(min_length=1, max_length=500)
    horizon_weeks: int = 4
    refresh: bool = False


class ForecastEvalRequest(Body):
    level: str


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings.from_env()
    app.state.settings = settings
    app.state.graph = Graph(settings)
    app.state.embedder = Embedder(settings)
    app.state.job_lock = threading.Lock()
    yield
    app.state.graph.close()


app = FastAPI(title="neo4agents ml", lifespan=lifespan)


@app.exception_handler(ApiError)
async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse({"ok": False, "error": exc.message}, status_code=exc.status)


@app.exception_handler(HTTPException)
async def _http_error(_: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse({"ok": False, "error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
    return JSONResponse({"ok": False, "error": errors}, status_code=422)


@app.exception_handler(Exception)
async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error")
    return JSONResponse({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, status_code=500)


def graph() -> Graph:
    return app.state.graph


@contextmanager
def exclusive(job: str) -> Iterator[None]:
    """Heavy jobs (GDS, embeddings, forecasts, evaluation) run one at a time."""
    lock: threading.Lock = app.state.job_lock
    if not lock.acquire(blocking=False):
        raise ApiError(409, f"another heavy job is running; retry {job} later")
    try:
        yield
    finally:
        lock.release()


def heavy[T](job: str, fn: Callable[[], T]) -> T:
    with exclusive(job):
        return fn()


@app.get("/health")
def health() -> dict[str, Any]:
    ok = graph().ping()
    try:
        version = graph().data_version().id if ok else None
    except ApiError:
        version = None
    return {"status": "ok" if ok else "degraded", "neo4j": ok, "data_version": version,
            "embed_model": app.state.embedder.model_name}


@app.post("/embed")
def embed(req: EmbedRequest) -> dict[str, Any]:
    embedder: Embedder = app.state.embedder
    vectors = embedder.embed(req.texts, req.kind)
    return {"model": embedder.model_name, "dims": embedder.dims, "vectors": vectors.round(6).tolist()}


@app.post("/embeddings/articles/refresh")
def articles_refresh(req: ArticleEmbeddingRequest) -> dict[str, Any]:
    return heavy("embeddings", lambda: refresh_articles(graph(), app.state.embedder, req.only_missing))


@app.post("/graph/refresh")
def graph_refresh(req: GraphRefreshRequest) -> dict[str, Any]:
    steps = req.steps or list(gds_pipeline.STEPS)
    gds_pipeline.validate_steps(steps)
    return {"steps": heavy("graph refresh", lambda: gds_pipeline.refresh(graph(), steps))}


@app.get("/recs/strategies")
def strategies() -> dict[str, Any]:
    latest = {r["strategy"]: r["e"] for r in graph().query(
        "MATCH (e:EvalRun) WITH e ORDER BY e.created_at DESC "
        "WITH e.strategy AS strategy, collect(e)[0] AS e "
        "RETURN strategy, e {.key, .split, .cutoff, .as_of, .k, .map, .recall, .ndcg, .hit_rate, .coverage, "
        ".n_users, .data_version, .model_key, created_at: toString(e.created_at)} AS e")}
    described = {**{n: s.description for n, s in recs.BASE.items()}, "hybrid": recs.HYBRID_DESCRIPTION}
    return {"strategies": [{"name": n, "description": d, "latest_eval": latest.get(n)} for n, d in described.items()]}


@app.post("/recs")
def recommend(req: RecsRequest) -> dict[str, Any]:
    g = graph()
    if not g.query("MATCH (c:Customer {customer_id: $id}) RETURN c.customer_id AS id", id=req.customer_id):
        raise ApiError(404, f"unknown customer_id {req.customer_id!r}")
    as_of = g.data_version().max_event_date
    ranked, model_key = recs.recommend(g, [req.customer_id], req.strategy, req.k, as_of)
    top = ranked.get(req.customer_id, [])
    details = recs.article_details(g, [a for a, _, _ in top])
    items = [{"article_id": a, "prod_name": details[a]["prod_name"],
              "product_type_name": details[a]["product_type_name"], "score": round(s, 6), "sources": src}
             for a, s, src in top]
    out: dict[str, Any] = {"customer_id": req.customer_id, "strategy": req.strategy,
                           "as_of": as_of.isoformat(), "items": items}
    if model_key:
        out["model_key"] = model_key
    if req.persist:
        out["rec_set_key"] = recs.persist(g, req.customer_id, req.strategy, req.k, as_of, items, model_key)
    return out


@app.post("/eval/run")
def eval_run(req: EvalRequest) -> dict[str, Any]:
    return heavy("evaluation", lambda: evaluation.run_eval(
        graph(), app.state.settings, req.split, req.strategies, req.k, req.max_users, req.tune))


@app.get("/series")
def get_series(level: str = Query(...), target_id: str = Query(...)) -> dict[str, Any]:
    return forecasting.series(graph(), level, target_id)


@app.post("/forecast/refresh")
def forecast_refresh(req: ForecastRefreshRequest) -> dict[str, Any]:
    return heavy("forecast refresh", lambda: forecasting.refresh(graph(), req.levels, req.horizon_weeks))


@app.post("/forecast/demand")
def forecast_demand(req: ForecastDemandRequest) -> dict[str, Any]:
    return forecasting.demand(graph(), req.level, req.ids, req.horizon_weeks, req.refresh)


@app.post("/forecast/eval")
def forecast_eval(req: ForecastEvalRequest) -> dict[str, Any]:
    return forecasting.evaluate(graph(), app.state.settings, req.level)
