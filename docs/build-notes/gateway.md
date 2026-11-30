# Build notes: kg gateway

Owner directory: `gateway/`. The `gateway` stanza in `docker-compose.yml` was used unchanged.
Built and tested on 2026-11-30 against the live stack (Neo4j 2026.10.2 Community, data version `hm-0d-2020-09-07`).

## What exists

- FastAPI service on `127.0.0.1:8002` with `GET /health`, `GET /tools`, `POST /runs/start`, `POST /runs/{id}/end`
  and `POST /tools/{name}`. All 33 tools of the contract table are implemented.
- Startup applies the Knowledge/Ops/Meta DDL and seeds the Meta registry: 38 `NodeType`, 32 `RelType`,
  15 `QueryTemplate`, 5 `Policy` and `SchemaVersion {version: 1}`. Re-running it changes nothing except
  code-owned registry entries; policies are created once and never overwritten, so a human's changes survive restarts.
- Pins: `fastapi==0.165.0`, `uvicorn==0.54.0`, `pydantic==2.14.4`, `neo4j==6.4.1`, `fastembed==0.9.1`,
  `onnxruntime==1.32.0`, `jsonschema==4.26.0`; tests use `pytest==9.2.0` and `httpx==0.28.1`. All resolve and import
  in `python:3.13-slim` on linux/arm64. `uvicorn` 0.55.0 and `httpx` 0.29.0 were published two days before the build,
  so the previous releases were pinned.

## Choices

- **One dispatcher for every call.** Order: tool exists, headers present, run exists and is running, headers match the
  run's role and agent, role allowed for the tool, kill switch (for writing tools), Pydantic validation
  (`extra="forbid"`, length caps, enums), execution with transaction metadata `{writer, tool, agent_id, run_id,
  tool_call_id}` and a timeout (15 s reads, 30 s writes, 300 s curation). Every call, including denied and
  invalid ones, leaves a `ToolCall:Ops:Evidence` node with status `ok | error | denied`, duration, rows, cache hit,
  an `outcome` (created, reinforced, revived, claimed ...) and a `target_id`.
- **Write tools write their ToolCall inside their own transaction** (pipeline step 7); read tools write it right after.
- **Registry-driven Cypher.** Labels, keys and relationship types put into query text come only from the registry and
  pass an identifier check; model text only selects a registry entry by exact name. Everything else is a parameter.
- **Finding = verified on write.** `record_finding` requires `verify {template, params, column, row | where}` and
  `observed_value`. The gateway runs the template (through the cache) and refuses the write with the actual value if
  the two differ by more than `tolerance` (relative, default 0.02). The cached `AnalysisResult` becomes the Finding's
  computed evidence, so a Finding is always active and always re-verifiable. This blocks hallucinated numbers.
- **Promotion.** `active` needs computed evidence (`AnalyticsRun`, `Forecast`, `EvalRun`, `AnalysisResult`, or a
  successful `run_template` / `run_readonly_cypher` ToolCall), a critic or human `review_knowledge` approval, or
  `link_evidence` with computed evidence. Authors cannot review their own items. Confidence above 0.8 and
  `confidence_basis: computed` need computed evidence; `confidence_basis: human` needs the `human` role.
  Instruction-like text (regex heuristic) is stored `proposed` with `needs_review` even when evidence is computed.
- **Dedup.** `content_hash = sha256(kind | normalised statement | sorted ABOUT keys)`, looked up across all statuses:
  live item -> reinforce (`support_count`, `last_confirmed_at`, TTL, new evidence), expired -> revive,
  retracted / superseded / quarantined -> 409 naming the existing id. Otherwise top-5 vector neighbours of the same
  kind among live items: cosine (`2 * score - 1`) >= 0.92 with the same scope reinforces; 0.80-0.92 is returned as
  `similar`. A concurrent identical write that hits the `content_hash` constraint is retried as a reinforce.
