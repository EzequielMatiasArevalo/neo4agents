# Architecture and build contract

This is the single source of truth for the POC. Every component is built against it.
Background and sources for each choice are in `docs/research/*.md` (fact-checked on 2026-11-27)
and the reasoning is summarised in `docs/DECISIONS.md`.

## 1. Goal

A local Docker Compose proof of concept in which a team of LLM agents shares one Neo4j knowledge
graph that they read, write and maintain themselves, applied to retail recommendation
(next-week purchase prediction) and demand forecasting on the H&M dataset.

Fixed decisions (made with the user): Neo4j **Community**, **LangGraph** orchestration,
**Claude** via the Anthropic API, **H&M Personalized Fashion Recommendations** data.

## 2. Components

| Service | Tech | Port (host, 127.0.0.1 only) | Holds Neo4j credentials | Purpose |
|---|---|---|---|---|
| `neo4j` | `neo4j:2026.10.2-community` + APOC Core + GDS | 7474, 7687 | n/a | The shared knowledge graph |
| `etl` | Python 3.13, DuckDB, neo4j driver (one-shot, profile `etl`) | none | yes | Deterministic load of the Domain layer. Not an agent |
| `ml` | FastAPI, statsforecast, fastembed, neo4j driver | 8001 -> 8000 | yes | ML modules: GDS analytics pipeline, embeddings, recommenders, evaluation, forecasting. Writes the Derived layer |
| `gateway` | FastAPI, Pydantic, fastembed, neo4j driver | 8002 -> 8000 | yes | The one guarded path for agent reads/writes of the Knowledge, Ops and Meta layers |
| `agents` | LangGraph + langchain + langchain-anthropic, FastAPI + CLI | 8003 -> 8000 | **no** | Supervisor and specialist agents. Talks only HTTP to `gateway` and `ml` |
| `neo4j-mcp` | `neo4j/mcp:v2.1.2`, read-only (profile `mcp`, optional) | 8080 | per request | Lets a human explore the graph from any MCP client |

Memory budget (Docker has 8 GB): neo4j 4g (heap 2G, page cache 1G), ml 2g, gateway 768m, agents 768m.

Directory ownership: `neo4j/` + `etl/` + `docker-compose.yml` + `Makefile` + `.env.example` (infra),
`ml/`, `gateway/`, `agents/`. Each service has its own `Dockerfile`, `requirements.txt`, `app/` package
and `tests/`. Base image `python:3.13-slim`. Secrets only in the git-ignored `.env`
(`NEO4J_PASSWORD`, `ANTHROPIC_API_KEY`, `KAGGLE_API_TOKEN`); never `env_file` the whole `.env`
into `neo4j` (every `NEO4J_*` variable becomes a config key).

## 3. Data

- Source: `data/raw/hm/{articles,customers,transactions_train}.csv` (already downloaded; git-ignored;
  licence: non-commercial / academic research, no redistribution).
- Sample: purchases with `t_dat >= 2019-09-07`, customers whose `customer_id` ends in a hex pair
  `< SAMPLE_HEX_MAX` (default `'0d'`, about 5 % of customers, about 0.8M purchase rows). All 105,542 articles are kept.
- Temporal split (aligned with RelBench `rel-hm`, so its baselines are comparable):

  | Split | `t_dat` | Where it lives |
  |---|---|---|
  | train | 2019-09-07 .. 2020-09-07 | Neo4j |
  | val | 2020-09-08 .. 2020-09-14 | `data/holdout/val.parquet` only, until ingested |
  | test | 2020-09-15 .. 2020-09-21 | `data/holdout/test.parquet` only |

- **Leak rule.** The graph only ever contains purchases up to the current `DatasetVersion.max_event_date`.
  Hold-out weeks stay outside Neo4j (Community has one database). Every derived artefact carries `as_of`
  and `run_id`. `etl ingest --through 2020-09-14` appends the validation week and creates a new
  `DatasetVersion`; this is also the "new data arrives, old knowledge goes stale" demo.
