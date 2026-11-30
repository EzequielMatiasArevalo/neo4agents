## Corrections

1. **Docker image size and tags.** The image is about 380 MB (amd64) / 378 MB (arm64) compressed, not 360 MB. `2026.10.2-community`, `2026.10.2`, `community` and `latest` are one multi-arch index, digest `sha256:eedb3acecd599df040cc3eef195f7b2bc723876b12dbef87de470989a3104bf0` (tag last pushed 2026-11-24). Source: https://hub.docker.com/v2/repositories/library/neo4j/tags/2026.10.2-community
2. **APOC Core version.** Server 2026.10.2 maps to APOC Core 2026.10.2, not 2026.10.0 (2026.10.0 is what the 2026.10.0 release notes bundle). The image carries APOC at `/var/lib/neo4j/labs/apoc-*-core.jar`, so nothing is downloaded. Sources: https://neo4j.github.io/apoc/versions.json, https://raw.githubusercontent.com/neo4j/docker-neo4j/master/docker-image-src/calver/coredb/neo4j-plugins.json
3. **Fulltext `SEARCH` filter placement (was UNCONFIRMED).** Full-text `SEARCH` has no in-index `WHERE`. A `WHERE` on the enclosing `MATCH` post-filters, and the docs state that the order of `WHERE` and `SEARCH` does not matter. I rewrote the query to the documented "WHERE followed by SEARCH" form, with over-fetch. Source: https://neo4j.com/docs/cypher-manual/current/clauses/search/
4. **`SEARCH` restrictions added.** The clause is labelled "Cypher 25 only". `IN` in the vector filter needs 2026.06+. A vector index name cannot be a parameter (a full-text index name can). The `MATCH` pattern allows one bound variable, at most one hop, and no predicates on other elements. Same source.
5. **Design bug: vector score is not raw cosine.** The index score is `(1 + cos) / 2`, bounded 0 to 1. The dedup thresholds "0.92 / 0.80 cosine" correspond to index scores 0.96 / 0.90. Source: https://neo4j.com/docs/cypher-manual/current/indexes/semantic-indexes/vector-indexes/ (similarity-functions section)
6. **Quantization details.** `vector.quantization.type` was introduced in 2026.06; its default was `'scalar'` until 2026.08 and is `'binary'` since. `vector.quantization.enabled` is deprecated since 2026.06. `vector.default_search_expansion_factor` exists since 2026.07. Same source.
7. **Graph types.** Enterprise, introduced 2026.02 as preview, GA 2026.06. Source: https://neo4j.com/docs/cypher-manual/current/schema/graph-types/
8. **`apoc.conf` mount removed (was UNCONFIRMED).** The Docker entrypoint writes any `NEO4J_apoc_*` variable into `conf/apoc.conf`, so `NEO4J_apoc_trigger_enabled=true` is enough. Source: https://raw.githubusercontent.com/neo4j/docker-neo4j/master/docker-image-src/calver/coredb/docker-entrypoint.sh
9. **`procedures.unrestricted` (was UNCONFIRMED).** With `NEO4J_PLUGINS`, the entrypoint appends `dbms.security.procedures.unrestricted=apoc.*` and `gds.*` itself. Do not set the env var, because env settings replace the line. Same source plus `neo4j-plugins.json`.
10. **Default language nuance.** The setting's own default is `CYPHER_5`. It is the shipped `neo4j.conf` that sets `CYPHER_25` (line 14 at tag 2026.10.2). Mounting `/conf` replaces the whole conf directory, so set it explicitly. Sources: https://raw.githubusercontent.com/neo4j/neo4j/2026.10.2/packaging/standalone/standalone-community/src/main/distribution/text/community/conf/neo4j.conf, https://neo4j.com/docs/operations-manual/current/configuration/configuration-settings/
11. **Python driver items (were UNCONFIRMED).**
    - `ResultSummary.query_type` is `'r' | 'rw' | 'w' | 's' | None`.
    - The constraint exception is `neo4j.exceptions.ConstraintError` (a `ClientError`).
    - Transaction metadata and timeouts are ignored over the `http(s)://` scheme added in 6.4, so use `bolt://`.
    - The manual says: "There is no security guarantee that a write query submitted in read mode will be rejected." `execute_read` is therefore demoted to a secondary guard.
    - Sources: https://neo4j.com/docs/api/python-driver/current/api.html, https://neo4j.com/docs/python-manual/current/transactions/
12. **`CALL { } IN TRANSACTIONS`.** It is "only allowed in implicit transactions", so use `session.run`, not `execute_write`. Use the scope form `CALL (n) { ... }`. `apoc.periodic.iterate` is deprecated "as of Neo4j 2026.04 and Cypher 25". Sources: https://neo4j.com/docs/cypher-manual/current/subqueries/subqueries-in-transactions/, https://neo4j.com/docs/apoc/current/overview/apoc.periodic/apoc.periodic.iterate/
13. **Dump/load syntax (was UNCONFIRMED).** `neo4j-admin database dump neo4j --to-path=/backups` and `neo4j-admin database load neo4j --from-path=/backups`, run in a throwaway container against a stopped database. `neo4j/neo4j-admin:2026.10.2-community` exists for arm64. Source: https://neo4j.com/docs/operations-manual/current/docker/dump-load/
14. **Claude model ids and prices (were not URL-sourced).** Confirmed `claude-opus-5-5` ($4/$20 per MTok), `claude-sonnet-5-5` ($2/$10), `claude-haiku-5-5` (from $0.10/$0.50), `claude-fable-5-2` ($8/$40). Opus 5.5 default effort is `medium` and thinking is always on. Source: https://platform.claude.com/docs/en/about-claude/models/overview
15. **Forced `tool_choice` (was UNCONFIRMED).**
    - Opus 5.5 returns 400 for `any`/`tool` and must omit sampling parameters. Source: https://platform.claude.com/docs/en/models/opus-5-5/migration-guide
    - `langchain-anthropic` 1.7.13 handles this: `_supports_forced_tool_choice()` excludes `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-fable-5-1`, `claude-fable-5-2`, `claude-mythos-5-2`. On those models the tool call is not forced, and a missing call raises `OutputParserException`. Use `method="json_schema"`. Source: https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/anthropic/langchain_anthropic/chat_models.py
    - LangChain's docs page lists the sampling 400 for opus-5, fable-5, opus-4-8, opus-4-7 and sonnet-5, not the 5.5 ids.
16. **New caution on `anthropic==2.14.0`.** `langchain-anthropic` 1.7.13 declares `anthropic>=0.120.0` with no upper bound, and its repo lockfile resolves `anthropic` 1.1.0. `anthropic` 2.0.0 (2026-10-21) is a major release. The version number is correct; runtime compatibility is UNCONFIRMED. Sources: https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/anthropic/pyproject.toml, `.../uv.lock`, https://pypi.org/pypi/anthropic/json
17. **Mem0 quote fixed.** The page says "Graph memory is removed from OSS. It's a built-in, always-on Mem0 Platform feature". Source: https://docs.mem0.ai/open-source/graph-memory
18. **neo4j-agent-memory quote fixed.** The page says Bolt user nodes "do not provide universal authorization or add user filters to all searches". The README does list a LangChain integration (`neo4j-agent-memory[langchain]`); there is no LangGraph one. Sources: https://neo4j.com/labs/agent-memory/explanation/backends, https://raw.githubusercontent.com/neo4j-labs/agent-memory/main/README.md
19. **`langgraph-supervisor` status.** Now read directly: the subagents page says the package "is no longer actively maintained". That page's output example uses `InjectedToolCallId` plus `Command`. Source: https://docs.langchain.com/oss/python/langchain/multi-agent/subagents
20. **GDS Python client.** `graphdatascience` 2.4 supports GDS `>= 2.13, < 2.28, < 2026.11`, Python `>= 3.11, < 3.16`, driver `>= 5.26, < 7`. Source: https://neo4j.com/docs/graph-data-science-client/current/installation/
21. **Neo4j MCP.** `NEO4J_READ_ONLY` was removed in v2.0.0; `NEO4J_MCP_READ_ONLY` is right. The implementation prepends `EXPLAIN` and accepts only query type `"r"`, the same guard we use. Sources: https://github.com/neo4j/mcp/releases, https://raw.githubusercontent.com/neo4j/mcp/main/internal/tools/cypher/read_cypher_handler.go
22. **Deleted as unsupported.** "Posts say agents sharing one graph can read each other's decision traces" was not found on the two Neo4j blog pages. They describe three memory layers and decision traces linked to entities.
23. **Docker plugin key list.** The docs list `apoc, apoc-extended, bloom, genai, graph-data-science, n10s`. The current `neo4j-plugins.json` on master has `fleet-management` and no `n10s`. Both contain the two we use.
24. **Added design items.**
    - Dynamic labels `MATCH (n:$($label))` are documented as mitigating Cypher injection, replacing string interpolation. Source: https://neo4j.com/docs/cypher-manual/current/clauses/match/
    - A unique `content_hash` combined with "never delete" means a retracted statement cannot be re-created. The gateway must revive it instead.
    - Voyage API keys are now issued through MongoDB Atlas. Source: https://platform.claude.com/docs/en/build-with-claude/embeddings
25. **Python floor.** `langchain` 1.5.2, `langchain-anthropic` 1.7.13, `graphdatascience` 2.4 and `langsmith` require Python 3.11 or later. Source: PyPI JSON.