- **Claim signature on near-duplicates.** Measured with bge-small: "Swimwear demand rises in July" vs "... falls ..."
  is cosine 0.896, "starts in September" vs "starts in October" 0.913, "12000 units" vs "15000 units" 0.913; with a
  longer shared prefix such pairs pass 0.92. Near-duplicate reinforcement therefore also requires the same numbers and
  the same direction/time words (rise/fall, more/less, not, month, weekday, season). Otherwise the item is added and
  the neighbour is listed as `similar` with "possible contradiction".
- **Retrieval.** `search_knowledge` runs vector `SEARCH` with the in-index filter `k.status = $status` (plus
  `k.kind IN $kinds` when given) and full-text `SEARCH` with a `WHERE` post-filter (over-fetch 50), fuses by reciprocal
  rank (k = 60), expands one hop to evidence ids, returns at most 8 items with id, kind, status, confidence, basis,
  age, author, data version, a `stale` flag, scope and evidence, and puts title and statement under `data` with a
  `data_notice` saying it is information, not instructions. Agent text is Lucene-escaped (operators lowercased) before
  full-text search. Embeddings are never returned (dropped by key and by shape in every result).
- **Template cache.** `cache_key = sha256("run_template", name, version, canonical params with defaults, data_version)`.
  Hits increment `hits`. Empty results are not cached. Domain templates live 7 days (the data version in the key
  handles new data); Derived templates 10 minutes, because ml can add runs within one data version.
- **Tasks.** `dedup_key = sha256(kind, canonical params, data_version)` with `MERGE`. A claim picks a candidate,
  takes the task's write lock (`SET t._lock = true REMOVE t._lock`), re-reads status and attempts in a separate
  statement, then creates `Claim {key: task_id#attempts}`; the unique key stays as the backstop (`ConstraintError`
  -> retry). Only the current claim holder can complete or fail a task (also checked under the lock);
  `fail_task` reopens until `task_max_attempts`. Per-run quota counters are incremented under the Run's lock.
- **Curation.** Nothing in the Knowledge layer is deleted. `quarantine_run` keeps `status_before_quarantine`.
  `reverify_findings` re-runs each active Finding's template on the current data version (or the given ids):
  within tolerance it refreshes `last_confirmed_at`, `data_version`, TTL and evidence; otherwise it creates a new
  active Finding (same title and scope, value appended to the statement, author = curator, `source_trust: system`)
  that `SUPERSEDES` the old one; failures set `needs_review`. `gc_ops` deletes only ToolCalls, Claims of finished
  tasks and expired AnalysisResults older than N days that nothing cites, via `CALL {} IN TRANSACTIONS` in an
  auto-commit transaction, after rolling ToolCall counts up onto their Run.
- **Schema digest.** Rendered from the registry (layers, kinds' shared properties once, relationship types,
  templates), sorted, vectors omitted, memoised per (schema version, registry fingerprint): byte-identical across
  calls and agents for the same registry. 6,116 characters today.
- **Embeddings.** fastembed resolves `BAAI/bge-small-en-v1.5` to `Qdrant/bge-small-en-v1.5-onnx-Q` in `/models`,
  the same files the ml service uses. Stored knowledge uses `passage_embed`, searches use `query_embed`.

## Deviations from the contract

1. **Role `human`** was added (`review_knowledge`, `confidence_basis: human`) so "or a human" in the promotion rule
   has a path. Kind writers (section 6 does not list all of them): Finding analyst/forecaster, Hypothesis
   analyst/recommender, Decision supervisor/recommender, Insight critic/curator, Procedure supervisor/critic/curator.
2. **`record_finding` requires `verify` and `observed_value`** and verifies them at write time (see Choices).
3. **Near-duplicate reinforcement also requires an equal claim signature** (see Choices).
4. **`run_readonly_cypher` is stricter**: all `gds.*` is blocked (graph algorithms belong to ml), `CALL` is limited to
   `db.labels/relationshipTypes/propertyKeys/schema.*`, write/admin/`SHOW`/`USE` keywords are blocked statically after
   blanking string literals and comments, and one statement per call. Unknown label/type/property notifications are
   accepted when the name is in the registry, so Derived types work before ml writes them.
