"""Meta layer: DDL for the Knowledge/Ops/Meta layers, the seeded schema registry, and an in-memory view
of it. The registry is the only source of labels, keys and relationship types the gateway puts into
Cypher text; model text only selects an entry by exact name."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from .db import DB
from .templates import TEMPLATES, check_template
from .text import canonical_json, sha256

SCHEMA_VERSION = 1
ROLES = ("supervisor", "analyst", "recommender", "forecaster", "critic", "curator", "human")
AGENT_ROLES = ROLES[:-1]
LAYERS = ("Domain", "Derived", "Knowledge", "Ops", "Meta")
KINDS = ("Finding", "Insight", "Hypothesis", "Decision", "Procedure")
STATUSES = ("proposed", "active", "disputed", "superseded", "retracted", "expired", "quarantined")
ABOUT_TYPES = ("Article", "ProductType", "Department", "IndexGroup", "Segment")
EVIDENCE_TYPES = ("AnalyticsRun", "Forecast", "EvalRun", "ToolCall", "AnalysisResult")
COMPUTING_TOOLS = ("run_template", "run_readonly_cypher")

KIND_WRITERS: dict[str, tuple[str, ...]] = {
    "Finding": ("analyst", "forecaster"),
    "Insight": ("critic", "curator"),
    "Hypothesis": ("analyst", "recommender"),
    "Decision": ("supervisor", "recommender"),
    "Procedure": ("supervisor", "critic", "curator"),
}
KIND_TTL_DAYS: dict[str, int | None] = {
    "Finding": 30, "Insight": 90, "Hypothesis": 14, "Decision": None, "Procedure": 180,
}
KIND_EXTRA: dict[str, list[str]] = {
    "Finding": ["verify_template", "verify_params_json", "verify_select_json", "observed_value", "tolerance"],
    "Insight": ["scope"],
    "Hypothesis": ["test_plan", "outcome"],
    "Decision": ["alternatives_json"],
    "Procedure": ["trigger_condition", "steps_json"],
}
KNOWLEDGE_COMMON = [
    "kind", "title", "statement", "content_hash", "scope_keys", "confidence", "confidence_basis",
    "support_count", "contradict_count", "status", "needs_review", "review_reason", "valid_from", "valid_to",
    "created_at", "expired_at", "last_confirmed_at", "expires_at", "created_by", "run_id", "data_version",
    "source_trust", "embedding", "embedding_model", "access_count", "last_accessed_at", "status_before_quarantine",
]
POLICY_DEFAULTS: dict[str, Any] = {
    "writes_enabled": True,
    "max_knowledge_writes_per_run": 20,
    "max_tasks_per_run": 5,
    "task_max_attempts": 3,
    "task_lease_minutes": 10,
}

_DOMAIN = ("etl",)
_DERIVED = ("ml",)
_GATEWAY = ("gateway",)
_EMB = ["fastrp", "fastrp_model", "fastrp_run_id"]

# name, layer, key, required, optional, writable_by, ttl_days
NODE_TYPES: list[tuple[str, str, str, list[str], list[str], tuple[str, ...], int | None]] = [
    ("Customer", "Domain", "customer_id", [],
     ["age", "club_member_status", "fashion_news_frequency", "active", *_EMB], _DOMAIN, None),
    ("Article", "Domain", "article_id", ["prod_name"], [
        "detail_desc", "text", "product_type_name", "product_group_name", "colour_group_name",
        "graphical_appearance_name", "department_name", "section_name", "index_name", "garment_group_name",
        "text_embedding", "text_embedding_model", "text_embedding_run_id", *_EMB], _DOMAIN, None),
    ("Product", "Domain", "product_code", [], [], _DOMAIN, None),
    ("ProductType", "Domain", "product_type_no", ["name"], [], _DOMAIN, None),
    ("ProductGroup", "Domain", "name", [], [], _DOMAIN, None),
    ("Department", "Domain", "department_no", ["name"], [], _DOMAIN, None),
    ("Section", "Domain", "section_no", ["name"], [], _DOMAIN, None),
    ("Index", "Domain", "index_code", ["name"], [], _DOMAIN, None),
    ("IndexGroup", "Domain", "index_group_no", ["name"], [], _DOMAIN, None),
    ("GarmentGroup", "Domain", "garment_group_no", ["name"], [], _DOMAIN, None),
    ("Colour", "Domain", "colour_group_code", ["name"], [], _DOMAIN, None),
    ("Total", "Domain", "id", [], [], _DOMAIN, None),
    ("WeeklySales", "Domain", "key", ["level", "target_id", "week_start", "units", "revenue"], [], _DOMAIN, None),
    ("DatasetVersion", "Domain", "id", ["loaded_at", "max_event_date", "is_current"],
     ["sample_hex_max", "row_counts_json"], _DOMAIN, None),
    ("AnalyticsRun", "Derived", "id", ["algo", "status"], [
        "params_json", "data_version", "as_of", "started_at", "finished_at", "is_current", "compute_ms", "summary"],
     _DERIVED, None),
    ("Segment", "Derived", "id", ["method", "run_id"], ["as_of", "size", "name", "summary"], _DERIVED, None),
    ("Forecast", "Derived", "key", ["level", "target_id", "as_of"], [
        "freq", "horizon", "ds", "yhat", "lo80", "hi80", "lo95", "hi95", "model_key", "interval_method",
        "backtest_mase", "backtest_wape", "created_at", "valid_until"], _DERIVED, None),
    ("ModelVersion", "Derived", "key", ["name"], [
        "family", "library", "library_version", "params_json", "train_cutoff", "trained_at"], _DERIVED, None),
    ("RecSet", "Derived", "key", ["customer_id", "strategy"], ["as_of", "k", "created_at"], _DERIVED, None),
    ("EvalRun", "Derived", "key", ["split", "strategy", "k"], [
        "cutoff", "map", "recall", "ndcg", "hit_rate", "coverage", "n_users", "data_version", "created_at"],
     _DERIVED, None),
    *[(kind, "Knowledge", "id", ["kind", "title", "statement", "confidence", "confidence_basis", "status"],
       [p for p in KNOWLEDGE_COMMON if p not in ("kind", "title", "statement", "confidence", "confidence_basis",
                                                 "status")] + KIND_EXTRA[kind],
       KIND_WRITERS[kind], KIND_TTL_DAYS[kind]) for kind in KINDS],
    ("Review", "Knowledge", "id", ["verdict", "reviewer", "at"], ["notes", "run_id"], ("critic", "human"), None),
    ("Agent", "Ops", "id", ["role"], ["model", "active", "created_at"], _GATEWAY, None),
    ("Run", "Ops", "id", ["goal", "role", "status", "started_at"], [
        "thread_id", "arm", "experiment", "model", "ended_at", "tokens_in", "tokens_out", "cache_read_tokens",
        "tool_calls", "summary", "knowledge_writes", "tasks_created", "quarantined", "gc_tool_calls"], _GATEWAY, None),
    ("ToolCall", "Ops", "id", ["tool", "started_at", "status"], [
        "args_json", "duration_ms", "rows", "cache_hit", "error", "outcome", "target_id"], _GATEWAY, None),
    ("Task", "Ops", "id", ["dedup_key", "kind", "status", "priority", "attempts"], [
        "params_json", "created_by", "run_id", "created_at", "updated_at", "result_ref", "summary", "error",
        "data_version"], _GATEWAY, None),
    ("Claim", "Ops", "key", ["agent_id", "run_id", "claimed_at", "lease_until"], ["released_at"], _GATEWAY, None),
    ("AnalysisResult", "Ops", "cache_key", ["tool", "data_version", "created_at"], [
        "params_json", "payload_json", "summary", "rows", "compute_ms", "expires_at", "hits", "last_hit_at",
        "template", "template_version"], _GATEWAY, None),
    ("SchemaVersion", "Meta", "version", ["applied_at"], [], _GATEWAY, None),
    ("NodeType", "Meta", "name", ["layer", "key"], ["required", "optional", "writable_by", "ttl_days"], _GATEWAY, None),
    ("RelType", "Meta", "name", ["from_labels", "to_labels"], ["writable_by", "properties"], _GATEWAY, None),
    ("QueryTemplate", "Meta", "name", ["version", "cypher", "params_schema_json", "read_only"], [
        "description", "layers", "cache_ttl_s", "example_params_json"], _GATEWAY, None),
    ("Policy", "Meta", "key", ["value"], [], _GATEWAY, None),
    ("SchemaProposal", "Meta", "id", ["kind", "spec_json", "rationale", "status", "proposed_by"], [
        "run_id", "created_at"], _GATEWAY, None),
]

_K = list(KINDS)
_SCOPE = ["ProductType", "Department", "IndexGroup", "Total"]
# name, from_labels, to_labels, writable_by, properties
REL_TYPES: list[tuple[str, list[str], list[str], tuple[str, ...], list[str]]] = [
    ("PURCHASED", ["Customer"], ["Article"], _DOMAIN, ["date", "price", "channel"]),
    ("VARIANT_OF", ["Article"], ["Product"], _DOMAIN, []),
    ("OF_TYPE", ["Article"], ["ProductType"], _DOMAIN, []),
    ("IN_GROUP", ["ProductType"], ["ProductGroup"], _DOMAIN, []),
    ("IN_DEPARTMENT", ["Article"], ["Department"], _DOMAIN, []),
    ("IN_SECTION", ["Department"], ["Section"], _DOMAIN, []),
    ("IN_INDEX", ["Department"], ["Index"], _DOMAIN, []),
    ("IN_INDEX_GROUP", ["Index"], ["IndexGroup"], _DOMAIN, []),
    ("IN_GARMENT_GROUP", ["Department"], ["GarmentGroup"], _DOMAIN, []),
    ("HAS_COLOUR", ["Article"], ["Colour"], _DOMAIN, []),
    ("HAS_SALES", _SCOPE, ["WeeklySales"], _DOMAIN, []),
    ("SIMILAR_CF", ["Article"], ["Article"], _DERIVED, ["score", "run_id", "as_of"]),
    ("SIMILAR_EMB", ["Article"], ["Article"], _DERIVED, ["score", "run_id", "as_of"]),
    ("IN_SEGMENT", ["Customer"], ["Segment"], _DERIVED, ["run_id"]),
    ("FORECASTS", ["Forecast"], _SCOPE, _DERIVED, []),
    ("GENERATED_BY", ["Forecast"], ["ModelVersion"], _DERIVED, []),
    ("FOR", ["RecSet"], ["Customer"], _DERIVED, []),
    ("ITEM", ["RecSet"], ["Article"], _DERIVED, ["rank", "score", "sources"]),
    ("SUPPORTED_BY", _K, [*EVIDENCE_TYPES, *_K], ROLES, []),
    ("ABOUT", _K, list(ABOUT_TYPES), ROLES, []),
    ("DERIVED_FROM", _K, _K, ROLES, []),
    ("SUPERSEDES", _K, _K, ("curator",), ["reason", "at"]),
    ("CONTRADICTS", _K, _K, ("critic",), ["detected_by", "at", "notes"]),
    ("AUTHORED", ["Agent"], [*_K, "Review"], _GATEWAY, []),
    ("PRODUCED", ["Run"], [*_K, "Review"], _GATEWAY, []),
    ("USED", ["Run"], _K, ROLES, ["at", "helpful"]),
    ("REVIEWS", ["Review"], _K, ("critic", "human"), []),
    ("BASED_ON", ["Decision"], _K, ("supervisor", "recommender"), []),
    ("BY", ["Run"], ["Agent"], _GATEWAY, []),
    ("SPAWNED", ["Run"], ["Run"], _GATEWAY, []),
    ("HAS_CALL", ["Run"], ["ToolCall"], _GATEWAY, []),
    ("OF_TASK", ["Claim"], ["Task"], _GATEWAY, []),
]

DDL = [
    "CREATE CONSTRAINT knowledge_id_unique IF NOT EXISTS FOR (n:Knowledge) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT knowledge_content_hash_unique IF NOT EXISTS FOR (n:Knowledge) REQUIRE n.content_hash IS UNIQUE",
    "CREATE CONSTRAINT agent_id_unique IF NOT EXISTS FOR (n:Agent) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT run_id_unique IF NOT EXISTS FOR (n:Run) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT tool_call_id_unique IF NOT EXISTS FOR (n:ToolCall) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT task_id_unique IF NOT EXISTS FOR (n:Task) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT task_dedup_key_unique IF NOT EXISTS FOR (n:Task) REQUIRE n.dedup_key IS UNIQUE",
    "CREATE CONSTRAINT claim_key_unique IF NOT EXISTS FOR (n:Claim) REQUIRE n.key IS UNIQUE",
    "CREATE CONSTRAINT analysis_result_cache_key_unique IF NOT EXISTS "
    "FOR (n:AnalysisResult) REQUIRE n.cache_key IS UNIQUE",
    "CREATE CONSTRAINT node_type_name_unique IF NOT EXISTS FOR (n:NodeType) REQUIRE n.name IS UNIQUE",
    "CREATE CONSTRAINT rel_type_name_unique IF NOT EXISTS FOR (n:RelType) REQUIRE n.name IS UNIQUE",
    "CREATE CONSTRAINT query_template_name_unique IF NOT EXISTS FOR (n:QueryTemplate) REQUIRE n.name IS UNIQUE",
    "CREATE CONSTRAINT policy_key_unique IF NOT EXISTS FOR (n:Policy) REQUIRE n.key IS UNIQUE",
    "CREATE CONSTRAINT schema_version_unique IF NOT EXISTS FOR (n:SchemaVersion) REQUIRE n.version IS UNIQUE",
    "CREATE CONSTRAINT schema_proposal_id_unique IF NOT EXISTS FOR (n:SchemaProposal) REQUIRE n.id IS UNIQUE",
    "CREATE INDEX task_status_priority IF NOT EXISTS FOR (n:Task) ON (n.status, n.priority)",
    "CREATE INDEX knowledge_status_expires IF NOT EXISTS FOR (n:Knowledge) ON (n.status, n.expires_at)",
    "CREATE INDEX tool_call_started_at IF NOT EXISTS FOR (n:ToolCall) ON (n.started_at)",
    """CREATE VECTOR INDEX knowledge_vec IF NOT EXISTS
