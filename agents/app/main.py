"""agents API (contract 5.3): POST /ask, GET /health."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .agents import AgentSystem
from .clients import ToolFailure
from .config import load_settings

log = logging.getLogger("agents")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = load_settings()
    app.state.system = AgentSystem.open(settings)
    log.info("LLM_MODE=%s models=%s", settings.llm_mode, settings.models)
    yield
    app.state.system.close()


app = FastAPI(title="neo4agents agents", version="1.0.0", lifespan=lifespan)


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.:\-]{1,100}$")
    arm: Literal["A", "B"] | None = None


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"ok": False, "error": message}, status_code=status)


@app.exception_handler(RequestValidationError)
async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
    return _error(422, "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())[:500])


@app.exception_handler(ToolFailure)
async def _upstream(_: Request, exc: ToolFailure) -> JSONResponse:
    return _error(502, f"upstream service error: {exc}")


@app.exception_handler(Exception)
async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error")
    return _error(500, f"internal error ({type(exc).__name__})")


@app.post("/ask")
async def ask(body: AskRequest, request: Request) -> dict[str, Any]:
    system: AgentSystem = request.app.state.system
    result = await run_in_threadpool(system.ask, body.question, thread_id=body.thread_id, arm=body.arm)
    return result.as_dict()


@app.get("/health")
async def health(request: Request) -> JSONResponse:
    system: AgentSystem = request.app.state.system

    def probe(fetch: Any) -> str:
        try:
            return str(fetch().get("status", "unknown"))
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            return f"unreachable ({type(exc).__name__})"

    gateway = await run_in_threadpool(probe, system.gateway.health)
    ml = await run_in_threadpool(probe, system.ml.health)
    settings = system.settings
    body = {"status": "ok" if gateway == "ok" and ml == "ok" else "degraded", "llm_mode": settings.llm_mode,
            "models": settings.models, "efforts": settings.efforts, "gateway": gateway, "ml": ml}
    return JSONResponse(body, status_code=200 if gateway == "ok" else 503)