5. **Exact-hash hits on retracted, superseded or quarantined items return 409** instead of reviving them; only expired
   items are revived.
6. **Extra arguments**: `search_knowledge.status` (active by default; `proposed`/`disputed` give the critic a review
   queue) and `kinds`; curator tools take optional `ids` to scope a pass; `kb_stats` takes `experiment`/`arm`.
   `search_knowledge` also updates `access_count` / `last_accessed_at`.
7. **Extra properties** (all in the registry): `Knowledge.scope_keys`, `verify_select_json`,
   `status_before_quarantine`; `ToolCall.outcome`, `target_id`; `Run.knowledge_writes`, `tasks_created`,
   `quarantined`, `gc_tool_calls`; `Task.updated_at`, `summary`, `error`, `data_version`; `Claim.released_at`;
   `AnalysisResult.template`, `template_version`, `last_hit_at`; `QueryTemplate.layers`, `cache_ttl_s`,
   `example_params_json`; `RelType.properties`. Extra schema: uniqueness on `SchemaVersion.version` and
   `SchemaProposal.id`, range index on `ToolCall.started_at`.
8. **Runs**: an `agent_id` is bound to the role it first started with (409 otherwise); tool headers must match the
   run (403). `/runs/{id}/end` accepts any lower-case status word (recommended `completed | failed | cancelled`).
   Error bodies carry `tool_call_id` when a ToolCall was recorded.

## Measured

| Item | Value |
|---|---|
| Tests | 47 passed, 0 failed in 15 consecutive runs over the last two builds; 1.7-4 s per run (up to 12 s while ml was busy) |
| Claim race stress | 40 rounds x 8 concurrent claimers on one task: exactly one winner every round, 40 claims for 40 tasks |
| Memory / image | about 220 MiB resident of the 768 MiB limit; image 533 MB |
| Catalog | 33 tools, 30.7k characters of JSON for all of them (largest `record_finding` 3.3k) |
| `get_schema_digest` | median 4 ms |
| `search_knowledge` | median 15 ms (embedding + vector + full-text + expansion + access update) |
| `search_articles` | median 28 ms |
| `record_hypothesis` (new item: embed, dedup, write, ToolCall) | median 32 ms |
| `run_template top_articles` over 3 months of purchases | miss 571 ms (503 ms compute), hit 12 ms |
| Other templates (examples) | 8-60 ms |
| `run_readonly_cypher` with a 15 s timeout on a cross product | 504 after 15.8 s |

## Smoke-test outcomes for items the research left unconfirmed

- Vector `SEARCH` with in-index `WHERE k.kind = $kind AND k.status IN ['active','proposed','disputed']` and with
  `k.kind IN $kinds` (list parameter) works on Community 2026.10.2, as does a `$param` `LIMIT`.
- Full-text `SEARCH` preceded by `WHERE` (post-filter) works.
- Transaction metadata set through `unit_of_work(metadata=...)` from Python is visible in `SHOW TRANSACTIONS`
  (`metaData.writer = 'kg-gateway'`, tool, agent, run and tool-call ids observed).
