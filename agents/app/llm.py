"""Chat model per role: Claude through langchain-anthropic, or the scripted mock."""

from __future__ import annotations

import os
from typing import Any

from langchain_core.language_models import BaseChatModel

from .config import Settings
from .mock import ScriptedChatModel

# Models that accept the server-side refusal fallback (beta). Haiku 5.5 has none.
FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-1", "claude-fable-5-2")
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def anthropic_kwargs(role: str, settings: Settings) -> dict[str, Any]:
    """Constructor arguments for ChatAnthropic. Deliberately absent: temperature, top_p, top_k (rejected by
    current models) and any tool_choice (forced tool use returns 400 on Opus 5.5 / Sonnet 5.5)."""
    model = settings.models[role]
    kwargs: dict[str, Any] = {
        "model": model,
        "max_tokens": settings.max_tokens,
        "thinking": {"type": "adaptive"},  # thinking cannot be disabled on Opus 5.5; effort is the control
        "effort": settings.efforts[role],
        "max_retries": 2,
        "default_request_timeout": 600,
    }
    if settings.anthropic_base_url:
        kwargs["anthropic_api_url"] = settings.anthropic_base_url
    if settings.server_fallbacks and model in FALLBACK_MODELS:
        kwargs["betas"] = [FALLBACK_BETA]
        kwargs["model_kwargs"] = {"fallbacks": "default"}
    return kwargs


def make_model(role: str, settings: Settings) -> BaseChatModel:
    if settings.llm_mode == "mock":
        return ScriptedChatModel(role=role)
    from langchain_anthropic import ChatAnthropic  # imported lazily: mock mode needs no Anthropic client

    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("LLM_MODE resolved to anthropic but ANTHROPIC_API_KEY is empty")
    return ChatAnthropic(**anthropic_kwargs(role, settings))