- Weekly demand series are aggregated from the **full** transaction file (all customers, from 2018-09-24,
  weeks starting Monday) per `product_type_no`, `department_no`, `index_group_no` and total, and loaded as
  `WeeklySales` nodes only up to `max_event_date`. Later weeks go to `data/holdout/weekly_sales_holdout.parquet`.
- Metric: MAP@12 over customers with at least one purchase in the target week (the Kaggle definition),
  plus recall@12, NDCG@12, hit rate and catalogue coverage. Sanity band: popularity 0.003-0.008,
  own history about 0.009, repurchase + decayed popularity / co-purchase about 0.02; above 0.04 means leakage.

## 4. Graph model

Property names are snake_case. Ids are strings. Every node has exactly one layer label
(`:Domain`, `:Derived`, `:Knowledge`, `:Ops`, `:Meta`) besides its type label.
Community only supports uniqueness constraints, so required fields and types are enforced by the
gateway against the registry in the Meta layer.

### 4.1 Domain layer (written by `etl` only)

- `(:Customer {customer_id, age, club_member_status, fashion_news_frequency, active})`
- `(:Article {article_id, prod_name, detail_desc, text, product_type_name, product_group_name, colour_group_name, graphical_appearance_name, department_name, section_name, index_name, garment_group_name})`
  - `article_id` keeps its leading zero (10-char string). `text` = `prod_name. product_type_name. colour_group_name. detail_desc`.
- `(:Customer)-[:PURCHASED {date, price, channel}]->(:Article)` (H&M has no order id)
- Taxonomy, keyed on numeric/code columns because names collide:
  `(:Article)-[:VARIANT_OF]->(:Product {product_code})`,
  `(:Article)-[:OF_TYPE]->(:ProductType {product_type_no, name})-[:IN_GROUP]->(:ProductGroup {name})`,
  `(:Article)-[:IN_DEPARTMENT]->(:Department {department_no, name})`,
  `(:Department)-[:IN_SECTION]->(:Section {section_no, name})`,
  `(:Department)-[:IN_INDEX]->(:Index {index_code, name})-[:IN_INDEX_GROUP]->(:IndexGroup {index_group_no, name})`,
  `(:Department)-[:IN_GARMENT_GROUP]->(:GarmentGroup {garment_group_no, name})`,
  `(:Article)-[:HAS_COLOUR]->(:Colour {colour_group_code, name})`.
  Do not chain `Section -> Index` or `Product -> ProductType` (not functional in the data).
- `(:ProductType|Department|IndexGroup|Total)-[:HAS_SALES]->(:WeeklySales {key, level, target_id, week_start, units, revenue})`
  with `level` in `product_type | department | index_group | total`; `(:Total {id:'all'})`.
- `(:DatasetVersion {id, loaded_at, max_event_date, sample_hex_max, row_counts_json, is_current})`

### 4.2 Derived layer (written by `ml` only)

- `(:AnalyticsRun:Derived:Evidence {id, algo, params_json, data_version, as_of, started_at, finished_at, status, is_current, compute_ms, summary})`
- `(:Article)-[:SIMILAR_CF {score, run_id, as_of}]->(:Article)` item-item co-purchase (GDS Node Similarity, weighted cosine)
- `(:Article)-[:SIMILAR_EMB {score, run_id, as_of}]->(:Article)` kNN over FastRP embeddings
- `Article.fastrp`, `Customer.fastrp` (`LIST<FLOAT>`, 128) and `Article.text_embedding` (`LIST<FLOAT>`, 384) with `*_model` / `*_run_id`
- `(:Customer)-[:IN_SEGMENT {run_id}]->(:Segment:Derived {id, method, run_id, as_of, size, name, summary})`
- `(:Forecast:Derived:Evidence {key, level, target_id, as_of, freq, horizon, ds, yhat, lo80, hi80, lo95, hi95, model_key, interval_method, backtest_mase, backtest_wape, created_at, valid_until})-[:FORECASTS]->(target)` and `-[:GENERATED_BY]->(:ModelVersion:Derived {key, name, family, library, library_version, params_json, train_cutoff, trained_at})`
- `(:RecSet:Derived {key, customer_id, strategy, as_of, k, created_at})-[:FOR]->(:Customer)`, `-[:ITEM {rank, score, sources}]->(:Article)`
- `(:EvalRun:Derived:Evidence {key, split, cutoff, k, strategy, map, recall, ndcg, hit_rate, coverage, n_users, data_version, created_at})`

