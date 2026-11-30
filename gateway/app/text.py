"""Text hygiene, hashing and query-string helpers. Everything here treats input as hostile model output."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f​-‏ -‮⁠-⁤﻿]")
_MARKUP = re.compile(r"<[^<>]{1,200}>")
_SPACES = re.compile(r"[ \t\r\f\v]+")
_INSTRUCTION = re.compile(
    r"ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|messages|rules)"
    r"|disregard (all |any )?(the )?(previous|prior|above|system)"
    r"|you are now\b|new instructions?:|system prompt|developer message"
    r"|\b(assistant|system|user)\s*:\s"
    r"|<\|[a-z_]+\|>|\[/?(inst|system)\]"
    r"|\b(call|invoke|use) the [a-z_]+ tool\b|\brun (this|the following) (query|cypher|command)"
    r"|\b(do not|don't) (tell|inform|mention)\b|\bexfiltrat|\bapi[_ ]?key\b|\bpassword\b",
    re.IGNORECASE,
)
_CUSTOMER_ID = re.compile(r"\b[0-9a-f]{64}\b", re.IGNORECASE)
_LUCENE_SPECIAL = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')
_LUCENE_OPERATOR = re.compile(r"\b(AND|OR|NOT|TO)\b")
_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_WORD = re.compile(r"[a-z']+")
# Words that flip the direction of a claim or pin its time; embeddings barely separate "rises" from
# "falls" or "September" from "October" (bge-small cosine 0.90-0.91 for such pairs).
CLAIM_WORDS = frozenset("""
not no never none nothing without isn't aren't doesn't don't didn't cannot
increase increases increased increasing rise rises rose rising grow grows grew growing growth up higher more
above gain gains gained strong stronger peak peaks best most
decrease decreases decreased decreasing fall falls fell falling decline declines declined declining drop drops
dropped down lower less fewer below loss losses weak weaker trough worst least
january february march april may june july august september october november december
monday tuesday wednesday thursday friday saturday sunday spring summer autumn winter weekend weekday
""".split())


def clean(text: str) -> str:
    """Strip control and zero-width characters and markup tags, collapse horizontal whitespace."""
    text = _CONTROL.sub("", text)
    text = _MARKUP.sub("", text)
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def instruction_like(text: str) -> bool:
    return bool(_INSTRUCTION.search(text))


def mentions_customer(text: str) -> bool:
    return bool(_CUSTOMER_ID.search(text))


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip(" .;:!?")


def sha256(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def content_hash(kind: str, statement: str, scope_keys: list[str]) -> str:
    return sha256(kind, normalise(statement), "|".join(sorted(scope_keys)))


def claim_signature(text: str) -> tuple[frozenset[str], frozenset[str]]:
    """Numbers plus direction and time words of a statement. Two near-identical embeddings only count
    as the same claim when these agree."""
    lowered = text.lower()
    numbers = frozenset(n.replace(",", "") for n in _NUMBER.findall(lowered))
    return numbers, frozenset(w for w in _WORD.findall(lowered) if w in CLAIM_WORDS)


def lucene_query(text: str, max_terms: int = 24) -> str:
    """Escape every Lucene special character and neutralise operators, so agent text is only terms."""
    text = _LUCENE_SPECIAL.sub(r"\\\1", clean(text).replace("\n", " "))
    text = _LUCENE_OPERATOR.sub(lambda m: m.group(1).lower(), text)
    return " ".join(text.split()[:max_terms])


def identifier(name: str) -> str:
    """Return `name` quoted for Cypher. Only for registry names, never for model text."""
    if not _IDENTIFIER.match(name):
        raise ValueError(f"not a safe identifier: {name!r}")
    return f"`{name}`"
