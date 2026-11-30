"""Settings from the environment. Secrets are read here and never logged or returned."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal

ROLES = ("supervisor", "analyst", "recommender", "forecaster", "critic", "curator")
Role = Literal["supervisor", "analyst", "recommender", "forecaster", "critic", "curator"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]
EFFORTS = ("low", "medium", "high", "xhigh", "max")

# Which model env var each role uses (contract 5.3): the critic is the judge.
MODEL_VAR: dict[str, str] = {
    "supervisor": "SUPERVISOR_MODEL", "analyst": "WORKER_MODEL", "recommender": "WORKER_MODEL",
    "forecaster": "WORKER_MODEL", "curator": "WORKER_MODEL", "critic": "JUDGE_MODEL",
}
MODEL_DEFAULT = {"SUPERVISOR_MODEL": "claude-opus-5-5", "WORKER_MODEL": "claude-sonnet-5-5",
                 "JUDGE_MODEL": "claude-haiku-5-5"}
# Effort is always sent explicitly (Opus 5.5 and Haiku 5.5 default to medium, Sonnet 5.5 to high).
EFFORT_DEFAULT: dict[str, Effort] = {
    "supervisor": "high", "analyst": "medium", "recommender": "medium", "forecaster": "medium",
    "critic": "medium", "curator": "low",
}


@dataclass(frozen=True)
class Limits:
    """Loop bounds per agent invocation (also enforced by middleware)."""

    model_calls: int = 14
    tool_calls: int = 16
    recursion: int = 40
    supervisor_model_calls: int = 10
    supervisor_tool_calls: int = 10
    supervisor_recursion: int = 30


@dataclass(frozen=True)
class Settings:
    gateway_url: str
    ml_url: str
    llm_mode: Literal["anthropic", "mock"]
    models: dict[str, str]
    efforts: dict[str, Effort]
    agent_prefix: str = "n4a"
    checkpoint_path: str = "/data/checkpoints.sqlite"
    http_timeout_s: float = 60.0
    ml_timeout_s: float = 900.0
    max_tokens: int = 16000
    server_fallbacks: bool = True
    anthropic_base_url: str | None = None
    limits: Limits = field(default_factory=Limits)

    def agent_id(self, role: str) -> str:
        return f"{self.agent_prefix}-{role}"


def resolve_mode(raw: str, has_key: bool) -> Literal["anthropic", "mock"]:
    mode = raw.strip().lower() or "auto"
    if mode == "auto":
        return "anthropic" if has_key else "mock"
    if mode == "anthropic":
        if not has_key:
            raise RuntimeError("LLM_MODE=anthropic needs ANTHROPIC_API_KEY; use LLM_MODE=auto or mock")
        return "anthropic"
    if mode == "mock":
        return "mock"
    raise RuntimeError(f"LLM_MODE must be auto, anthropic or mock, not {raw!r}")


def _effort(role: str) -> Effort:
    value = os.environ.get(f"{role.upper()}_EFFORT", EFFORT_DEFAULT[role]).strip().lower()
    if value not in EFFORTS:
        raise RuntimeError(f"{role.upper()}_EFFORT must be one of {', '.join(EFFORTS)}")
    return value  # type: ignore[return-value]


def load_settings(**overrides: object) -> Settings:
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
    values: dict[str, object] = {
        "gateway_url": os.environ.get("GATEWAY_URL", "http://gateway:8000").rstrip("/"),
        "ml_url": os.environ.get("ML_URL", "http://ml:8000").rstrip("/"),
        "llm_mode": resolve_mode(os.environ.get("LLM_MODE", "auto"), has_key),
        "models": {r: os.environ.get(MODEL_VAR[r], "").strip() or MODEL_DEFAULT[MODEL_VAR[r]] for r in ROLES},
        "efforts": {r: _effort(r) for r in ROLES},
        "agent_prefix": os.environ.get("AGENT_ID_PREFIX", "n4a"),
        "checkpoint_path": os.environ.get("CHECKPOINT_PATH", "/data/checkpoints.sqlite"),
        "server_fallbacks": os.environ.get("ANTHROPIC_SERVER_FALLBACKS", "true").lower() != "false",
        "anthropic_base_url": os.environ.get("ANTHROPIC_BASE_URL") or None,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]