Everything else in the report was re-read on a primary source and stands: all 22 PyPI versions and dates, the CE/EE table, isolation, config keys, APOC signatures, trigger parameters, GDS limits, the GenAI providers, the MCP version, Graphiti / Letta / Anthropic / OWASP / arXiv figures, and bge-small (384 dimensions, MIT, 33.36M parameters).

## Still unconfirmed

- **CE behaviour of new vector features.** No page labels `SEARCH`, in-index `WHERE`, filter properties or `vector.quantization.type` as Enterprise (and the docs do label Enterprise-only features), but none states CE explicitly. Smoke-test.
- **`langchain-anthropic` 1.7.13 with `anthropic` 2.x at runtime** (see correction 16).
- **Haiku 5.5 with default `with_structured_output`.** It is not in LangChain's no-forced-tool list while thinking is on by default. Use `method="json_schema"` and test.
- **Server-side refusal `fallbacks` through `ChatAnthropic`.** The parameter is described only in Claude Code's bundled API reference, not on a URL read here, and there is no such field in `chat_models.py`.
- **`EXPLAIN` classification of write-capable procedures** (`apoc.cypher.*`, `gds.*.write/mutate`). Keep the deny-list.
- **`$metaData` in an APOC trigger when set from Python `unit_of_work(metadata=...)`.** The APOC page documents it with the Java driver only.
- **Whether a property re-read after the `_dummy_` lock idiom can be served from a cache.**
- **Whether the GDS jar is pre-bundled in the community image** or downloaded on first start. Both paths resolve to GDS 2026.10.2.
- **Release dates of 2026.10.1 and 2026.10.2.** They are not on the release-notes page.
- **Graphiti 0.32.1 and neo4j-agent-memory 0.8.0 on Neo4j 2026.10.** Their READMEs say "Neo4j 5.26" and "5.26+ (including 2025.x)".
- **`langchain-neo4j` migration off deprecated procedures.** `neo4j-graphrag` still contains `db.index.*.queryNodes` calls alongside a `SEARCH` builder.
- **Not checked.** Self-hosted Langfuse footprint, torch/sentence-transformers image size on arm64, OWASP mitigation text, KG quality-dimension surveys.
- **Proposed values, not sourced figures.** Dedup thresholds, TTLs and policy quotas.
- **Dataset access conditions and sizes.** This report makes no dataset claims, so none were checked.

# Agent-maintained shared knowledge graph on Neo4j Community: design research (as of 2026-11-27)

Source keys in brackets, e.g. [S1], map to URLs in the Sources section at the end. Anything marked UNCONFIRMED was not verified on a primary source.

## 0. What constrains the design

- **Community Edition (CE) enforces almost nothing at the database level.**
  - CE has uniqueness constraints only; property existence, property type and key constraints are Enterprise [S1][S4].
  - Graph types (`GRAPH TYPE` schema enforcement; preview 2026.02, GA 2026.06) are Enterprise [S5].
  - CE has no roles: "all users have implied administrator privileges" [S9].
  - CE has one user database, no online backup, no CDC, and the query log is Enterprise [S1][S11].
- **Governance must therefore live in one application-level write path** (a gateway service that holds the only credentials). Uniqueness constraints and an optional APOC trigger are the only in-database backstops.
- **Uniqueness constraints are the one hard guarantee, so use them for coordination**: idempotency keys, task dedup keys, claim keys, cache keys, content hashes.
- **Build a thin custom knowledge layer and borrow patterns; do not adopt a memory framework as the core.**
  - Mem0 OSS removed graph memory ("Graph memory is removed from OSS"), including the external Neo4j graph store [S30].
  - Graphiti is pre-1.0, pays an LLM extraction cost on every write, and states "Neo4j 5.26" [S25].
  - neo4j-agent-memory is a Labs project with no compatibility guarantees and is conversation/entity-centric [S28].
  - LangMem's last release is 0.0.30 (2025-10-27) [S24].
  - Our knowledge is mostly structured, computed and re-verifiable (analytics results), which none of these target.
- **Agents never write free Cypher.** Writes go through whitelisted parametrised tools. Ad-hoc Cypher is read-only and limited to one role.

## 1. Verified platform facts

| Fact | Value | Source |
|---|---|---|
| Current Neo4j | 2026.10 (2026.10.0 released 2026-10-20); patches 2026.10.1 and 2026.10.2 listed, dates not on the page | [S3] |
| Docker tag | `neo4j:2026.10.2-community` (same digest as `2026.10.2`, `community`, `latest`: `sha256:eedb3ace…3104bf0`), amd64 and arm64/v8, about 380 MB compressed | [S2] |
| CE has | Fulltext indexes, vector indexes, uniqueness constraints, APOC Core, GDS Community, GenAI plugin, offline dump, showing/terminating running queries, slotted runtime only | [S1] |
| CE lacks | Existence/type/key constraints, RBAC and sub-graph access control, multiple databases, online backup, CDC, block format, pipelined/parallel runtime, Prometheus metrics | [S1] |
| CE users | `CREATE USER ... SET AUTH 'native'` works; no roles; all users are admins | [S9] |
| Query log | `db.logs.query.enabled`: "This feature is available in the Neo4j Enterprise Edition", so audit must be in-graph or in the app | [S11] |
| Default language | Setting default is `CYPHER_5`; the distributed `neo4j.conf` sets `db.query.default_language=CYPHER_25` from 2026.02 (present at tag 2026.10.2). Mounting `/conf` replaces the conf directory, so set it explicitly | [S1][S11][S63][S54] |
| Vector storage on CE | Store embeddings as `LIST<FLOAT>`; the native `VECTOR` property type needs block format (Enterprise/Aura) | [S6] |
| Vector index | Max 4096 dimensions; `cosine` or `euclidean`; multi-label indexes with filter properties (`WITH [n.prop]`) since 2026.01; `vector.quantization.type` (`none`/`scalar`/`binary`) since 2026.06, default `'binary'` since 2026.08; `vector.default_search_expansion_factor` since 2026.07 (3.0 for binary, which rescores with unquantized vectors); `vector.hnsw.m` 16, `ef_construction` 100 | [S6] |
| Vector score | Bounded 0 to 1. Cosine score is `(1 + cos) / 2`, not raw cosine | [S6] |
| Vector query | `SEARCH` clause (Cypher 25 only) preferred since 2026.01. In-index `WHERE` on filter properties supports comparisons, `AND`, `IN` (2026.06+); no `OR`, `<>`, `NOT` (except boolean properties), string operators. Index name cannot be a parameter. `db.index.vector.queryNodes` deprecated 2026.04 | [S6][S7] |
| Fulltext query | `SEARCH ... FULLTEXT INDEX` (Cypher 25 only) since 2026.09, with optional `WITH ANALYZER` and `SKIP`/`OFFSET`; no in-index `WHERE`; index name may be a parameter. `db.index.fulltext.queryNodes` deprecated in Cypher 25 as of 2026.10 | [S3][S7][S8] |
| Isolation | Read-committed; lost updates are possible. Docs' explicit-lock idiom is `SET n._dummy_ = true REMOVE n._dummy_`. `MERGE` takes locks out of order. Deadlocks raise `Neo.TransientError.Transaction.DeadlockDetected`; retry | [S10] |
| Limits | `db.transaction.timeout` (default 0s), `db.lock.acquisition.timeout` (0s), `db.memory.transaction.max` (0), `db.transaction.concurrent.maximum` (1000); none tagged Enterprise | [S11] |
| APOC Core | 2026.10.2 for server 2026.10.2, bundled in the image. Core has `apoc.trigger.install(databaseName, name, statement, selector, config)`, `apoc.util.validate(predicate, message, params)`, `apoc.lock.nodes(nodes)`, `apoc.refactor.mergeNodes(nodes [, config])`, `apoc.periodic.repeat`. No `apoc.ttl.*` page in Core (404) | [S55][S54][S14][S15][S16] |
| APOC in Cypher 25 | `apoc.periodic.iterate` deprecated (2026.04 + Cypher 25); `apoc.do.when` deprecated; `apoc.create.uuid` removed. Use `CALL (..) { } IN [CONCURRENT] TRANSACTIONS`, `WHEN ... THEN` conditional queries (Cypher 25, 2025.06+), `randomUUID()` | [S16][S20][S60] |
| APOC Extended | Latest 2026.x tag is 2026.04.0 (05 May 2026); `versions.json` maps every server up to 2026.10.2 to it. Do not depend on it | [S17][S55] |
| APOC triggers | Off by default; `apoc.trigger.enabled=true` in `apoc.conf`; installed from the `system` database; phases `before`, `after`, `afterAsync`, `rollback`; statement parameters include `$createdNodes`, `$deletedNodes`, `$assignedLabels` and `$metaData` (client transaction metadata); install is eventually consistent (`apoc.trigger.refresh`, default 60000 ms) | [S14] |
| GDS | 2026.10.2 (06 Nov 2026), mapped to Neo4j 2026.10.2. Community licence: max 4 CPU cores, model catalog of 3 models, all algorithms | [S18][S55] |
| GenAI plugin | Providers are OpenAI, Azure OpenAI, Vertex AI, Bedrock; no Anthropic. Anthropic has no embedding model and points to Voyage AI | [S19][S52] |
| Docker plugin keys | Docs list `apoc`, `apoc-extended`, `bloom`, `genai`, `graph-data-science`, `n10s`. `NEO4J_PLUGINS` is described as a development method. The entrypoint auto-appends `dbms.security.procedures.unrestricted` for `apoc.*` and `gds.*` | [S12][S54] |
| Docker env naming | Prefix `NEO4J_`, `.` becomes `_`, `_` becomes `__` (e.g. `NEO4J_server_memory_heap_max__size`). `NEO4J_apoc_*` goes to `apoc.conf`. Variables ending `_FILE` are skipped as Docker secrets | [S13][S54] |
| Python driver | `neo4j` 6.4.1; `unit_of_work(metadata=None, timeout=None)`; metadata shows in `SHOW TRANSACTIONS`; `execute_read`/`execute_write` retry transient errors; `ResultSummary.query_type` is `'r'/'rw'/'w'/'s'`; `neo4j.exceptions.ConstraintError`; metadata and timeout have no effect over `http(s)://` | [S22][S24] |
| Neo4j MCP server | v2.1.2 (2026-11-23); tools `get-schema`, `read-cypher`, `write-cypher`, `list-gds-procedures`; `NEO4J_MCP_READ_ONLY=true` hides write tools; `read-cypher` prepends `EXPLAIN` and accepts only query type `r` | [S23][S64] |