### 4.3 Knowledge layer (written by agents, only through `gateway`)

`(:Knowledge:<Kind>)` with `Kind` in `Finding | Insight | Hypothesis | Decision | Procedure`.

Common properties: `id, kind, title, statement (<= 500 chars), content_hash, confidence, confidence_basis
(computed|llm_inferred|human), support_count, contradict_count, status
(proposed|active|disputed|superseded|retracted|expired|quarantined), needs_review, review_reason,
valid_from, valid_to, created_at, expired_at, last_confirmed_at, expires_at, created_by, run_id,
data_version, source_trust (system|agent|human|external), embedding, embedding_model, access_count, last_accessed_at`.
`Finding` adds `verify_template, verify_params_json, observed_value, tolerance` so it can be re-checked.

Relationships: `(k)-[:SUPPORTED_BY]->(:Evidence|:Knowledge)`, `(k)-[:ABOUT]->(:Article|:ProductType|:Department|:IndexGroup|:Segment)`,
`(k)-[:DERIVED_FROM]->(k2)`, `(new)-[:SUPERSEDES {reason, at}]->(old)`, `(k)-[:CONTRADICTS {detected_by, at}]->(k2)`,
`(:Agent)-[:AUTHORED]->(k)`, `(:Run)-[:PRODUCED]->(k)`, `(:Run)-[:USED {at}]->(k)`,
`(:Review:Knowledge {id, verdict, notes, reviewer, at})-[:REVIEWS]->(k)`, `(:Decision)-[:BASED_ON]->(k)`.

Rules: nothing in this layer is ever deleted (supersede / retract / expire / quarantine instead).
`proposed -> active` needs computed evidence, or a critic review, or a human. An author cannot approve
its own non-computed knowledge. No knowledge about individual customers (scope is article, type, department, segment or global).
Retrieval returns `active` items by default.

### 4.4 Ops layer (audit and coordination, written by `gateway`)

- `(:Agent:Ops {id, role, model, active})`
- `(:Run:Ops {id, thread_id, goal, role, arm, experiment, model, started_at, ended_at, status, tokens_in, tokens_out, cache_read_tokens, tool_calls, summary})-[:BY]->(:Agent)`, `(:Run)-[:SPAWNED]->(:Run)`
- `(:ToolCall:Ops:Evidence {id, tool, args_json, started_at, duration_ms, status, rows, cache_hit, error})<-[:HAS_CALL]-(:Run)`
- `(:Task:Ops {id, dedup_key, kind, params_json, priority, status, attempts, created_by, run_id, created_at, result_ref})` and
  `(:Claim:Ops {key, agent_id, run_id, claimed_at, lease_until})-[:OF_TASK]->(:Task)`.
  A claim is atomic because `Claim.key = task_id#attempt` is unique.
- `(:AnalysisResult:Ops:Evidence {cache_key, tool, params_json, data_version, payload_json, summary, rows, compute_ms, created_at, expires_at, hits})` cached result of a query template, keyed by `sha256(tool + params + data_version)`.

### 4.5 Meta layer (schema registry in the graph, seeded by `gateway` at startup)