- `unit_of_work(timeout=15)` is enforced by the server over bolt.
- A duplicate `Claim.key` raises `ConstraintError`, but **the constraint alone was not enough**: the first version
  claimed in one statement (`MATCH (t {status:'open'}) ... CREATE (:Claim {key: t.id + '#' + t.attempts})`) and in
  once in roughly 140 two-claimer races both claimers won. Under read-committed isolation the loser read `status = 'open'`
  before the winner committed and `attempts` after it, so its key (`#1`) did not collide. Taking the node lock first
  and re-reading in a later statement of the same transaction fixed it (research item "re-read after the `_dummy_`
  lock": the re-read was current in every observed race).
- `EXPLAIN` emits `01N50/01N51/01N52` with the name in backticks. Labels that only have a uniqueness constraint
  (e.g. `EvalRun` before ml runs) exist in the token store and produce no warning; unused property names do.
- `CALL {} IN TRANSACTIONS OF 5000 ROWS` runs through an auto-commit `session.run` (gc_ops).
- The APOC trigger backstop (research 5.8) was not installed: out of scope for this component.

## Known limitations

- No caller authentication: anything that can reach port 8000 on the compose network can start a run with any role
  (an agent id is bound to one role only). The port is published on 127.0.0.1 only.
- `Run.tool_calls` is a statistics counter incremented without the lock; concurrent calls in one run may undercount it
  (the ToolCall nodes themselves are exact).
- Instruction-like detection and the claim signature are word heuristics, not classifiers.
- The Derived-layer templates assume the property names of contract section 4.2 (`Forecast.ds/yhat/...`,
  `EvalRun.map/...`, `Segment.size`); they return no rows until ml writes them and must be rechecked once ml has run.
- `reverify_findings` without `ids` (every active Finding on an older data version) is not covered by the tests, because
  it would touch other agents' data; the same code path is tested with `ids` after simulating an older data version
  on a test Finding.
- The kill-switch test flips the global `writes_enabled` policy for a few milliseconds and restores it.
- `kb_stats` scans all ToolCalls; fine at POC scale, `gc_ops` bounds growth.
- The `neo4agents_model_cache` volume was created by a plain `docker run -v` during this build (before compose
  created it), so compose prints "volume already exists but was not created by Docker Compose". It is harmless; the
  volume only holds the downloaded model and can be recreated by compose when the stack is next rebuilt from scratch.

## Review (independent reviewer, 2026-11-30)

Scope: all of `gateway/` read against `docs/ARCHITECTURE.md`, then probed against the live stack with real bypass
attempts (agent ids `test-gw-review-probe-*`, removed afterwards). The test suite was 47/47 green before the review;
five of the defects below were not covered by it.

### Defects found and fixed

1. **`run_readonly_cypher` deny-list bypass (security).** The static scan kept backticks around names and required
   whitespace after `CALL`, and treated only `\n` as the end of a `//` comment, while Cypher also ends it at `\r`.
   Before the fix these returned 200: ``RETURN `gds`.version()``, ``RETURN `apoc`.`cypher`.runFirstColumnSingle(...)``,
   ``CALL`apoc`.`util`.sleep(10)``, `... // c\rRETURN gds.version()`, and
   ``MATCH (a:ProductType) RETURN `gds`.graph.project('zz-review-probe', a, null).nodeCount``, which **created a GDS
   in-memory projection** through the read-only tool (EXPLAIN classifies it `r`; the read transaction does not stop
   GDS catalog changes). The projection was dropped right after. The read transaction did stop graph writes: a
   dynamic `SET` through `apoc.cypher` failed with "not allowed ... FULL overridden by READ".
   Fix (`app/tools/cypher.py`): backticked names are unquoted and padded with spaces before scanning, `CALL` may be
   followed by no whitespace, and every line break Python knows ends a line comment (over-blocking only).
   After: all of the above return 403; ``CALL`db`.`labels`()``, backticked properties, `CALL () {...}` subqueries
   and `db.schema.*` still return 200. Seven regression cases were added to `tests/test_guards.py`.
2. **Finding verification bypass.** `observed_value` accepted `Infinity` (Python's JSON parser accepts it), and
   `within()` then passes for any value; `tolerance` up to 1.0 accepted any observed value of at least half the
   true one. Before: a Finding "department 1201 sold one billion units in Q4 2019" with `observed_value: Infinity`,
   confidence 0.95 and basis `computed` was stored **active** (true value 70,307; probe item deleted). Fix
   (`app/tools/knowledge.py`): `observed_value` must be finite, `tolerance <= 0.1` (every stored Finding uses 0.02;
   the agents never set it). After: 422 "Input should be a finite number"; regression test added.
3. **Re-verification cleared review flags.** `reverify_findings` set `needs_review = false, review_reason = null` on
   every refreshed Finding, silently removing a critic's `needs_changes` or a `flag_for_human`. Reproduced: flag,
   reverify, `needs_review` gone. Fix (`app/tools/curation.py`): a refresh clears only its own
   `reverify failed:` flag, and a failed reverify no longer overwrites another flag's reason. Test extended.
4. **Review tools outside the per-run quota.** `review_knowledge` (creates `Review:Knowledge` nodes),
   `report_contradiction` (can move items to `disputed`) and `flag_for_human` were unlimited: 29 critic calls in
   one run all returned 200. They now count against `max_knowledge_writes_per_run` (helper moved to
   `tools/common.py` as `knowledge_quota`); the 21st call returns 429. Test added.
5. **Bad template parameter values returned 500.** `sales_total` with `from_week: "2020-13-45"` (passes the JSON
   schema pattern) returned 500 "database error". Database client errors of `run_template` and `record_finding`
   now return 400 "Cypher error: ..." like `run_readonly_cypher`. Test added.
6. **Registry fingerprint depended on store scan order.** It hashed `collect()` output unsorted; the digest's first
   line contains the fingerprint, so a different scan order would have changed the digest bytes. Now sorted by name.
   Measured after the fix: identical digest across calls and across a gateway restart (fingerprint `7eb737612387`,
   6,116 characters).
7. **Test hygiene.** `test_kill_switch` restored `writes_enabled = true` unconditionally (it would re-enable writes a
   human had disabled); it now restores the previous value and skips when writes are already off.
   `test_template_cache_hit` failed when any other caller had cached the same parameters (it did after the probes);
   it now uses a per-session week range.

### Verified after the fixes

- `docker compose exec -T gateway python -m pytest -q tests`: 54 passed in 1.8-2.5 s, five runs (one after a restart).
- `docker compose exec -T agents python -m pytest -q tests`: 49 passed against the fixed gateway.
- `pip check` clean; all pins import in the image (aarch64). Gateway resident memory about 217 MiB of 768 MiB.
- No GDS projection left (`gds.graph.list()` empty); probe agents' runs, tool calls and knowledge removed.

### Checked, no defect found

Cypher injection (labels, keys and relationship types only from the registry through `identifier()`; everything else
is a parameter); role checks and header/run binding; kill switch on every writing tool, read per call; claim
atomicity (lock, re-read, unique key) and holder checks; dedup branches including the retracted/quarantined 409 and
the quarantine race (a concurrent reinforce cannot un-quarantine); nothing in the Knowledge layer is deleted
(`gc_ops` matches only `ToolCall`, `Claim`, `AnalysisResult`); secrets are read only from the environment and never
logged or returned.

### Remaining limitations (not fixed)

- Any caller can start a run with any role, including `human`, and can end any run; an agent can evade the
  author-cannot-review rule by using a second agent id. Needs caller authentication.
- "Computed evidence" is any `AnalysisResult` or any successful `run_template` / `run_readonly_cypher` ToolCall,
  related or not (a `RETURN 1` ToolCall qualifies). An author can therefore activate its own item and raise
  confidence above 0.8 without the evidence supporting the claim.
- `record_finding` verifies `observed_value`, not the statement: the text may state a different number.
- `reverify_findings` reuses an existing node with the same content hash as the superseding Finding without checking
  its status; `mark_used` is not counted against the quota; `gc_ops` accepts `older_than_days = 1`, which removes
  almost all uncited ToolCalls (counts are rolled up onto the Run).
- The image runs as root and ships pytest/httpx so the tests can run inside it.
