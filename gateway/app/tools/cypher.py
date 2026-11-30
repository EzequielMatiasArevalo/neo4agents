"""run_readonly_cypher: the guarded ad-hoc read path. Layers, in order: size caps, static deny-list and
procedure allow-list (on the query with strings and comments blanked), EXPLAIN must classify it as
read-only ('r') with no unknown label/type/property outside the registry, then execution in a read
transaction with a timeout, a row cap, a character cap and vectors stripped. EXPLAIN alone is not
enough: the infra smoke test showed gds.graph.project, gds.*.mutate, apoc.cypher.run and LOAD CSV
classified as 'r'."""

from __future__ import annotations

import re
from typing import Any

from neo4j import ManagedTransaction
from pydantic import Field, field_validator

from ..catalog import Args, Out, tool
from ..db import jsonable
from ..errors import bad_request, forbidden
from ..runtime import Ctx
from ..text import canonical_json

ROLES = ("analyst", "critic", "curator")
# A line comment ends at \r as well as \n in Cypher; every line break Python knows ends it here, so a comment
# can only be scanned too much, never too little.
_TOKENS = re.compile(r"`([^`]*)`|('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")"
                     r"|(//[^\n\r\x0b\x0c\x1c-\x1e\x85  ]*|/\*[\s\S]*?\*/)")
_PREFIX = re.compile(r"^\s*CYPHER\s+25\s+", re.IGNORECASE)
DENY: list[tuple[re.Pattern[str], str]] = [(re.compile(p, re.IGNORECASE), why) for p, why in [
    (r"\bLOAD\s+CSV\b", "LOAD CSV"),
    (r"\bIN\s+(CONCURRENT\s+)?TRANSACTIONS\b", "CALL { } IN TRANSACTIONS"),
    (r"\bdbms\s*\.", "dbms.* procedures"),
    (r"\bapoc\s*\.\s*(load|export|import|cypher|periodic|trigger|refactor|create|merge|do|lock|atomic|nodes|"
     r"schema|systemdb|log|graph|custom|static|util\s*\.\s*(sleep|validate))\b",
     "apoc procedures that write, load or run dynamic Cypher"),
    (r"\bgds\s*\.", "gds.* (graph algorithms run in the ml service)"),
    (r"\bdb\s*\.\s*(create|index\s*\.\s*\w+\s*\.\s*create|clearQueryCaches|checkpoint)", "db.create* procedures"),
    (r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|ALTER|GRANT|DENY|REVOKE|RENAME|TERMINATE|SHOW|USE|"
     r"LOAD|START|STOP|ENABLE|DEALLOCATE|REALLOCATE)\b", "write, schema or admin clauses"),
    (r"^\s*(EXPLAIN|PROFILE|CYPHER)\b", "EXPLAIN/PROFILE/CYPHER options (only a leading 'CYPHER 25' is accepted)"),
]]
_CALL = re.compile(r"\bCALL\b\s*(?![({])(\w+(?:\s*\.\s*\w+)*)", re.IGNORECASE)
ALLOWED_PROCEDURES = frozenset({
    "db.labels", "db.relationshiptypes", "db.propertykeys", "db.schema.visualization",
    "db.schema.nodetypeproperties", "db.schema.reltypeproperties",
})
_UNKNOWN = {"01N50": "label", "01N51": "relationship type", "01N52": "property"}
_NAME = re.compile(r"`([^`]+)`")
_WARN = {"03N90": "cartesian product", "03N91": "unbounded variable-length pattern",
         "03N92": "exhaustive shortest path"}


class ReadonlyCypher(Args):
    cypher: str = Field(min_length=6, max_length=4000, description="One read-only Cypher 25 statement; "
                                                                    "pass literals as $params")
    params: dict[str, Any] = Field(default_factory=dict, description="Query parameters (scalars or lists)")

    @field_validator("params")
    @classmethod
    def _params(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > 20 or len(canonical_json(value)) > 4000:
            raise ValueError("at most 20 parameters and 4000 characters of JSON")
        for key, item in value.items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,40}", key):
                raise ValueError(f"bad parameter name {key!r}")
            if isinstance(item, dict):
                raise ValueError(f"parameter {key} must be a scalar or a list")
        return value