FOR (n:Knowledge) ON n.embedding
WITH [n.status, n.kind]
OPTIONS { indexConfig: {
  `vector.dimensions`: 384, `vector.similarity_function`: 'cosine', `vector.quantization.type`: 'none' } }""",
    """CREATE FULLTEXT INDEX knowledge_ft IF NOT EXISTS
FOR (n:Knowledge) ON EACH [n.title, n.statement]
OPTIONS { indexConfig: { `fulltext.analyzer`: 'english' } }""",
]

_SEED = """
UNWIND $node_types AS t
MERGE (n:NodeType:Meta {name: t.name})
SET n.layer = t.layer, n.key = t.key, n.required = t.required, n.optional = t.optional,
    n.writable_by = t.writable_by, n.ttl_days = t.ttl_days
WITH count(*) AS _
UNWIND $rel_types AS r
MERGE (n:RelType:Meta {name: r.name})
SET n.from_labels = r.from_labels, n.to_labels = r.to_labels, n.writable_by = r.writable_by,
    n.properties = r.properties
WITH count(*) AS _
UNWIND $templates AS q
MERGE (n:QueryTemplate:Meta {name: q.name})
SET n.version = q.version, n.description = q.description, n.cypher = q.cypher,
    n.params_schema_json = q.params_schema_json, n.example_params_json = q.example_params_json,
    n.read_only = true, n.layers = q.layers, n.cache_ttl_s = q.cache_ttl_s
