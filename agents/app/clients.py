"""HTTP clients for the gateway and ml services. The agents service holds no Neo4j credentials:
everything it reads or writes goes through these two clients."""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import Any

import httpx


class ToolFailure(Exception):
    """A gateway/ml call that returned an error. The message is meant for the model."""

    def __init__(self, status: int, message: str, tool_call_id: str | None = None) -> None:
        super().__init__(message)
        self.status, self.message, self.tool_call_id = status, message, tool_call_id

    def __str__(self) -> str:
        ref = f" (tool_call_id {self.tool_call_id})" if self.tool_call_id else ""
        return f"HTTP {self.status}: {self.message}{ref}"


@dataclass(frozen=True)
class Caller:
    """Identity sent with every tool call: the gateway checks it against the run."""

    role: str
    agent_id: str
    run_id: str

    def headers(self) -> dict[str, str]:
        return {"X-Agent-Role": self.role, "X-Agent-Id": self.agent_id, "X-Run-Id": self.run_id}


def _error(response: httpx.Response) -> ToolFailure:
    try:
        body = response.json()
    except ValueError:
        return ToolFailure(response.status_code, response.text[:500] or response.reason_phrase)
    if isinstance(body, dict):
        message = body.get("error") or body.get("detail") or str(body)[:500]
        return ToolFailure(response.status_code, str(message), body.get("tool_call_id"))
    return ToolFailure(response.status_code, str(body)[:500])


class Gateway:
    def __init__(self, base_url: str, timeout_s: float) -> None:
        self.http = httpx.Client(base_url=base_url, timeout=timeout_s)
        self._catalog: dict[str, dict[str, Any]] | None = None
        self._lock = Lock()

    def close(self) -> None:
        self.http.close()

    def _post(self, path: str, body: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
        try:
            response = self.http.post(path, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise ToolFailure(503, f"gateway unreachable ({type(exc).__name__})") from exc
        if response.status_code >= 400:
            raise _error(response)
        return response.json()

    def health(self) -> dict[str, Any]:
        return self.http.get("/health").json()

    def catalog(self) -> dict[str, dict[str, Any]]:
        """Tool catalog (name -> entry), fetched once; the gateway owns names, schemas and roles."""
        with self._lock:
            if self._catalog is None:
                response = self.http.get("/tools")
                response.raise_for_status()
                self._catalog = {t["name"]: t for t in response.json()["tools"]}
            return self._catalog

    def start_run(self, *, goal: str, role: str, agent_id: str, model: str | None, thread_id: str | None,
                  parent_run_id: str | None, arm: str | None, experiment: str | None) -> str:
        body = {"goal": goal[:2000], "role": role, "agent_id": agent_id, "model": model, "thread_id": thread_id,
                "parent_run_id": parent_run_id, "arm": arm, "experiment": experiment}
        return self._post("/runs/start", {k: v for k, v in body.items() if v is not None})["run_id"]

    def end_run(self, run_id: str, *, status: str, tokens_in: int, tokens_out: int, cache_read_tokens: int,
                summary: str | None) -> dict[str, Any]:
        return self._post(f"/runs/{run_id}/end", {
            "status": status, "tokens_in": tokens_in, "tokens_out": tokens_out,
            "cache_read_tokens": cache_read_tokens, "summary": (summary or "")[:2000] or None})

    def call(self, tool: str, args: dict[str, Any], caller: Caller) -> dict[str, Any]:
        """POST /tools/{tool}; returns {ok, result, tool_call_id, cache_hit} or raises ToolFailure."""
        return self._post(f"/tools/{tool}", args, caller.headers())


class Ml:
    def __init__(self, base_url: str, timeout_s: float) -> None:
        self.http = httpx.Client(base_url=base_url, timeout=timeout_s)

    def close(self) -> None:
        self.http.close()

    def health(self) -> dict[str, Any]:
        return self.http.get("/health").json()

    def request(self, method: str, path: str, caller: Caller, *, body: dict[str, Any] | None = None,
                params: dict[str, Any] | None = None) -> Any:
        # ml does not authorise callers; the headers make its logs attributable to a run.
        try:
            response = self.http.request(method, path, json=body, params=params, headers=caller.headers())
        except httpx.HTTPError as exc:
            raise ToolFailure(503, f"ml unreachable ({type(exc).__name__})") from exc
        if response.status_code >= 400:
            raise _error(response)
        return response.json()