`(:SchemaVersion {version, applied_at})`, `(:NodeType {name, layer, key, required, optional, writable_by, ttl_days})`,
`(:RelType {name, from_labels, to_labels, writable_by})`,
`(:QueryTemplate {name, version, description, cypher, params_schema_json, read_only})`,
`(:Policy {key, value})` (`writes_enabled`, `max_knowledge_writes_per_run`=20, `max_tasks_per_run`=5, `task_max_attempts`=3, `task_lease_minutes`=10),
`(:SchemaProposal {id, kind, spec_json, rationale, status, proposed_by, run_id})`.

### 4.6 Indexes and constraints

Uniqueness: `Customer.customer_id`, `Article.article_id`, every taxonomy key, `WeeklySales.key`, `DatasetVersion.id`,
`AnalyticsRun.id`, `Segment.id`, `Forecast.key`, `ModelVersion.key`, `RecSet.key`, `EvalRun.key`,
`Knowledge.id`, `Knowledge.content_hash`, `Agent.id`, `Run.id`, `ToolCall.id`, `Task.id`, `Task.dedup_key`, `Claim.key`,
`AnalysisResult.cache_key`, `NodeType.name`, `RelType.name`, `QueryTemplate.name`, `Policy.key`.

Search indexes (vectors stored as `LIST<FLOAT>`, cosine, `vector.quantization.type: 'none'`):
`article_text_vec` (384) on `Article.text_embedding`, `article_fastrp_vec` (128) on `Article.fastrp`,
`knowledge_vec` (384) on `Knowledge.embedding WITH [status, kind]`,
full-text `article_ft` on `[prod_name, detail_desc]`, `knowledge_ft` on `[title, statement]`.
Range index on `PURCHASED.date`, `WeeklySales(level, target_id)`, `Task(status, priority)`, `Knowledge(status, expires_at)`.

Queries use Cypher 25 (`SEARCH` clause for vector and full-text). `db.query.default_language=CYPHER_25`
is set before first start and statements that need it are also prefixed with `CYPHER 25`.

## 5. Service contracts

All bodies are JSON. Errors: `{ "ok": false, "error": "..." }` with a 4xx/5xx status.

### 5.1 `ml` (`http://ml:8000`)

| Endpoint | Body | Effect |
|---|---|---|
| `GET /health` | | `{status, neo4j, data_version, embed_model}` |
| `POST /embed` | `{texts:[str], kind:"query"\|"passage"}` | `{model, dims, vectors}` |
| `POST /embeddings/articles/refresh` | `{only_missing:true}` | Writes `Article.text_embedding`; ensures `article_text_vec` |
| `POST /graph/refresh` | `{steps?:["similarity_cf","fastrp","knn_emb","segments"]}` | GDS pipeline at `as_of = max_event_date`; one `AnalyticsRun` per step; replaces previous outputs; drops projections afterwards |
| `GET /recs/strategies` | | names + descriptions + latest `EvalRun` metrics per strategy |
| `POST /recs` | `{customer_id, k=12, strategy="hybrid", persist=false}` | `{customer_id, strategy, as_of, items:[{article_id, prod_name, product_type_name, score, sources}]}` |
| `POST /eval/run` | `{split:"val"\|"test", strategies?, k=12, max_users?}` | Scores strategies against the hold-out parquet; refuses if the split is already inside the graph or any derived artefact has `as_of` after the cutoff; writes `EvalRun` |
| `GET /series` | `?level=&target_id=` | weekly history from the graph |
| `POST /forecast/refresh` | `{levels?, horizon_weeks=4}` | Fits all series of the levels, rolling-origin backtest, writes `Forecast` + `ModelVersion` |
| `POST /forecast/demand` | `{level, ids, horizon_weeks=4, refresh=false}` | Read-through: returns a current `Forecast` from the graph, computes and stores it if missing |
| `POST /forecast/eval` | `{level}` | Compares stored forecasts with `weekly_sales_holdout.parquet` |