def static_check(cypher: str) -> str:
    """Return the statement without a leading CYPHER 25 prefix, or raise naming the blocked construct."""
    body = _PREFIX.sub("", cypher, count=1)
    if ";" in _blank(body).rstrip().rstrip(";"):
        raise forbidden("only one statement per call")
    body = body.rstrip().rstrip(";")
    scan = _blank(body)
    for pattern, why in DENY:
        if pattern.search(scan):
            raise forbidden(f"blocked: {why}. This tool is read-only; use templates or record_* tools instead")
    for name in _CALL.findall(scan):
        name = re.sub(r"\s+", "", name)
        if name.lower() not in ALLOWED_PROCEDURES:
            raise forbidden(f"procedure {name} is not allowed; allowed: {', '.join(sorted(ALLOWED_PROCEDURES))}")
    return body


def _blank(cypher: str) -> str:
    """Unquote backticked names and pad them with spaces (so `gds`.graph and CALL`apoc`.x are seen as
    gds.graph and CALL apoc.x), drop string literals and comments."""
    return _TOKENS.sub(lambda m: f" {m.group(1)} " if m.group(1) is not None
                       else ("''" if m.group(2) else " "), cypher)


@tool("guarded_read", ROLES)
def run_readonly_cypher(ctx: Ctx, args: ReadonlyCypher) -> Out:
    """Ad-hoc read-only Cypher 25 when no template fits. Writes, admin clauses, LOAD CSV, dbms/gds/write-capable
    apoc procedures and labels, types or properties outside the registry are rejected (check get_schema_digest).
    15 s timeout, at most 200 rows / 20,000 characters, vectors omitted. The tool_call_id is citable evidence."""
    body = static_check(args.cypher)
    reg = ctx.reg
    known = {"label": reg.labels, "relationship type": frozenset(reg.rel_types), "property": reg.properties}
    limit_rows, limit_chars = ctx.settings.max_rows, ctx.settings.max_chars

    def explain(tx: ManagedTransaction) -> tuple[str | None, list[str], list[str]]:
        summary = tx.run("CYPHER 25 EXPLAIN " + body, args.params).consume()
        unknown, warnings = [], []
        for status in summary.gql_status_objects:
            if status.gql_status in _UNKNOWN:
                what = _UNKNOWN[status.gql_status]
                name = (_NAME.findall(status.status_description) or ["?"])[0]
                if name not in known[what]:
                    unknown.append(f"{what} `{name}`")
            elif status.gql_status in _WARN:
                warnings.append(_WARN[status.gql_status])
        return summary.query_type, unknown, warnings

    query_type, unknown, warnings = ctx.db.read_tx(explain, metadata=ctx.md())
    if query_type != "r":
        raise forbidden(f"EXPLAIN classifies this query as '{query_type}', only read-only ('r') queries run here")
    if unknown:
        raise bad_request(f"unknown {', '.join(unknown)} (not in the schema registry); call get_schema_digest")

    def execute(tx: ManagedTransaction) -> dict[str, Any]:
        result = tx.run("CYPHER 25 " + body, args.params)
        records = result.fetch(limit_rows + 1)
        rows, chars, truncated = [], 0, len(records) > limit_rows
        for record in records[:limit_rows]:
            row = {k: jsonable(v) for k, v in record.items()}
            chars += len(canonical_json(row))
            if chars > limit_chars:
                truncated = True
                break
            rows.append(row)
        return {"columns": list(result.keys()), "rows": rows, "row_count": len(rows), "truncated": truncated}

    out = ctx.db.read_tx(execute, metadata=ctx.md(), timeout=ctx.settings.read_timeout_s)
    if warnings:
        out["warnings"] = sorted(set(warnings))
    if out["truncated"]:
        out["hint"] = "result truncated; aggregate, filter or add LIMIT"
    return Out(out, rows=out["row_count"])