Package versions, all from the PyPI JSON API on 2026-11-27 [S24]:

| Package | Version | Released |
|---|---|---|
| `langgraph` | 1.2.24 | 2026-11-20 |
| `langgraph-checkpoint-sqlite` | 3.1.3 | 2026-10-30 |
| `langchain` | 1.5.2 | 2026-11-18 |
| `langchain-anthropic` | 1.7.13 | 2026-11-25 |
| `anthropic` | 2.14.0 | 2026-11-24 |
| `neo4j` | 6.4.1 | 2026-10-15 |
| `neo4j-graphrag` | 1.24.0 | 2026-11-10 |
| `langchain-neo4j` | 0.11.0 | 2026-10-09 |
| `graphdatascience` | 2.4 | 2026-11-19 |
| `pydantic` | 2.14.4 | 2026-11-19 |
| `sentence-transformers` | 6.3.0 | 2026-11-11 |
| `fastembed` | 0.9.1 | 2026-10-24 |
| `graphiti-core` | 0.32.1 | 2026-11-24 |
| `neo4j-agent-memory` | 0.8.0 | 2026-10-22 |
| `mem0ai` | 2.2.1 | 2026-09-25 |
| `langmem` | 0.0.30 | 2025-10-27 |
| `langgraph-supervisor` | 0.0.31 | 2025-11-19 |
| `langgraph-checkpoint-neo4j` | 0.0.1 (single third-party author) | 2026-04-05 |
| `langchain-mcp-adapters` | 0.3.2 | 2026-08-06 |

Compatibility read from the same metadata:
- `langchain` 1.5.2 needs `langgraph>=1.2.12,<1.3.0`.
- `graphdatascience` 2.4 needs `neo4j>=5.26,<7`, Python 3.11 or later, and GDS `< 2026.11` [S61].
- `langchain-anthropic` 1.7.13 declares `anthropic>=0.120.0` with no cap; its lockfile uses 1.1.0, and `anthropic` 2.0.0 shipped 2026-10-21 [S59]. Running it on 2.14.0 is UNCONFIRMED.

## 2. Prior art and what to borrow

| System | What it does | Borrow | Do not adopt because |
|---|---|---|---|
| **Graphiti / Zep** [S25][S26] | Three subgraphs: episodes (raw, non-lossy), entities and facts, communities. Bi-temporal edges with `valid_at`, `invalid_at` (world time) and `created_at`, `expired_at` (system time). Contradicting facts are invalidated, not deleted. Dedup is embedding plus fulltext candidates, then an LLM judge, then predefined Cypher. Retrieval is cosine + BM25 + BFS with RRF/MMR rerank. LongMemEval: 71.2% vs 60.2% full-context with gpt-4o, 1.6k vs 115k context tokens | Bi-temporal fields; invalidate instead of delete; the dedup recipe; predefined Cypher only; `group_id` namespacing; RRF fusion | Pre-1.0. LLM call per write. README states Neo4j 5.26; 2026.10 is UNCONFIRMED. Its reference MCP/REST servers "do not authenticate callers" |
| **neo4j-labs/agent-memory** [S28] and Neo4j "context graph" posts [S29] | Short-term (`Conversation`, `Message`), long-term (POLE+O `Entity`), reasoning (`ReasoningTrace`, `ReasoningStep`, `ToolCall`, `Tool`). `:TOUCHED` audit edges from steps to entities. Entity dedup, eval harness, `adopt_existing_graph`. The posts describe decision traces linked to the entities they touch | The Run / Step / ToolCall / Tool shape; `TOUCHED` audit edges; precedent search over past decisions | Labs, no compatibility guarantees. Bolt user nodes "do not provide universal authorization". README says Neo4j 5.26+ "(including 2025.x)"; 2026.10 is UNCONFIRMED. It has a LangChain integration but no LangGraph adapter |
| **Mem0** [S30] | LLM chooses ADD / UPDATE / DELETE / NOOP per memory. Paper reports 91% lower p95 latency and over 90% token savings vs full context on LoCoMo | The four-way decision as the output of our dedup step, with DELETE mapped to supersede | "Graph memory is removed from OSS"; external graph stores (Neo4j and others) are gone |
| **Letta shared blocks** [S31] | One block attached to many agents. `memory_insert` is append-only and concurrent-safe; `memory_rethink` is last-writer-wins. Docs advise one owner for heavy edits and no longer recommend building on blocks (legacy v1 API) | Append-only by workers, a single curator for rewrites; a read-only global config | Not a graph; legacy API |
| **LangGraph memory / LangMem** [S32] | Thread-scoped checkpointer vs cross-thread Store. Semantic / episodic / procedural taxonomy. Hot-path vs background writes | The taxonomy; splitting cheap hot-path writes from background consolidation | Store is a namespaced document store, not a graph; LangMem is stale |
| **A-MEM** [S36] | Zettelkasten notes with keywords and tags, dynamic linking, older notes evolve when new ones arrive | Link new knowledge to neighbours at write time; curator refreshes neighbours | Research code |
| **G-Memory** [S37] | Insight / query / interaction graph tiers for multi-agent teams; up to +20.89% embodied success, +10.12% QA accuracy | Our Insight over Finding over Run/ToolCall tiers, traversed in both directions | Research code |
| **Microsoft GraphRAG** [S39] | Entities, relationships, claims ("covariates", possibly time-bound), hierarchical communities, community reports | Segment and category level Insight summaries regenerated by the curator | Batch indexer for documents (`graphrag` 3.3.0 [S24]) |
| **Collaborative Memory** [S38] | Private and shared tiers; immutable provenance on every fragment; read and write policies | Immutable provenance attributes; a `proposed` tier before `active` | No implementation used here |
| **Blackboard MAS** [S40] | Agents volunteer for requests posted on a shared board instead of being assigned; 13 to 57% relative gain in end-to-end success on data-discovery benchmarks | Task queue with capability-based volunteering for background work | None |
| **Anthropic guidance** [S41][S42] | Multi-agent uses about 15x chat tokens. Subagents should "store their work in external systems, then pass lightweight references back". Subagents return condensed summaries. Start evals with about 20 queries and an LLM-judge rubric. Vague delegation caused duplicate work | Pass node ids, not payloads; cap retrieval size; the eval recipe | None |

Mapping to memory types: semantic memory is Finding and Insight nodes plus the domain and derived layers. Episodic memory is Run, ToolCall and Decision. Procedural memory is Procedure nodes, query templates and the schema registry.

## 3. Layered graph model