Recommendation strategies (all read the graph with the same Cypher for one customer or a batch):
`popular` (time-decayed popularity, last 4 weeks), `repurchase` (own purchases, recency-weighted),
`item_cf` (`SIMILAR_CF` from the customer's recent articles), `emb_knn` (customer FastRP vs `article_fastrp_vec`),
`content` (text-embedding neighbours of recent articles; cold-start), `hybrid` (weighted reciprocal-rank fusion
of the above, weights tuned on the validation week and stored on a `ModelVersion`).

Forecasting: statsforecast, weekly (`W-MON`), series routed by demand class (smooth: AutoETS/AutoTheta;
intermittent: CrostonSBA/TSB/ADIDA with conformal intervals; `SeasonalNaive`/`HistoricAverage` as benchmark and fallback),
winner per series group by rolling-origin cross-validation (MASE, WAPE), 80/95 % intervals, lower bounds clipped at 0.

### 5.2 `gateway` (`http://gateway:8000`)

- `GET /health`, `GET /tools` (catalog: `name, kind, description, input_schema, roles`).
- `POST /runs/start {goal, role, agent_id, thread_id?, parent_run_id?, arm?, experiment?, model?}` -> `{run_id}`;
  `POST /runs/{run_id}/end {status, tokens_in, tokens_out, cache_read_tokens, summary}`.
- `POST /tools/{name}` with headers `X-Agent-Role`, `X-Agent-Id`, `X-Run-Id` and the tool arguments as body ->
  `{ok, result, tool_call_id, cache_hit}`. Every call is role-checked against the catalog, validated with a
  Pydantic model (`extra="forbid"`), executed with transaction metadata and a timeout, and recorded as a `ToolCall`.

| Kind | Tools | Roles |
|---|---|---|
| Read | `get_schema_digest`, `search_knowledge`, `get_knowledge`, `list_templates`, `run_template`, `search_articles`, `customer_profile`, `kb_stats`, `list_tasks` | all |
| Guarded ad-hoc read | `run_readonly_cypher` | analyst, critic, curator |
| Knowledge writes | `record_finding`, `record_insight`, `record_hypothesis`, `record_decision`, `record_procedure`, `link_evidence`, `mark_used` | per role (section 6) |
| Review | `review_knowledge`, `report_contradiction`, `flag_for_human` | critic (any role may flag) |
| Curation | `supersede`, `retract`, `expire_stale`, `quarantine_run`, `reverify_findings`, `gc_ops`, `audit_invariants`, `reopen_stale_tasks` | curator |
| Tasks | `enqueue_task`, `claim_task`, `complete_task`, `fail_task` | all |
| Schema | `propose_schema_change` | all (proposal only; a human applies it) |

Write pipeline for every knowledge write: (1) Pydantic validation, (2) registry check (role may write this type,
required fields present), (3) referential check (evidence ids and `ABOUT` targets exist; labels come from the registry,
never from model text), (4) policy check (quota per run, kill switch, confidence > 0.8 needs computed evidence),
(5) text hygiene (strip control characters; instruction-like text is kept `proposed` with `needs_review`),
(6) dedup: exact `content_hash` hit reinforces the existing node; cosine >= 0.92 with the same kind and scope reinforces;
otherwise add, (7) one transaction writes the node, provenance edges and the `ToolCall`.

`run_readonly_cypher`: static deny-list (`LOAD CSV`, `IN TRANSACTIONS`, `dbms.`, `apoc.load|export|import|cypher|periodic|trigger|refactor|create|merge`,
`gds.*.write|mutate`, `gds.graph.`, `db.create`), then `EXPLAIN` must report `query_type == 'r'` and no unknown
label/type/property notification, then execution in a read transaction with a 15 s timeout, 200 rows and 20,000 characters max,
embeddings stripped from results.

`search_knowledge`: vector `SEARCH` (in-index filter `status = 'active'`) + full-text `SEARCH`, fused by reciprocal rank,
one-hop expansion to evidence, returns at most 8 items with id, kind, statement, confidence, age and author.
Retrieved text is returned inside a field explicitly marked as data.

### 5.3 `agents` (`http://agents:8000`, CLI `python -m app.cli`)

- `POST /ask {question, thread_id?, arm?}` -> `{answer, run_id, usage, steps}`; `GET /health`.
- CLI: `ask "<question>"`, `demo` (scripted scenario), `curate` (one curator pass), `work` (claim and execute queued tasks),
  `experiment --arm A|B|both` (KB benefit experiment), all printing a compact trace.
- `LLM_MODE=auto|anthropic|mock`. `auto` uses Claude when `ANTHROPIC_API_KEY` is set and otherwise a deterministic scripted
  model, so the whole pipeline (tools, gateway, graph writes) can be exercised without a key.
- Models (env): `SUPERVISOR_MODEL=claude-opus-5-5`, `WORKER_MODEL=claude-sonnet-5-5`, `JUDGE_MODEL=claude-haiku-5-5`.
  No `temperature`/`top_p`/`top_k`; no forced `tool_choice`; structured output via `json_schema`; fixed system prompt and
  tool list per agent (append-only history); prompt caching on the system prompt and tools.

## 6. Agents

Built with `langchain.agents.create_agent`; the supervisor calls the specialists as tools (subagents-as-tools pattern).
Each specialist starts with a fresh context, calls `search_knowledge` before planning, and records what it learned before it returns.

| Agent | Reads | Writes (through tools) | Must not |
|---|---|---|---|
| **Supervisor** | schema digest, knowledge, tasks | `Run`, `Task`, `Decision` (routing/plan), final answer | run Cypher, touch Domain/Derived |
| **Graph analyst** | templates, guarded ad-hoc Cypher, analytics status | triggers `ml /graph/refresh`; `Finding`, `Hypothesis` with evidence; schema/template proposals | change knowledge status |
| **Recommender** | customer profile, `ml /recs`, strategies + `EvalRun`, active insights/procedures | `RecSet` (via ml), `Decision` (strategy choice, `BASED_ON`), `Hypothesis` | write Findings without evidence |
| **Forecaster** | `ml /series`, `ml /forecast/*` | `Forecast` (via ml), `Finding` (trend) backed by the forecast node | self-approve |
| **Critic / explainer** | everything, in a clean context | `Review`, `CONTRADICTS`, `Insight` after verification, user-facing explanation citing evidence ids | mutate Derived |
| **Curator** (background: `cli curate`) | everything | status transitions, expiry, re-verification after a new `DatasetVersion`, quarantine, GC of old `ToolCall`s, invariant audit, task lease recovery | create Findings, write Domain |

Coordination uses two modes: synchronous delegation (supervisor -> specialist tools) and a blackboard
(`Task` nodes any agent can enqueue; idempotent by `dedup_key`; atomic claims with leases; results referenced by node id).

## 7. Measuring whether the shared KB helps

- In-graph telemetry: tokens and tool calls per `Run`, `cache_hit` per `ToolCall`, `USED` edges from runs to knowledge.
- `kb_stats`: cache-hit rate, cross-agent reuse rate, knowledge by status, stale findings, duplicate-work rate.
- `cli experiment`: the same task list (with deliberate overlap and one staleness trap) run in arm **A** (knowledge
  and cache tools disabled) and arm **B** (shared KB on); reports tokens, tool calls, latency and cache hits per task and the
  learning curve of arm B. Full isolation per arm (separate volumes restored from one dump) is described in the docs as the
  rigorous variant.

## 8. Run book

`make up` (neo4j, ml, gateway, agents) -> `make etl` (prepare + load) -> `make analytics`
(article embeddings, GDS pipeline, forecasts) -> `make eval` (validation-week scores) -> `make demo` -> `make curate`
-> `make ingest-val` (new week arrives) -> `make curate` (stale findings are re-verified) -> `make analytics`
(derived layer recomputed at the new cutoff) -> `make eval-test` (test-week scores; `/eval/run` now refuses `val`)
-> `make experiment`.
`make smoke` runs the startup checks for everything the research could not confirm from documentation alone.
