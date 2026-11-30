"""Gateway tools as LangChain tools. Name, description and JSON input schema come from the gateway catalog
(GET /tools), which validates every call again with extra="forbid"; this wrapper only adds the run's identity
headers, records the call in the trace and turns gateway errors into ToolException for the model."""

from __future__ import annotations

import time
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool, ToolException

from ..clients import Gateway, ToolFailure
from ..runs import RunContext
from .render import render

RECORD_TOOLS = frozenset({"record_finding", "record_insight", "record_hypothesis", "record_decision",
                          "record_procedure"})


def _track(ctx: RunContext, name: str, args: dict[str, Any], result: Any) -> str:
    """Remember which knowledge this run produced or used; returns a short trace note."""
    if name in RECORD_TOOLS and isinstance(result, dict) and result.get("id"):
        ctx.produced.append(result["id"])
        return f"{result.get('action')} {result.get('kind')} {result['id'][:8]} ({result.get('status')})"
    if name == "mark_used":
        ctx.used.extend(i for i in args.get("ids", []) if i not in ctx.used)
        return f"used {len(args.get('ids', []))}"
    if name == "search_knowledge" and isinstance(result, dict):
        return f"{len(result.get('items', []))} items"
    if name == "run_template":
        return str(args.get("name", ""))
    if name == "review_knowledge" and isinstance(result, dict):
        return f"{result.get('verdict')} -> {result.get('status')}"
    if name in ("enqueue_task", "claim_task", "complete_task") and isinstance(result, dict):
        task = result.get("task") or result
        return str((task or {}).get("task_id") or "none")[:8]
    return ""


def invoke(gateway: Gateway, ctx: RunContext, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Call a gateway tool as `ctx`, trace it and track knowledge ids; raises ToolFailure."""
    started = time.perf_counter()
    try:
        body = gateway.call(name, args, ctx.caller)
    except ToolFailure as exc:
        ctx.record(name, False, started, "gateway", tool_call_id=exc.tool_call_id, note=exc.message[:80])
        raise
    note = _track(ctx, name, args, body.get("result"))
    ctx.record(name, True, started, "gateway", cache_hit=bool(body.get("cache_hit")),
               tool_call_id=body.get("tool_call_id"), note=note)
    return body


def gateway_tool(gateway: Gateway, ctx: RunContext, entry: dict[str, Any]) -> BaseTool:
    name = entry["name"]

    def run(**args: Any) -> str:
        try:
            body = invoke(gateway, ctx, name, args)
        except ToolFailure as exc:
            raise ToolException(f"{name} failed: {exc}") from exc
        return render({"tool_call_id": body.get("tool_call_id"), "cache_hit": body.get("cache_hit"),
                       "result": body.get("result")})

    return StructuredTool(name=name, description=entry["description"], args_schema=entry["input_schema"],
                          func=run)
