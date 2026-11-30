"""Tool catalog: every tool is a function `(ctx, args) -> Out` registered with its kind and roles. The
description is the function docstring; the input schema is the Pydantic model of `args`."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, get_type_hints

from pydantic import BaseModel, ConfigDict

KINDS = ("read", "guarded_read", "knowledge_write", "review", "curation", "task", "schema")


class Args(BaseModel):
    """Base for every tool input: unknown fields are rejected, strings are stripped."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


@dataclass
class Out:
    result: Any
    rows: int = 0
    cache_hit: bool = False
    outcome: str | None = None
    target_id: str | None = None
    recorded: bool = False  # the handler already wrote its ToolCall inside its own transaction


@dataclass(frozen=True)
class Tool:
    name: str
    kind: str
    description: str
    roles: tuple[str, ...]
    model: type[Args]
    handler: Callable[[Any, Any], Out]
    writes: bool
    schema: dict[str, Any] = field(default_factory=dict)

    def entry(self) -> dict[str, Any]:
        return {"name": self.name, "kind": self.kind, "description": self.description,
                "input_schema": self.schema, "roles": list(self.roles)}


TOOLS: dict[str, Tool] = {}


Handler = Callable[..., Out]


def tool(kind: str, roles: tuple[str, ...], *, writes: bool = False) -> Callable[[Handler], Handler]:
    assert kind in KINDS, kind

    def register(fn: Handler) -> Handler:
        hints = get_type_hints(fn)
        model = hints[list(inspect.signature(fn).parameters)[1]]
        description = " ".join(inspect.getdoc(fn).split())  # type: ignore[union-attr]
        TOOLS[fn.__name__] = Tool(fn.__name__, kind, description, tuple(roles), model, fn, writes,
                                  _compact(model.model_json_schema()))
        return fn

    return register


def _compact(schema: Any) -> Any:
    """Drop Pydantic's auto-generated titles to keep tool schemas small (they are sent to the model)."""
    if isinstance(schema, dict):
        return {k: _compact(v) for k, v in schema.items()
                if not (k == "title" and isinstance(v, str))}
    if isinstance(schema, list):
        return [_compact(v) for v in schema]
    return schema
