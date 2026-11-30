"""kg-gateway: the one guarded path for agent reads and writes of the Knowledge, Ops and Meta layers
(docs/ARCHITECTURE.md section 5.2)."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from neo4j.exceptions import Neo4jError, ServiceUnavailable
from starlette.exceptions import HTTPException

from . import registry, tools  # noqa: F401 - importing tools registers the catalog
from .catalog import TOOLS
from .config import load_settings
from .db import DB
from .embed import Embedder
from .errors import ToolError
from .runtime import CallError, Services, dispatch, end_run, start_run

log = logging.getLogger("gateway")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def _connect(db: DB, attempts: int = 60) -> None:
    for attempt in range(attempts):
        if db.ping():
            return
        log.info("waiting for neo4j (%d/%d)", attempt + 1, attempts)
        time.sleep(2)
    raise RuntimeError("neo4j is not reachable")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = load_settings()
    db = DB(settings)
    await run_in_threadpool(_connect, db)
    version = await run_in_threadpool(registry.seed, db)
    embedder = Embedder(settings.embed_model, settings.embed_cache)
    threading.Thread(target=_load_embedder, args=(embedder,), daemon=True).start()
    app.state.svc = Services(settings, db, embedder, registry.RegistryCache(db))
    log.info("schema v%d seeded; %d tools", version, len(TOOLS))
    yield
    db.close()


def _load_embedder(embedder: Embedder) -> None:
    try:
        embedder.load()
        log.info("embedding model %s loaded", embedder.model_name)
    except Exception:  # noqa: BLE001 - reported by /health; retried lazily on first use
        log.exception("embedding model failed to load")


app = FastAPI(title="kg-gateway", version="1.0.0", lifespan=lifespan)


def _error(status: int, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"ok": False, "error": message, **extra}, status_code=status)


@app.exception_handler(CallError)
async def _call_error(_: Request, exc: CallError) -> JSONResponse:
    return _error(exc.status, exc.message, tool_call_id=exc.tool_call_id)


@app.exception_handler(ToolError)
async def _tool_error(_: Request, exc: ToolError) -> JSONResponse:
    return _error(exc.status, exc.message)


@app.exception_handler(ServiceUnavailable)
async def _unavailable(_: Request, exc: ServiceUnavailable) -> JSONResponse:
    return _error(503, "database unavailable; retry shortly")


@app.exception_handler(Neo4jError)
async def _neo4j(_: Request, exc: Neo4jError) -> JSONResponse:
    log.warning("neo4j error %s", exc.code)
    return _error(500, f"database error {exc.code}")


@app.exception_handler(HTTPException)
async def _http(_: Request, exc: HTTPException) -> JSONResponse:
    return _error(exc.status_code, str(exc.detail))


@app.exception_handler(RequestValidationError)
async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
    return _error(422, "invalid request")


@app.exception_handler(Exception)
async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error")
    return _error(500, f"internal error ({type(exc).__name__})")


async def _json(request: Request) -> Any:
    raw = await request.body()
    if not raw.strip():
        return {}
    try:
        return await request.json()
    except ValueError:
        raise ToolError(400, "the body is not valid JSON") from None


@app.get("/health")
async def health(request: Request) -> JSONResponse:
    svc: Services = request.app.state.svc

    def probe() -> dict[str, Any]:
        up = svc.db.ping()
        info: dict[str, Any] = {"neo4j": up, "data_version": None, "schema_version": None}
        if up:
            row = svc.db.read("""OPTIONAL MATCH (d:DatasetVersion {is_current: true})
                                 WITH d ORDER BY d.loaded_at DESC LIMIT 1
                                 OPTIONAL MATCH (v:SchemaVersion:Meta)
                                 RETURN d.id AS dv, max(v.version) AS sv""")[0]
            info.update(data_version=row["dv"], schema_version=row["sv"])
        return info

    info = await run_in_threadpool(probe)
    embedder = svc.embedder
    status = "ok" if info["neo4j"] and embedder.ready else "degraded"
    body = {"status": status, **info, "embed_model": embedder.model_name, "embed_ready": embedder.ready,
            "tools": len(TOOLS)}
    if embedder.error:
        body["embed_error"] = embedder.error
    return JSONResponse(body, status_code=200 if info["neo4j"] else 503)


@app.get("/tools")
async def list_tools(role: str | None = None) -> dict[str, Any]:
    entries = [t.entry() for t in TOOLS.values() if role is None or role in t.roles]
    return {"ok": True, "tools": entries}


@app.post("/runs/start")
async def runs_start(request: Request) -> dict[str, Any]:
    return await run_in_threadpool(start_run, request.app.state.svc, await _json(request))


@app.post("/runs/{run_id}/end")
async def runs_end(run_id: str, request: Request) -> dict[str, Any]:
    return await run_in_threadpool(end_run, request.app.state.svc, run_id, await _json(request))


@app.post("/tools/{name}")
async def call_tool(name: str, request: Request) -> JSONResponse:
    body = await _json(request)
    headers = {k.lower(): v for k, v in request.headers.items()}
    status, payload = await run_in_threadpool(dispatch, request.app.state.svc, name, headers, body)
    return JSONResponse(payload, status_code=status)
