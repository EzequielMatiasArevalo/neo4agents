"""Result record shared by `verify` and `smoke`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Check:
    name: str
    status: str  # PASS | FAIL | INFO (an observation with no expectation attached)
    detail: str


def expect(name: str, ok: bool, detail: Any) -> Check:
    return Check(name, "PASS" if ok else "FAIL", str(detail))


def info(name: str, detail: Any) -> Check:
    return Check(name, "INFO", str(detail))
