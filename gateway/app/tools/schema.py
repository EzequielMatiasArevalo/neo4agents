"""Schema proposals: agents propose, a human applies. Nothing here changes the registry."""

from __future__ import annotations

from typing import Any, Literal

from neo4j import ManagedTransaction
from pydantic import Field, field_validator

from ..catalog import Args, Out, tool
from ..registry import ROLES
from ..runtime import Ctx
from ..text import canonical_json, clean, sha256


class ProposeSchemaChange(Args):
    kind: Literal["add_node_type", "add_property", "add_rel_type", "add_index", "add_query_template"]
    spec: dict[str, Any] = Field(description="The change, e.g. {name, layer, key, required, optional} or a template "
                                             "{name, description, cypher, params_schema}")
    rationale: str = Field(min_length=10, max_length=1000, description="Why it is needed; what failed without it")

    @field_validator("spec")
    @classmethod
    def _size(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not value or len(canonical_json(value)) > 4000:
            raise ValueError("spec must be a non-empty object of at most 4000 characters of JSON")
        return value


@tool("schema", ROLES, writes=True)
def propose_schema_change(ctx: Ctx, args: ProposeSchemaChange) -> Out:
    """Propose a new node type, property, relationship type, index or query template. It is stored as a
    SchemaProposal for a human to approve; identical proposals are merged."""
    spec_json = canonical_json(args.spec)
    proposal_id = "sp-" + sha256(args.kind, spec_json)[:20]

    def work(tx: ManagedTransaction) -> dict[str, Any]:
        row = tx.run(
            """
            MERGE (p:SchemaProposal:Meta {id: $id})
            ON CREATE SET p.kind = $kind, p.spec_json = $spec_json, p.rationale = $rationale, p.status = 'proposed',
                          p.proposed_by = $agent_id, p.run_id = $run_id, p.created_at = datetime()
            RETURN p.status AS status, p.created_at = datetime() AS created
            """, id=proposal_id, kind=args.kind, spec_json=spec_json, rationale=clean(args.rationale),
            agent_id=ctx.agent_id, run_id=ctx.run_id).single().data()
        ctx.record(tx, rows=1, outcome="created" if row["created"] else "existing", target_id=proposal_id)
        return row

    row = ctx.db.write_tx(work, metadata=ctx.md())
    return Out({"proposal_id": proposal_id, "status": row["status"], "created": row["created"],
                "next": "a human reviews and applies approved proposals"},
               rows=1, outcome="created" if row["created"] else "existing", target_id=proposal_id, recorded=True)
