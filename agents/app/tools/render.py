"""Tool results are returned to the model as compact JSON with a hard size cap."""

from __future__ import annotations

import json
from typing import Any

RESULT_MAX_CHARS = 12_000


def render(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(text) <= RESULT_MAX_CHARS:
        return text
    return text[:RESULT_MAX_CHARS] + f'... [truncated {len(text) - RESULT_MAX_CHARS} chars; narrow the request]'