WITH count(*) AS _
UNWIND $policies AS p
MERGE (n:Policy:Meta {key: p.key}) ON CREATE SET n.value = p.value
WITH count(*) AS _
MERGE (v:SchemaVersion:Meta {version: $version}) ON CREATE SET v.applied_at = datetime()
RETURN v.version AS version
"""


@dataclass(frozen=True)
class NodeTypeSpec:
    name: str
    layer: str
    key: str
    required: tuple[str, ...]
    optional: tuple[str, ...]
    writable_by: tuple[str, ...]
    ttl_days: int | None


@dataclass(frozen=True)
class RelTypeSpec:
    name: str
    from_labels: tuple[str, ...]
    to_labels: tuple[str, ...]
    writable_by: tuple[str, ...]
    properties: tuple[str, ...]


@dataclass(frozen=True)
class TemplateSpec:
    name: str
    version: int
    description: str
    cypher: str
    params_schema: dict[str, Any]
    example_params: dict[str, Any]
    layers: tuple[str, ...]
    cache_ttl_s: int


@dataclass
class Registry:
    version: int
    node_types: dict[str, NodeTypeSpec]
    rel_types: dict[str, RelTypeSpec]
    templates: dict[str, TemplateSpec]
    fingerprint: str = ""
    loaded_at: float = field(default_factory=time.monotonic)

    @property
    def labels(self) -> frozenset[str]:
        return frozenset(self.node_types) | frozenset(LAYERS) | {"Evidence"}

    @property
    def properties(self) -> frozenset[str]:
        props: set[str] = set()
        for t in self.node_types.values():
            props.update((t.key, *t.required, *t.optional))
        for r in self.rel_types.values():
            props.update(r.properties)
        return frozenset(props) | {"id"}

    def key_of(self, label: str) -> str:
        return self.node_types[label].key


def seed(db: DB) -> int:
    """Apply the DDL and seed the registry. Idempotent: code-owned entries are overwritten, policies are
    only created (a human may have changed them), and nothing is removed."""
    for statement in DDL:
        db.write(statement, metadata={"tool": "startup"})
    for template in TEMPLATES:
        check_template(db, template)
    params = {
        "version": SCHEMA_VERSION,
        "node_types": [
            {"name": n, "layer": layer, "key": key, "required": req, "optional": opt, "writable_by": list(w),
             "ttl_days": ttl}
            for n, layer, key, req, opt, w, ttl in NODE_TYPES
        ],
        "rel_types": [
            {"name": n, "from_labels": f, "to_labels": t, "writable_by": list(w), "properties": p}
            for n, f, t, w, p in REL_TYPES
        ],
        "templates": [
            {"name": t["name"], "version": t["version"], "description": t["description"], "cypher": t["cypher"],
             "params_schema_json": canonical_json(t["params_schema"]),
             "example_params_json": canonical_json(t["example"]), "layers": t["layers"],
             "cache_ttl_s": t["cache_ttl_s"]}
            for t in TEMPLATES
        ],
        "policies": [{"key": k, "value": v} for k, v in POLICY_DEFAULTS.items()],
    }
    return db.write(_SEED, params, metadata={"tool": "startup"})[0]["version"]


def load(db: DB) -> Registry:
    rows = db.read(
        """
        CALL () { MATCH (t:NodeType:Meta) RETURN collect(t{.*}) AS node_types }
        CALL () { MATCH (r:RelType:Meta) RETURN collect(r{.*}) AS rel_types }
        CALL () { MATCH (q:QueryTemplate:Meta) RETURN collect(q{.*}) AS templates }
        CALL () { MATCH (v:SchemaVersion:Meta) RETURN max(v.version) AS version }
        RETURN node_types, rel_types, templates, version
        """
    )[0]
    node_types = {
        t["name"]: NodeTypeSpec(t["name"], t["layer"], t["key"], tuple(t.get("required") or ()),
                                tuple(t.get("optional") or ()), tuple(t.get("writable_by") or ()), t.get("ttl_days"))
        for t in rows["node_types"]
    }
    rel_types = {
        r["name"]: RelTypeSpec(r["name"], tuple(r.get("from_labels") or ()), tuple(r.get("to_labels") or ()),
                               tuple(r.get("writable_by") or ()), tuple(r.get("properties") or ()))
        for r in rows["rel_types"]
    }
    templates = {
        q["name"]: TemplateSpec(q["name"], int(q["version"]), q.get("description") or "", q["cypher"],
                                json.loads(q["params_schema_json"]), json.loads(q.get("example_params_json") or "{}"),
                                tuple(q.get("layers") or ()), int(q.get("cache_ttl_s") or 600))
        for q in rows["templates"] if q.get("read_only") is True
    }
    # collect() order follows the store scan; sort so the fingerprint (and the digest) depend on content only.
    fingerprint = sha256(canonical_json([sorted(rows["node_types"], key=lambda t: t["name"]),
                                         sorted(rows["rel_types"], key=lambda r: r["name"]),
                                         sorted((q["name"], q["version"]) for q in rows["templates"])]))
    return Registry(int(rows["version"] or 0), node_types, rel_types, templates, fingerprint)


class RegistryCache:
    """Reloads the registry from the graph at most once per `ttl_s`, so schema changes applied by a
    human become visible without a restart."""

    def __init__(self, db: DB, ttl_s: float = 60.0) -> None:
        self._db = db
        self._ttl_s = ttl_s
        self._lock = threading.Lock()
        self._registry: Registry | None = None

    def get(self) -> Registry:
        with self._lock:
            if self._registry is None or time.monotonic() - self._registry.loaded_at > self._ttl_s:
                self._registry = load(self._db)
            return self._registry