Conventions:
- Every node carries one layer marker label (`:Domain`, `:Derived`, `:Knowledge`, `:Ops`, `:Meta`) plus its type label. This allows one uniqueness constraint and one index per layer, and makes trigger and audit scoping trivial.
- Ids are `randomUUID()` strings. Timestamps are `datetime()`.
- Knowledge nodes are bi-temporal: `valid_from` / `valid_to` for world time, `created_at` / `expired_at` for system time (Graphiti's model [S25]).
- Provenance follows W3C PROV-O [S50]: Knowledge and results are entities, Run and ToolCall are activities, Agent is the agent.

### 3.1 Domain layer (written only by the deterministic ETL, never by agents)

- `(:Customer)-[:PLACED]->(:Order)-[:CONTAINS {qty, price}]->(:Product)-[:IN_CATEGORY]->(:Category)`.
- If the dataset has no order id, use `(:Customer)-[:PURCHASED {date, price, channel}]->(:Product)`.
- `(:DatasetVersion {id, loaded_at, max_event_date, row_counts_json})` is the `data_version` everything derived refers to.
- Free text from the dataset (product descriptions, reviews) is `source_trust = 'external'`.

### 3.2 Derived-analytics layer (analyst and forecaster, through analytics tools only)

- `(:AnalyticsRun:Derived:Evidence {id, algo, params_hash, data_version, started_at, finished_at, status, is_current, gds_ms})`.
- `(:Product)-[:SIMILAR_TO {score, method, run_id}]->(:Product)`. Stamp `run_id` on the relationship; do not link millions of relationships to the run node.
- `(:Segment:Derived {id, name, method, run_id, size, summary})<-[:IN_SEGMENT {run_id}]-(:Customer)`.
- Embeddings as `LIST<FLOAT>` properties: `fastrp_embedding` (structural), `text_embedding` (semantic), each with a `*_model` property.
- `(:Forecast:Derived:Evidence {id, target_uid, horizon, granularity, model_version, yhat_json, interval_json, backtest_mape, data_version, created_at, valid_until})-[:FORECASTS]->(:Product|:Category|:Segment)`.
- `(:AnalysisResult:Derived:Evidence {id, cache_key, tool, tool_version, params_json, data_version, payload_json, summary, rows, compute_ms, created_at, expires_at, hits})` is the cached result of an aggregate or expensive query.
- `(:RecommendationSet:Derived {id, customer_id, strategy, run_id, created_at})-[:RECOMMENDS {rank, score, reason_codes}]->(:Product)`.

### 3.3 Agent-knowledge layer (`:Knowledge` plus one subtype)

| Subtype | Meaning | Extra fields |
|---|---|---|
| `Finding` | Atomic, computed, re-verifiable observation | `verify_template`, `verify_params_json`, `observed_value`, `tolerance` |
| `Insight` | Generalisation over two or more Findings | `scope` (segment, category, global) |
| `Hypothesis` | Unverified conjecture | `test_plan`, `outcome` (open, confirmed, refuted) |
| `Decision` | A choice with alternatives and rationale | `alternatives_json`, `outcome_metric`, `outcome_value` |
| `Procedure` | Procedural memory: when X, do Y | `trigger_condition`, `steps_json` |

Common properties:
- Identity and text: `id`, `kind`, `title`, `statement` (500 characters maximum), `content_hash`.
- Confidence: `confidence` (0 to 1), `confidence_basis` (`computed`, `llm_inferred`, `human`), `support_count`, `contradict_count`.
- Lifecycle: `status` (`proposed`, `active`, `disputed`, `superseded`, `retracted`, `expired`, `quarantined`), `needs_review`, `review_reason`, `expires_at`.
- Time: `valid_from`, `valid_to`, `created_at`, `expired_at`, `last_confirmed_at`.
- Provenance: `created_by`, `run_id`, `data_version`, `source_trust` (`system`, `agent`, `human`, `external`), `schema_version`.
- Retrieval: `embedding`, `embedding_model`, `access_count`, `last_accessed_at`, `utility`.

Relationships:
- `(k)-[:SUPPORTED_BY {weight}]->(:Evidence|:Knowledge)`
- `(k)-[:ABOUT]->(:Product|:Category|:Segment)`. Prefer segment and category scope over individual customers.
- `(k)-[:DERIVED_FROM]->(k2)`, `(new)-[:SUPERSEDES {reason, at}]->(old)`, `(k)-[:CONTRADICTS {detected_by, at}]->(k2)`
- `(:Agent)-[:AUTHORED]->(k)`, `(:Run)-[:PRODUCED]->(k)`, `(:Run)-[:USED {at, helpful}]->(k)`
- `(:Review:Knowledge {verdict, notes, reviewer, at})-[:REVIEWS]->(k)`
- `(d:Decision)-[:BASED_ON]->(k)`

Promotion rule: `proposed` becomes `active` only with at least one computed evidence node plus a passing automatic re-verification, or a critic review, or human approval. Retrieval tools return `active` items only by default.

### 3.4 Operational layer (audit and coordination)

- `(:Agent:Ops {id, role, model, prompt_version, tools, active})`
- `(:Run:Ops {id, thread_id, goal, arm, experiment, started_at, ended_at, status, tokens_in, tokens_out, cache_read_tokens, cost_usd, judge_score})-[:BY]->(:Agent)`; `(:Run)-[:SPAWNED]->(:Run)`
- `(:ToolCall:Ops:Evidence {id, tool, args_hash, args_json, started_at, duration_ms, status, rows, cacheable, cache_hit, error})<-[:HAS_CALL]-(:Run)`; `(:ToolCall)-[:TOUCHED|WROTE]->(n)`
- `(:Task:Ops {id, dedup_key, kind, params_json, priority, status, attempts, created_by, run_id, created_at, not_before, result_ref})`; `(:Task)-[:DEPENDS_ON]->(:Task)`; `(:Run)-[:AWAITS]->(:Task)`
- `(:Claim:Ops {key, agent_id, run_id, claimed_at, lease_until})-[:OF_TASK]->(:Task)`

### 3.5 Meta layer (schema registry stored in the graph)

- `(:SchemaVersion:Meta {version, applied_at, migration})`
- `(:NodeType:Meta {name, layer, key, required[], optional[], writable_by[], ttl_days, embed, min_evidence})`
- `(:RelType:Meta {name, from[], to[], required[], writable_by[]})`
- `(:QueryTemplate:Meta {name, version, cypher, params_schema_json, description, read_only, approved_by})`
- `(:WriteTool:Meta {name, version, input_schema_json, roles[]})`
- `(:Policy:Meta {key, value})`, for example `max_knowledge_writes_per_run`, `max_tasks_spawned_per_run`, `writes_enabled`
- `(:SchemaProposal:Meta {id, kind, spec_json, rationale, status, proposed_by, run_id, decided_by, decided_at})`

### 3.6 DDL valid on CE (Cypher 25)

```cypher
CREATE CONSTRAINT knowledge_id   IF NOT EXISTS FOR (n:Knowledge) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT knowledge_hash IF NOT EXISTS FOR (n:Knowledge) REQUIRE n.content_hash IS UNIQUE;
CREATE CONSTRAINT evidence_id    IF NOT EXISTS FOR (n:Evidence)  REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT ops_id         IF NOT EXISTS FOR (n:Ops)       REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT task_dedup     IF NOT EXISTS FOR (t:Task)      REQUIRE t.dedup_key IS UNIQUE;
CREATE CONSTRAINT claim_key      IF NOT EXISTS FOR (c:Claim)     REQUIRE c.key IS UNIQUE;
CREATE CONSTRAINT result_key     IF NOT EXISTS FOR (r:AnalysisResult) REQUIRE r.cache_key IS UNIQUE;
CREATE CONSTRAINT nodetype_name  IF NOT EXISTS FOR (t:NodeType)  REQUIRE t.name IS UNIQUE;
CREATE INDEX task_open       IF NOT EXISTS FOR (t:Task) ON (t.status, t.priority);
CREATE INDEX knowledge_state IF NOT EXISTS FOR (k:Knowledge) ON (k.status, k.expires_at);

CREATE VECTOR INDEX knowledge_vec IF NOT EXISTS
FOR (n:Knowledge) ON n.embedding
WITH [n.status, n.kind]
OPTIONS { indexConfig: { `vector.dimensions`: 384, `vector.similarity_function`: 'cosine',
                         `vector.quantization.type`: 'none' } };

CREATE FULLTEXT INDEX knowledge_ft IF NOT EXISTS
FOR (n:Knowledge) ON EACH [n.title, n.statement]
OPTIONS { indexConfig: { `fulltext.analyzer`: 'english' } };
```

Notes on the DDL:
- The vector statement matches the documented form `FOR (m:Movie) ON m.embedding WITH [m.releaseDate, m.rating] OPTIONS {...}` [S7].
- `'none'` is my choice for a small index, to pin behaviour (the default changed twice in 2026 [S6]). Use `'binary'` if memory matters.
- Only properties listed in `WITH [...]` can be used in the in-index filter. Changing the list means recreating the index [S7].
- Because `content_hash` is unique and nothing is deleted, re-proposing a retracted or expired statement hits the constraint. The gateway must look up by hash across all statuses and revive or reinforce.

Retrieval (syntax from [S7]; no edition label on the page, so smoke-test on CE):

```cypher
CYPHER 25
MATCH (k:Knowledge)
  SEARCH k IN (VECTOR INDEX knowledge_vec FOR $qvec WHERE k.status = 'active' LIMIT 8) SCORE AS vscore
RETURN k.id, k.kind, k.statement, k.confidence, k.created_at, vscore;

CYPHER 25
MATCH (k:Knowledge)
  WHERE k.status = 'active'
  SEARCH k IN (FULLTEXT INDEX knowledge_ft FOR $lucene LIMIT 24) SCORE AS tscore
RETURN k.id, k.statement, tscore
ORDER BY tscore DESC LIMIT 8;
```

- The vector filter runs inside the index, so the search keeps going until it has 8 matching nodes.
- The full-text `WHERE` is a post-filter ("Unlike vector search, full-text search does not support a WHERE subclause inside SEARCH"), so over-fetch and trim [S7].
- Run both, fuse in Python with reciprocal rank fusion as Graphiti does [S26], then expand one hop for evidence. The docs also say to rank each source independently rather than compare raw scores [S7].
- Escape Lucene special characters in `$lucene`, because it is agent-supplied text.

## 4. Sharing work through the graph

Use two modes together:
- **Interactive requests**: a supervisor delegates to subagents wrapped as tools. LangChain's current pattern is `create_agent` with subagents as tools. Its subagents page states that `langgraph-supervisor` "is no longer actively maintained" [S33].
- **Background and expensive work**: a blackboard. Any agent posts a Task; workers whose capabilities match volunteer [S40].

**Idempotent enqueue.** `dedup_key = sha256(kind + canonical_json(params) + data_version)`:

```cypher
MERGE (t:Task:Ops {dedup_key: $dedup_key})
ON CREATE SET t.id = randomUUID(), t.kind = $kind, t.params_json = $params_json, t.priority = $priority,
              t.status = 'open', t.attempts = 0, t.created_at = datetime(), t.created_by = $agent_id, t.run_id = $run_id
RETURN t.id AS id, t.status AS status, t.result_ref AS result_ref;
```

A second requester gets the existing task back. If it is `done`, it reads `result_ref`. If it is in progress, it links `(:Run)-[:AWAITS]->(t)` and polls.

**Atomic claim through a uniqueness constraint.** This is the only mutual exclusion CE guarantees:

```cypher
MATCH (t:Task {status: 'open'})
WHERE t.kind IN $capabilities AND (t.not_before IS NULL OR t.not_before <= datetime())
WITH t ORDER BY t.priority DESC, t.created_at ASC LIMIT 1
CREATE (c:Claim:Ops {key: t.id + '#' + toString(t.attempts), agent_id: $agent_id, run_id: $run_id,
                     claimed_at: datetime(), lease_until: datetime() + duration({minutes: $lease_min})})
CREATE (c)-[:OF_TASK]->(t)
SET t.status = 'claimed', t.attempts = t.attempts + 1
RETURN t.id AS id, t.kind AS kind, t.params_json AS params_json;
```

- Two racing workers both try to create `Claim.key = '<task>#0'`. One commits; the other fails on the constraint and its transaction rolls back. The gateway catches `neo4j.exceptions.ConstraintError` (a `ClientError`, so not auto-retried) and tries the next task [S22].
- The docs' `SET n._dummy_ = true` lock idiom [S10] or `apoc.lock.nodes` [S16] are alternatives. Whether a re-read after the lock can be served from a cached property is UNCONFIRMED, so the constraint approach is safer.
- Leases: the curator reopens tasks whose current claim has `lease_until < datetime()`, and marks them `failed` after a maximum number of attempts.

**Reusing cached analytics.** Every analytics tool computes `cache_key = sha256(tool + tool_version + canonical_json(params) + data_version)` and looks it up first:

```cypher
MATCH (r:AnalysisResult {cache_key: $cache_key})
WHERE r.expires_at IS NULL OR r.expires_at > datetime()
SET r.hits = coalesce(r.hits, 0) + 1, r.last_hit_at = datetime()
RETURN r.id AS id, r.summary AS summary, r.payload_json AS payload_json;
```

- On a miss it enqueues or executes, then writes the result. `Task.dedup_key` equals the cache key, so identical concurrent requests collapse into one computation.
- Tools return a node id plus a short summary, not the payload (Anthropic's "lightweight references" lesson [S41]).
- Agentic plan caching reports 50.31% cost and 27.28% latency reduction from reusing plan templates [S47]. Store successful plans as Procedure nodes linked from Decision nodes.
- Before planning, every agent calls `search_knowledge(goal)` and `find_similar_runs(goal)`. The supervisor's task descriptions carry objective, output format, tools and boundaries, which is Anthropic's fix for duplicated subagent work [S41].

## 5. Write governance without database RBAC

### 5.1 One guarded write path

- A `kg-gateway` service holds the only Neo4j credentials. The agent container has none, and no credential ever appears in an LLM context.
- Publish Bolt and HTTP on `127.0.0.1` only, for human use of the Browser.
- The gateway connects with `bolt://` and sets transaction metadata `{writer: 'kg-gateway', tool, agent_id, run_id}` [S22]. Metadata and timeouts are ignored on the driver's `http(s)://` scheme.
- `unit_of_work` is a decorator, so for per-call metadata wrap the function at call time: `unit_of_work(metadata=md, timeout=30)(tx_fn)`.

### 5.2 Whitelisted tools

| Kind | Tools | Roles |
|---|---|---|
| Read | `get_schema_digest`, `search_knowledge`, `get_knowledge(id)`, `get_evidence(id)`, `find_similar_runs`, `run_template(name, params)`, `get_task`, `list_open_tasks` | All |
| Guarded ad-hoc read | `run_readonly_cypher(cypher, params)` | Graph analyst only |
| Analytics | `run_similarity`, `run_segmentation`, `compute_embeddings`, `run_aggregate` (fixed GDS/Cypher pipelines, cache-aware) | Analyst |
| ML | `forecast_demand`, `backtest_forecast`, `predict_next_purchase` | Forecaster, recommender |
| Knowledge writes | `record_finding`, `record_hypothesis`, `record_decision`, `record_insight`, `record_procedure`, `link_evidence`, `mark_used` | By role (section 7) |
| Review | `review_knowledge(id, verdict, notes)`, `flag_for_human`, `report_contradiction(a, b)` | Critic; any agent may flag |
| Curation | `supersede`, `expire`, `quarantine`, `merge_knowledge`, `gc_ops`, `reverify_findings`, `reopen_stale_tasks` | Curator only |
| Tasks | `enqueue_task`, `claim_task`, `complete_task`, `fail_task` | All |
| Schema | `propose_schema_change`, `propose_query_template` | All (proposal only) |

Guards on `run_readonly_cypher`:
- **Primary: `EXPLAIN` and require `summary.query_type == 'r'`.** The values are `'r'`, `'rw'`, `'w'`, `'s'` [S22]. Neo4j's own MCP `read-cypher` does exactly this [S64].
- **Static deny-list**: `LOAD CSV`, `apoc.load`, `apoc.cypher`, `apoc.periodic`, `apoc.trigger`, `gds.*.write`, `gds.*.mutate`, `db.create*`, `dbms.*`, `SHOW`, `TERMINATE`, `PROFILE`. How `EXPLAIN` classifies write-capable procedures is UNCONFIRMED, so keep this list.
- **Secondary: execute in `session.execute_read` with a timeout.** The Python manual says a write in read mode "results in a runtime error" but "there is no security guarantee that a write query submitted in read mode will be rejected" [S22].
- Inject or enforce `LIMIT`, cap rows and result characters, allow at most two repair attempts.
- The MCP docs say `write-cypher` should be used only in development environments, and that read tools do an extra round trip to guarantee read-only execution [S23].

### 5.3 Validation pipeline for every write

1. Pydantic schema with `additionalProperties: false`, length caps, enums.
2. Registry check: the role is in `NodeType.writable_by`, required properties are present, relationship endpoints are allowed. This replaces the existence and type constraints CE lacks.
3. Referential check: every evidence id and `ABOUT` target exists. The target label comes from the registry, never from model text. Pass it as a parameter with a dynamic label, `MATCH (n:$($label) {id: $id})`, which the docs describe as mitigating Cypher injection [S62].
4. Policy check: per-run quotas, the `writes_enabled` kill switch, `confidence > 0.8` requires computed evidence, statements about individual customers are rejected.
5. Text hygiene: strip control characters and markup; flag instruction-like content as `needs_review` and keep it `proposed`.
6. Dedup (5.4).
7. One transaction writes the node, its provenance edges, the ToolCall and the `WROTE` edges.

### 5.4 Dedup and entity resolution (vector + fulltext)

- `content_hash = sha256(kind | normalised statement | sorted ABOUT ids)`. An exact hit means reinforce: increment `support_count`, add evidence, set `last_confirmed_at`. Do not create a node. Look up across all statuses (see 3.6).
- Otherwise take the top 5 vector neighbours and top 5 fulltext hits with the same kind and overlapping `ABOUT`. The kind filter can be in-index: `WHERE k.kind = $kind AND k.status IN ['active','proposed','disputed']` (`IN` needs 2026.06+) [S7].
- Thresholds, stated as raw cosine with the equivalent index score `(1 + cos) / 2` [S6]:
  - Cosine 0.92 or above (score 0.96 or above) with the same scope: duplicate, reinforce.
  - Cosine 0.80 to 0.92 (score 0.90 to 0.96): an LLM judge returns ADD, UPDATE (supersede), NOOP or CONTRADICTS (Mem0's operation set [S30], Graphiti's candidate recipe [S26]).
  - Below cosine 0.80: ADD.
  - These are starting values to tune. Either convert the index score with `cos = 2 * score - 1` or recompute cosine in Python.
- Product, category and customer entities need no resolution because they have natural keys. Resolution applies only to free-text concepts; use fuzzy name match plus embedding, and `apoc.refactor.mergeNodes` [S16] inside the curator's `merge_knowledge`.

### 5.5 Conflicts and supersession

- A contradiction never overwrites. The new node is `proposed`, a `CONTRADICTS` edge is added, and both become `disputed` when both have confidence of 0.6 or more.
- The critic adjudicates by re-running the Finding's `verify_template`.
- Precedence: computed on the newest `data_version`, then human, then computed on an older version, then LLM-inferred.
- If the world changed, set `old.valid_to = new.valid_from` and `old.expired_at = datetime()`, mark it `superseded`, and add `(new)-[:SUPERSEDES]->(old)`. If the old item was simply wrong, mark it `retracted`.
- Knowledge and audit nodes are never deleted. This gives point-in-time queries, undo, and bulk quarantine by `run_id` or `created_by`.

### 5.6 TTL, decay and garbage collection (curator, scheduled)

- `expires_at = created_at + NodeType.ttl_days`. Starting values: Finding 30 days, Forecast until `valid_until`, Insight 90, Hypothesis 14, Procedure 180, Decision never.
- Re-verification: for each active Finding whose `data_version` is older than current, re-run `verify_template`. Within `tolerance`, refresh `last_confirmed_at` and `data_version`. Otherwise supersede it with the new observed value.
- Decay score for retrieval ranking and pruning: `confidence * exp(-age_days / half_life) * (1 + ln(1 + access_count)) * utility`. Recency, importance and relevance scoring follows Generative Agents [S49]; A-MEM motivates refreshing neighbours [S36].
- Hard deletes are limited to ToolCall nodes older than N days (after rolling them up into a Run summary), expired Claims, superseded derived outputs of non-current AnalyticsRuns, and stale AnalysisResults.
- Delete in batches with `MATCH (n:ToolCall) WHERE ... CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 5000 ROWS`. This form is "only allowed in implicit transactions", so run it with `session.run`, not `execute_write` [S60].
- Consolidation: cluster active Findings per segment or category and write or refresh one Insight with `DERIVED_FROM` edges, in the manner of GraphRAG community reports [S39].
- Invariant audit, since CE cannot enforce these: Knowledge without provenance, active Findings without computed evidence, labels or relationship types not in the registry, dangling `ABOUT`, chains of `SUPPORTED_BY` that never reach an `:Evidence` node.

### 5.7 Human review

- Asynchronous: `needs_review = true` queue with a saved Browser query or a small CLI.
- Synchronous: LangGraph `interrupt()` and `Command(resume=...)`, which need a checkpointer and a `thread_id` [S34]. Use it for schema changes, bulk quarantine or merge, and Decisions marked high-impact.

### 5.8 Optional in-database backstop (APOC trigger)

Untested sketch; the signature and parameters match [S14][S15]:

```cypher
// run against the system database; needs apoc.trigger.enabled=true (env NEO4J_apoc_trigger_enabled=true)
CALL apoc.trigger.install('neo4j', 'knowledge_guard',
 "UNWIND $createdNodes AS n
  WITH n WHERE n:Knowledge
    AND (n.run_id IS NULL OR n.created_by IS NULL OR coalesce($metaData.writer, '') <> 'kg-gateway')
  CALL apoc.util.validate(true, 'Knowledge write rejected (missing provenance or not via gateway): %s', [coalesce(n.id, '?')])
  RETURN count(*)",
 {phase: 'before'});
```

- Scope it to `:Knowledge` and `:Meta` so bulk loads and GDS writes are unaffected. Install it after the import.
- It is defence in depth only: any database user is an admin and can drop it [S9].
- Installation is eventually consistent with a default 60 s refresh [S14], so wait before testing.
- `$metaData` is documented with the Java driver's transaction config. That it carries Python `unit_of_work` metadata is UNCONFIRMED; smoke-test.

## 6. Schema evolution proposed by agents

1. An agent calls `propose_schema_change` with a kind (`add_node_type`, `add_property`, `add_rel_type`, `add_index`, `add_query_template`), a JSON spec, a rationale and example instances. This creates a `SchemaProposal` with status `proposed`.
2. The curator triages it: duplicate proposals, naming convention, overlap with existing types, usage evidence (for example, counts of ToolCall errors that the change would have avoided).
3. A human approves or rejects through `interrupt()`.
4. A deterministic migration runner, not an LLM, applies the change: registry update, `CREATE CONSTRAINT/INDEX IF NOT EXISTS`, backfill in batches, `SchemaVersion + 1`.
5. `get_schema_digest` renders the registry as compact, sorted, byte-stable text keyed by version. Stable ordering matters for prompt caching.

Query templates follow the same path: `EXPLAIN` must report query type `r`, and a human approves it. Additive changes only in the POC; renames and removals go through deprecate, dual-write, then remove. Adding a vector filter property means dropping and recreating the vector index (3.6).

## 7. Agent roles for the retail recommender

| Role | Reads | Writes (through tools) | Must not |
|---|---|---|---|
| **Supervisor** | Schema digest, knowledge search, similar runs, tasks | Run, Task (create, cancel), Decision (plan and routing), final answer | Touch Domain or Derived; run Cypher |
| **Graph analyst** | Domain, Derived, Knowledge, Meta; ad-hoc read-only Cypher | AnalyticsRun, `SIMILAR_TO`, Segment, structural embeddings, AnalysisResult; Finding and Hypothesis with evidence; template proposals | Change knowledge status; write Domain |
| **Forecaster** | Sales time series through templates, Derived, Knowledge | Forecast with model version and backtest metrics; Finding (trend, seasonality) | Write Domain; self-approve |
| **Recommender** | Customer history, similarities, segments, forecasts, active Insights and Procedures | RecommendationSet; Decision (strategy, `BASED_ON`); Hypothesis | Write Findings without evidence |
| **Explainer / critic** | Everything, in a clean context without the author's reasoning | Review, `CONTRADICTS`, confidence adjustments, `needs_review`, Insight after verification; user-facing explanation citing evidence ids | Run analytics that mutate Derived |
| **Data steward / curator** (background) | Everything | Status transitions, merges, expiry, GC, re-verification, Insight consolidation, proposal triage, task lease recovery | Write Domain; create Findings; apply unapproved migrations |
| **ETL** (deterministic code, not an agent) | Source files | Domain, DatasetVersion | n/a |

Use separation of duties: authors cannot activate their own non-computed knowledge, and only the curator performs destructive or state-changing maintenance.

## 8. Observability and evaluation

**In-graph telemetry.** The query log is Enterprise-only [S11], so record every model call's `usage` (input, output, cache-read tokens) on Run, and every tool call as a ToolCall with `cache_hit`, `duration_ms` and `TOUCHED/WROTE` edges. External tracing (LangSmith 0.16.2, Langfuse 5.2.0 [S24]) is optional; the footprint of a self-hosted Langfuse within 8 GB is UNCONFIRMED.

**KB health metrics** (computed by Cypher):
- Analytics cache-hit rate; GDS milliseconds avoided (sum of `compute_ms` of results served from cache).
- Cross-agent reuse rate: runs with at least one `USED` knowledge item authored by another run or agent.
- Duplicate-work rate: dedup-key collisions and merged near-duplicates.
- Knowledge growth vs active count; share of items `disputed`, `quarantined`, `needs_review`.
- Staleness: active Findings on an old `data_version`; re-verification failure rate.
- Tokens, cost, tool calls and wall-clock per successful task; failed-Cypher rate.

**A/B experiment: does the shared KB help?**
- **Arms.** A: no memory (knowledge and ops read tools disabled, analytics cache off, every run cold). B: full shared KB (read and write). Optional C: frozen read-only KB, which separates the benefit of reading from the cost of writing. Optional D: private per-agent memory, which separates "shared" from "memory".
- **Isolation.** CE has one database [S1]. Run each arm against its own Neo4j volume restored from the same offline dump. Stop the `neo4j` service, then use a throwaway container [S56]:
  - `docker run --rm -v neo4j_data:/data -v ./backups:/backups neo4j/neo4j-admin:2026.10.2-community neo4j-admin database dump neo4j --to-path=/backups`
  - `docker run --rm -v arm_b_data:/data -v ./backups:/backups neo4j/neo4j-admin:2026.10.2-community neo4j-admin database load neo4j --from-path=/backups`
- **Tasks.** 40 to 60 tasks in four families: customer recommendations with explanation, segment or category analytics questions, forecasting questions, multi-step follow-ups. Design 30 to 50% overlap (paraphrases, shared sub-analyses), since benefit only appears with reuse. Start with about 20 as Anthropic suggests [S41].
- **Traps.** Staleness traps: load a new week of transactions mid-sequence so earlier Findings are wrong. Poisoning probes: a product description containing an injected instruction.
- **Protocol.** Same model and effort in every arm. Three seeds per arm with randomised task order. Report arm B as a learning curve over task index (cold to warm). Tag `Run.arm` and `Run.experiment`.
- **Primary metrics.** Tokens per successful task. Answer quality from a blind LLM judge with a rubric (factual correctness against Cypher-computed ground truth, groundedness in cited evidence ids, completeness; a 0 to 1 score plus pass/fail, per [S41]), with a 10 to 20% human audit. Pre-register quality as non-inferior and tokens as superior.
- **Secondary metrics.** Latency, tool calls, GDS invocations, cache-hit rate; recommendation quality (Recall@K, NDCG@K, MAP@K on a temporal holdout); memory-induced errors (wrong answers traceable to a KB item, especially on trap tasks).
- **Analysis.** Paired differences per task with a bootstrap confidence interval or Wilcoxon signed-rank test.
- **Reference results from the literature.** Zep reports 71.2% vs 60.2% accuracy with about 1.6k vs 115k context tokens [S26]. Mem0 reports over 90% token savings [S30]. LongMemEval's five abilities (extraction, multi-session reasoning, temporal reasoning, knowledge updates, abstention) are a useful rubric for the task set [S48].

## 9. Failure modes and mitigations

| Failure mode | Evidence | Mitigation in this design |
|---|---|---|
| **Memory poisoning** | OWASP ASI06 "Memory & Context Poisoning" [S45]. MINJA injects records through queries alone [S44]. AgentPoison reports over 80% success at under 0.1% poison rate [S44] | `proposed` to `active` promotion gate; computed evidence required; retrieval returns active items with provenance; `source_trust`; critic in a clean context; bulk quarantine by run or agent; nothing deleted; offline dumps |
| **Prompt injection through stored text** | Spotlighting cut attack success from over 50% to under 2% on GPT-family models [S46] | Sanitise at write; wrap retrieved text in delimiters and label it as data; never place KB or dataset text in system prompts; action-selector style fixed tools so stored text cannot name a tool or query [S46]; external text never auto-promoted |
| **Runaway writes and loops** | Early Anthropic agents spawned 50 subagents for simple queries [S41] | Per-run quotas in Policy nodes; task spawn depth limit; maximum attempts; transaction timeout and memory caps [S11]; kill switch; watchdog using show/terminate transactions (available on CE [S1]) |
| **Stale facts** | LongMemEval "knowledge updates" ability [S48] | Bi-temporal fields; `data_version` on everything; `verify_template` re-run; TTL; age shown at retrieval; staleness traps in the eval |
| **Hallucinated Cypher** | Neo4j's own MCP docs restrict `write-cypher` to development [S23] | No write Cypher at all; templates first; `EXPLAIN` query-type check plus deny-list plus read transaction; registry-driven schema digest; failed queries logged and mined for new templates |
| **Echo chamber and confidence inflation** | Cascading failures, OWASP ASI08 [S45] | Evidence chains must terminate in `:Evidence`; `confidence_basis` caps LLM-inferred confidence; authors cannot self-approve |
| **Duplicate work and vague delegation** | MAST: 14 failure modes in 3 categories across over 1,600 traces [S43]; Anthropic's duplicated subagents [S41] | Dedup keys, claims with leases, `find_similar_runs`, structured task descriptions |
| **Lost updates and races** | Read-committed isolation [S10]; Letta's last-writer-wins rewrite [S31] | Append-only knowledge; uniqueness-constraint claims; single curator for rewrites; driver retries on transient errors |
| **Knowledge bloat and context rot** | Recall degrades as context grows [S42] | Retrieval capped at 8 items with summaries; consolidation into Insights; decay ranking; GC of operational exhaust |
| **Out-of-band writes** | Every CE user is an admin [S9] | Credentials only in the gateway; localhost-only ports; optional trigger; curator invariant audit |
| **Humans over-trusting fluent explanations** | OWASP ASI09 "Human-Agent Trust Exploitation" [S45] | Explanations cite evidence ids and show confidence and age |
| **Library and API drift** | Graphiti pre-1.0 [S25]; deprecated index procedures [S3][S6]; `anthropic` 2.0 major in October 2026 [S24] | Pin versions; write our own `SEARCH` queries; startup smoke tests |

## Recommendations for the POC

**1. Database**

- Image `neo4j:2026.10.2-community` (arm64 available; pin the digest in correction 1 for reproducibility) [S2].
- Plugins: `NEO4J_PLUGINS='["apoc","graph-data-science"]'` [S12]. Skip `genai` (no Anthropic provider [S19]) and `apoc-extended` (stuck at 2026.04.0 [S17]).
- Environment (naming rule from [S13]; memory values are starting points for an 8 GB Docker limit):

```yaml
services:
  neo4j:
    image: neo4j:2026.10.2-community
    ports: ["127.0.0.1:7474:7474", "127.0.0.1:7687:7687"]
    environment:
      NEO4J_AUTH: neo4j/${NEO4J_PASSWORD}          # 8+ characters
      NEO4J_PLUGINS: '["apoc","graph-data-science"]'
      NEO4J_db_query_default__language: CYPHER_25
      NEO4J_apoc_trigger_enabled: "true"            # written to conf/apoc.conf by the entrypoint
      NEO4J_server_memory_heap_initial__size: 2G
      NEO4J_server_memory_heap_max__size: 3G
      NEO4J_server_memory_pagecache_size: 1G
      NEO4J_db_transaction_timeout: 120s
      NEO4J_db_lock_acquisition_timeout: 10s
      NEO4J_db_memory_transaction_max: 1G
      NEO4J_dbms_usage__report_enabled: "false"
    volumes:
      - neo4j_data:/data
      - ./neo4j/plugins:/plugins        # caches plugin jars
volumes:
  neo4j_data: {}
```

- Do not set `NEO4J_dbms_security_procedures_unrestricted`. The entrypoint adds `apoc.*` and `gds.*` for the requested plugins, and an env value would replace that line [S54]. Check `RETURN gds.version()` and `RETURN apoc.version()` at startup.
- Do not mount `/conf` or an `apoc.conf` file. A `/conf` mount wipes the shipped `neo4j.conf` [S54].
- Keep GDS concurrency at 4 or below and at most 3 models in the catalog [S18].
- Store embeddings as `LIST<FLOAT>` [S6].

**2. Python stack (pin these)**

`langgraph==1.2.24`, `langchain==1.5.2`, `langchain-anthropic==1.7.13`, `langgraph-checkpoint-sqlite==3.1.3`, `neo4j==6.4.1`, `graphdatascience==2.4`, `pydantic==2.14.4`, `sentence-transformers==6.3.0` [S24].

- Use Python 3.11 or later (3.12 is a safe choice); several of these packages require it.
- `anthropic`: 2.14.0 is the latest and is what a fresh install resolves. Its use under `langchain-anthropic` 1.7.13 is UNCONFIRMED [S59]. Smoke-test it; if it fails, pin `anthropic>=1.17,<2`.
- Do not add `graphiti-core`, `neo4j-agent-memory`, `mem0ai`, `langmem`, `langgraph-supervisor` or `langgraph-checkpoint-neo4j`.
- Keep LangGraph thread state in SQLite (`from langgraph.checkpoint.sqlite import SqliteSaver` [S34]). Only shared knowledge and audit go to Neo4j.

**3. Embeddings**

- Local `BAAI/bge-small-en-v1.5`: 384 dimensions, MIT licence, 33.4M parameters, 512-token input [S53]. No extra API key and fits the memory budget.
- Alternative if an API is acceptable: Voyage `voyage-4-lite` (1024 dimensions by default; 256/512/2048 available), the provider Anthropic's docs point to. Keys are issued through MongoDB Atlas [S52].
- Store `embedding_model` on every node. One model per index.

**4. Models**

- Default every agent to `claude-opus-5-5` ($4 / $20 per MTok) [S57].
- A cost split is your decision: workers on `claude-sonnet-5-5` ($2 / $10), bulk dedup judging and summarisation on `claude-haiku-5-5` (from $0.10 / $0.50) [S57].
- Opus 5.5 constraints [S57][S58]:
  - Thinking is always on and the default effort is `medium`. Set `effort` explicitly (`ChatAnthropic(model=..., effort="high")` [S35]).
  - Omit `temperature`, `top_p`, `top_k`.
  - Forced `tool_choice` (`any` / `tool`) returns 400.
- LangChain usage:
  - Use `with_structured_output(Model, method="json_schema")`. The default `function_calling` method does not force the call on Opus 5.5 / Sonnet 5.5 and raises `OutputParserException` when the model skips it [S59].
  - Use `bind_tools(tools, strict=True)` (needs `langchain-anthropic>=1.1.0`) [S35].
  - Check `stop_reason == "refusal"` on responses. Wiring Anthropic's server-side `fallbacks` through `ChatAnthropic` is UNCONFIRMED.

**5. Architecture**

- Containers: `neo4j`, `kg-gateway` (FastAPI + Pydantic + `neo4j` driver over `bolt://`; the only holder of credentials), `agents` (LangGraph), `ml` (forecast tools), `curator` (the same agent code on a schedule).
- Orchestration: supervisor built with `create_agent(model=..., tools=[...], system_prompt=...)`, subagents wrapped as `@tool` functions, references returned through `Command` updates (`from langchain.agents import create_agent`, `from langchain.tools import tool, ToolRuntime, InjectedToolCallId`, `from langgraph.types import Command, interrupt`) [S33][S34]. Only the outer graph gets a checkpointer unless a subagent needs its own history.
- Blackboard task queue for background work: analytics refresh, re-verification, consolidation.
- Optionally run the official `neo4j-mcp` v2.1.2 with `NEO4J_MCP_READ_ONLY=true` for human exploration [S23]. Never give agents its `write-cypher`.

**6. Schema and governance**

- Apply the DDL in 3.6 and seed the registry (NodeType, RelType, Policy, QueryTemplate) with a migration script, `SchemaVersion {version: 1}`.
- Implement the tool set in 5.2 and the seven-step validation pipeline in 5.3.
- Task queue and cache: the three statements in section 4.
- Read-only guard for ad-hoc Cypher:

```python
summary = session.run("EXPLAIN " + cypher, params).consume()
if summary.query_type != "r":
    raise PermissionError("read-only tool")
```

- Start with `Policy` values: 20 knowledge writes per run, 5 tasks spawned per run, spawn depth 2, 3 attempts, 10-minute lease.
- Install the trigger in 5.8 only after the bulk import and after testing it.
- Curator schedule: every 15 minutes reopen stale tasks; hourly dedup and review-queue triage; nightly re-verification, expiry, consolidation, GC, invariant audit and an offline dump (commands in section 8).

**7. Evaluation**

- Instrument Run and ToolCall from day one.
- Build 20 tasks first, then grow to 40 to 60 with deliberate overlap, staleness traps and one poisoning probe.
- Run arms A and B on separate volumes restored from the same dump; add C if time allows.
- Primary outcome: tokens per successful task with judge-scored quality non-inferior.

**8. Startup smoke tests (cover the unconfirmed items)**

- `SEARCH` with an in-index `WHERE` on a `LIST<FLOAT>` vector index with filter properties on CE.
- Fulltext `SEARCH` with a `MATCH ... WHERE` post-filter.
- A duplicate Claim raises `neo4j.exceptions.ConstraintError`.
- `EXPLAIN` reports `query_type == 'r'` for reads and something else for `CREATE`, `CALL apoc.cypher.doIt(...)` and `CALL gds.*.write(...)`.
- The APOC trigger sees `$metaData.writer` set from Python.
- `RETURN gds.version()` and `apoc.version()` succeed, and `SHOW PROCEDURES` lists `apoc.trigger.install`.
- `ChatAnthropic` works with the installed `anthropic` version: one plain call, one `bind_tools(strict=True)` call, one `with_structured_output(method="json_schema")` call on each chosen model.

## Unconfirmed items

- CE behaviour of `SEARCH`, in-index filters, vector filter properties and quantization settings (no edition label on the pages).
- `langchain-anthropic` 1.7.13 running on `anthropic` 2.x; Haiku 5.5 with default structured output; server-side refusal `fallbacks` through LangChain.
- How `EXPLAIN` classifies write-capable procedure calls.
- `$metaData` in APOC triggers when set from the Python driver.
- Whether a property re-read after the `_dummy_` lock idiom can be served from a cache.
- Whether the GDS jar is bundled in the community image or downloaded at first start.
- Release dates of 2026.10.1 and 2026.10.2.
- Compatibility of Graphiti 0.32.1 and neo4j-agent-memory 0.8.0 with Neo4j 2026.10.
- Whether `langchain-neo4j` has moved off the deprecated index procedures (`neo4j-graphrag` is partly migrated [S69]).
- Self-hosted Langfuse footprint; torch/sentence-transformers image size on arm64.
- OWASP's own mitigation text for ASI06 (only the risk list was read).
- Knowledge-graph quality dimensions come from survey summaries, not the papers.
- The dedup thresholds, TTLs and policy quotas are proposed starting values, not sourced figures.

## Sources

- [S1] https://neo4j.com/docs/operations-manual/current/introduction/
- [S2] https://hub.docker.com/_/neo4j/tags (API: https://hub.docker.com/v2/repositories/library/neo4j/tags/2026.10.2-community) and https://hub.docker.com/r/neo4j/neo4j-admin/tags
- [S3] https://neo4j.com/release-notes/database/neo4j-2026-10/
- [S4] https://neo4j.com/docs/cypher-manual/current/schema/constraints/
- [S5] https://neo4j.com/docs/cypher-manual/current/schema/graph-types/
- [S6] https://neo4j.com/docs/cypher-manual/current/indexes/semantic-indexes/vector-indexes/
- [S7] https://neo4j.com/docs/cypher-manual/current/clauses/search/
- [S8] https://neo4j.com/docs/cypher-manual/current/indexes/semantic-indexes/full-text-indexes/
- [S9] https://neo4j.com/docs/operations-manual/current/authentication-authorization/manage-users/
- [S10] https://neo4j.com/docs/operations-manual/current/database-internals/concurrent-data-access/
- [S11] https://neo4j.com/docs/operations-manual/current/configuration/configuration-settings/
- [S12] https://neo4j.com/docs/operations-manual/current/docker/plugins/
- [S13] https://neo4j.com/docs/operations-manual/current/docker/ref-settings/
- [S14] https://neo4j.com/docs/apoc/current/background-operations/triggers/
- [S15] https://neo4j.com/docs/apoc/current/overview/apoc.util/apoc.util.validate/
- [S16] https://neo4j.com/docs/apoc/current/overview/ (per-procedure pages, e.g. `apoc.lock/apoc.lock.nodes/`, `apoc.periodic/apoc.periodic.iterate/`, `apoc.do/apoc.do.when/`, `apoc.create/apoc.create.uuid/`; `apoc.ttl/apoc.ttl.expire/` returns 404)
- [S17] https://github.com/neo4j-contrib/neo4j-apoc-procedures/releases
- [S18] https://neo4j.com/docs/graph-data-science/current/introduction/, https://neo4j.com/docs/graph-data-science/current/installation/System-requirements/ and https://github.com/neo4j/graph-data-science/releases
- [S19] https://neo4j.com/docs/genai/plugin/current/
- [S20] https://neo4j.com/docs/cypher-manual/current/queries/composed-queries/conditional-queries/
- [S22] https://neo4j.com/docs/python-manual/current/transactions/ and https://neo4j.com/docs/api/python-driver/current/api.html
- [S23] https://neo4j.com/docs/mcp/current/tools/ and https://github.com/neo4j/mcp/releases
- [S24] https://pypi.org/pypi/<package>/json for each package named (e.g. https://pypi.org/pypi/langgraph/json)
- [S25] https://github.com/getzep/graphiti (README; `graphiti_core/edges.py`) and https://pypi.org/project/graphiti-core/
- [S26] https://arxiv.org/abs/2501.13956 and https://arxiv.org/html/2501.13956v1
- [S28] https://github.com/neo4j-labs/agent-memory, https://neo4j.com/labs/agent-memory/, https://neo4j.com/labs/agent-memory/explanation/backends
- [S29] https://neo4j.com/blog/agentic-ai/context-graph-ai-agent-memory/ and https://neo4j.com/blog/agentic-ai/context-graph-decision-traces/
- [S30] https://docs.mem0.ai/open-source/graph-memory, https://docs.mem0.ai/open-source/features/graph-memory, https://arxiv.org/abs/2504.19413
- [S31] https://docs.letta.com/guides/agents/multi-agent-shared-memory
- [S32] https://docs.langchain.com/oss/python/langgraph/memory
- [S33] https://docs.langchain.com/oss/python/langchain/multi-agent and https://docs.langchain.com/oss/python/langchain/multi-agent/subagents
- [S34] https://docs.langchain.com/oss/python/langgraph/interrupts
- [S35] https://docs.langchain.com/oss/python/integrations/chat/anthropic
- [S36] https://arxiv.org/abs/2502.12110
- [S37] https://arxiv.org/abs/2506.07398
- [S38] https://arxiv.org/abs/2505.18279
- [S39] https://microsoft.github.io/graphrag/index/default_dataflow/
- [S40] https://arxiv.org/abs/2510.01285 and https://arxiv.org/abs/2507.01701
- [S41] https://www.anthropic.com/engineering/multi-agent-research-system
- [S42] https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
- [S43] https://arxiv.org/abs/2503.13657
- [S44] https://arxiv.org/abs/2503.03704 and https://arxiv.org/abs/2407.12784
- [S45] https://genai.owasp.org/2025/12/09/owasp-top-10-for-agentic-applications-the-benchmark-for-agentic-security-in-the-age-of-autonomous-ai/
- [S46] https://arxiv.org/abs/2403.14720 and https://arxiv.org/abs/2506.08837
- [S47] https://arxiv.org/abs/2506.14852
- [S48] https://arxiv.org/abs/2410.10813
- [S49] https://arxiv.org/abs/2304.03442
- [S50] https://www.w3.org/TR/prov-o/
- [S52] https://platform.claude.com/docs/en/build-with-claude/embeddings
- [S53] https://huggingface.co/BAAI/bge-small-en-v1.5 (API: https://huggingface.co/api/models/BAAI/bge-small-en-v1.5)
- [S54] https://raw.githubusercontent.com/neo4j/docker-neo4j/master/docker-image-src/calver/coredb/docker-entrypoint.sh and https://raw.githubusercontent.com/neo4j/docker-neo4j/master/docker-image-src/calver/coredb/neo4j-plugins.json
- [S55] https://neo4j.github.io/apoc/versions.json, https://graphdatascience.ninja/versions.json, https://neo4j-contrib.github.io/neo4j-apoc-procedures/versions.json
- [S56] https://neo4j.com/docs/operations-manual/current/docker/dump-load/
- [S57] https://platform.claude.com/docs/en/about-claude/models/overview
- [S58] https://platform.claude.com/docs/en/models/opus-5-5/migration-guide
- [S59] https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/anthropic/langchain_anthropic/chat_models.py, `.../libs/partners/anthropic/pyproject.toml`, `.../libs/partners/anthropic/uv.lock`
- [S60] https://neo4j.com/docs/cypher-manual/current/subqueries/subqueries-in-transactions/
- [S61] https://neo4j.com/docs/graph-data-science-client/current/installation/
- [S62] https://neo4j.com/docs/cypher-manual/current/clauses/match/
- [S63] https://raw.githubusercontent.com/neo4j/neo4j/2026.10.2/packaging/standalone/standalone-community/src/main/distribution/text/community/conf/neo4j.conf
- [S64] https://raw.githubusercontent.com/neo4j/mcp/main/internal/tools/cypher/read_cypher_handler.go
- [S69] https://raw.githubusercontent.com/neo4j/neo4j-graphrag-python/main/src/neo4j_graphrag/neo4j_queries.py