# Decision log

Each entry records what was chosen, why, and what was rejected. Sources and version checks are in
`docs/research/` (five reports, each written by a researcher and then re-checked by an independent
fact-checker against primary sources on 2026-11-27). Measured results are in `docs/build-notes/`.

## How the work was done

1. **Scoping questions to the user.** Four decisions were not derivable from the request: LLM provider
   (Claude API), Neo4j edition (Community), orchestration (LangGraph), and whether to go on to build after planning (yes).
2. **Research.** Five parallel research tracks (Neo4j Community capabilities, datasets, agent stack,
   recommendation + forecasting methods, governance of an agent-maintained graph), each followed by a
   sceptical fact-check that corrected 60+ claims (wrong argument orders, deprecated APIs, edition limits).
3. **Contract.** `docs/ARCHITECTURE.md` was written from the research before any code.
4. **Build.** Infra + ETL first, then the ML service and the gateway in parallel against the live graph,
   then the agents, then a fresh-context reviewer per component that had to reproduce and fix defects.
5. **Verification.** End-to-end run of the run book on this machine; results in the README and build notes.

## D1. Dataset: H&M Personalized Fashion Recommendations

- **Why.** It is the only candidate that satisfies every need at once: real calendar dates over two years
  (forecasting, temporal split), product free text plus a multi-level taxonomy (embeddings, a rich graph),
  customer attributes, repeat behaviour, and two independent published baselines (Kaggle MAP@12 leaderboard, RelBench `rel-hm`).
- **Costs.** Competition rules had to be accepted in the browser; licence is non-commercial / academic research with no redistribution
  (the data stays in the git-ignored `data/` folder); it must be subsampled.
- **Rejected.** Instacart (no calendar dates, so no temporal split or forecasting; original terms conflict with the mirrors' CC0 label),
  Olist (3 % repeat customers), RetailRocket (hashed text, 22k purchases), Amazon reviews (reviews are not purchases),
  Ta Feng (4 months, no text), Online Retail II (no taxonomy; kept as the option if a commercially clean licence is required),
  dunnhumby Complete Journey (best no-click fallback: rich schema, but relative day index and terse product text).
- **Sample.** About 5 % of customers by a deterministic hash-suffix rule, purchases from 2019-09-07, all 105,542 articles.
  Chosen so the graph loads in minutes and GDS fits a 2 GB heap; `SAMPLE_HEX_MAX` scales it up.

## D2. Temporal split and leak control

- Train to 2020-09-07, validation week, test week: the RelBench split, so published numbers are a sanity check.
- Neo4j Community has a single database, so there is no separate evaluation database. The hold-out weeks are kept
  as Parquet outside the graph, every derived artefact carries `as_of`/`run_id`, and the evaluator refuses to score a
  split that is already in the graph. In a shared, agent-readable graph any test-period edge would leak through ad-hoc queries.
- A MAP@12 above 0.04 is treated as a leak signal (the competition's best score was 0.0379).

## D3. Neo4j Community, pinned to `2026.10.2-community`

- **Chosen by the user**; no licence to accept. The design compensates for what Community lacks:

  | Missing in Community | Compensation |
  |---|---|
  | Role-based access control (every DB user is an admin) | Agents have no credentials. One gateway service is the only write path, with role checks per tool |
  | Existence / type / key constraints | Pydantic validation plus a schema registry stored in the graph (`NodeType`, `RelType`) |
  | Multiple databases | Layer labels (`:Domain`, `:Derived`, `:Knowledge`, `:Ops`, `:Meta`); hold-out data outside the graph |
  | Change data capture, query log | Every tool call is recorded as a `ToolCall` node; transactions carry metadata |
  | Online backup | Offline dump with `neo4j-admin` (documented for the per-arm experiment) |
  | Native `VECTOR` properties | Embeddings stored as `LIST<FLOAT>`; vector indexes work on those |

- **Pinned patch tag**, not `latest`: 2026.11 changes the Community store format default and removes the legacy Browser.
- **Features used:** Cypher 25 with the `SEARCH` clause (vector search with in-index filters, full-text search),
  vector and full-text indexes, uniqueness constraints as the concurrency primitive for task claims,
  `CALL {} IN TRANSACTIONS` for batched writes, APOC Core (schema introspection), and Graph Data Science
  (Node Similarity, FastRP, kNN, Leiden / K-Means, personalised PageRank) within the Community limits (4 cores, 3 models, nothing persisted across restarts).
- **Not used:** the GenAI plugin (no Anthropic or local-embedding provider), APOC Extended (no build for 2026.10),
  the `graphdatascience` Python client (2.x is a breaking rewrite and its transport on Community was unconfirmed; plain `CALL gds.*` is used),
  GDS link-prediction pipelines (beta, random split is not a valid recommender evaluation; listed as future work).

## D4. One guarded write path (the gateway) instead of free Cypher or MCP write tools

- Text-to-Cypher writes are the main way an LLM corrupts a shared graph. Agents get **typed, whitelisted tools**
  with fixed parameterised Cypher. The only free-form query tool is read-only and triple-guarded
  (deny-list, `EXPLAIN` must classify the query as read, read transaction with timeout and row caps).
  Driver read mode alone is documented as not being a security boundary.
- The official Neo4j MCP server is included only as an optional read-only profile for humans. Its `write-cypher`
  tool is never exposed to agents. The Labs MCP servers and `langchain-mcp-adapters` (archived) were rejected.

## D5. Layered graph: Domain, Derived, Knowledge, Ops, Meta

- **Domain** is written only by deterministic ETL. **Derived** (similarities, embeddings, segments, forecasts,
  recommendation sets, evaluation runs) only by the ML service. **Knowledge** (findings, insights, hypotheses,
  decisions, procedures) only by agents through the gateway. **Ops** is the audit trail and the task blackboard. **Meta** is the schema registry.
- Knowledge is **append-only and bi-temporal** (superseded / retracted / expired / quarantined, never deleted),
  carries provenance to evidence nodes, and is promoted from `proposed` to `active` only with computed evidence or an independent review.
  This is the defence against memory poisoning, stale facts and confidence inflation, and allows bulk quarantine of everything a bad run wrote.
- Rejected ready-made memory layers: Graphiti (needs an OpenAI/Voyage embedder, heavy per-episode LLM cost, built for conversational text),
  `neo4j-agent-memory` (Labs beta), `mcp-neo4j-memory` (no embeddings or temporal model), LangMem (stale, pulls OpenAI),
  a LangGraph `Store` on Neo4j (does not exist). A purpose-built knowledge subgraph gives provenance, governance and evaluation hooks that those lack.

## D6. Agent stack: LangGraph + `create_agent`, supervisor with subagents as tools

- **Chosen by the user:** LangGraph. Within it, `langchain.agents.create_agent` is the current API
  (`create_react_agent` is deprecated; `langgraph-supervisor` is archived), and "subagents as tools" is the documented supervisor pattern.
- Two coordination modes: synchronous delegation for interactive questions, and a **blackboard** of `Task` nodes in the graph for
  background work (idempotent enqueue by `dedup_key`, atomic claims through a uniqueness constraint, leases recovered by the curator).
- Thread checkpoints stay in SQLite; only shared knowledge and audit data go to Neo4j, so the schema the agents see is not polluted by checkpoint nodes.
- Claude specifics that shaped the code: no `temperature`/`top_p`/`top_k`, no forced `tool_choice`, structured output via `json_schema`,
  append-only history with a fixed system prompt and tool list per agent, prompt caching. `anthropic` is pinned `<2` because `langchain-anthropic` documents support for 0.x/1.x only.
- Model tiering is by environment variable (`claude-opus-5-5` supervisor, `claude-sonnet-5-5` workers, `claude-haiku-5-5` judge) so cost is a configuration choice.
- A deterministic **mock LLM mode** drives real tool calls, so the whole path can be run and tested without an API key.

## D7. Embeddings: local `BAAI/bge-small-en-v1.5` (384 dims) through fastembed

- Anthropic has no embeddings endpoint. A local ONNX model needs no second API key, no PyTorch, and fits the memory budget.
  Voyage (`voyage-4-lite`) is the documented upgrade path. Text embeddings cover product and knowledge semantics;
  collaborative signal comes from graph structure (FastRP), not from text.

## D8. Recommenders: strong simple baselines first, graph candidates, rank fusion

- The next-basket literature is consistent that frequency/recency baselines beat most deep models, and the H&M winners used
  "many retrieval strategies + a GBDT". So the POC implements cheap, explainable candidate sources (recent popularity, repurchase,
  item-item co-purchase via GDS Node Similarity, FastRP + kNN, text-content neighbours) and fuses them by weighted reciprocal rank,
  with weights tuned on the validation week only.
- Scores from different indexes are not comparable, so fusion is by rank, not raw score.
- Future work: a LightGBM re-ranker over the candidate union, TIFU-KNN, personalised PageRank on demand.

## D9. Forecasting module: statsforecast, weekly, routed by demand class

- statsforecast is fast on CPU arm64, small to install, has the intermittent-demand family (Croston, TSB, ADIDA) and prediction intervals
  (native or conformal). Series are aggregated from the **full** population (not the sample) at product-type, department, index-group and total level.
- Rejected: neuralforecast and Darts (heavy), Prophet (slow per-series fits, weak on intermittent series), foundation models
  (recent evidence shows no advantage on intermittent demand; TimesFM 3.0 weights are non-commercial).
- Forecasts are stored in the graph as `Forecast` nodes with model version, horizon, intervals, backtest error and validity,
  so any agent can reuse a forecast instead of recomputing it (read-through cache).
- Future work: hierarchical reconciliation, a global LightGBM model.

## D10. ML as a service, results written back into the graph

- Python ML lives in one FastAPI service; GDS runs inside Neo4j; agents call both through tools. Every result is written back with
  `model_key`, `as_of` and timestamps, which is what turns the graph into shared memory: the recommender reads the forecaster's output
  and the latest evaluation runs to choose a strategy, without re-deriving anything.

## D11. Measuring whether the shared KB helps

- Token and tool-call usage is recorded per `Run`, cache hits per `ToolCall`, and reuse as `USED` edges. `kb_stats` reports
  cache-hit rate, cross-agent reuse and staleness. The `experiment` command runs the same overlapping task list with the KB off (arm A) and on (arm B).
- The rigorous variant (separate Neo4j volumes per arm restored from one dump, three seeds, blind judge, paired statistics) is documented in
  `docs/research/kb-governance.md` section 8 and is the recommended next step once an API key is configured.

## D12. Changes to the contract made during build and review

The builders and the independent reviewers changed or tightened the contract where testing showed a gap.
Details and evidence are in `docs/build-notes/<component>.md`.

- **Findings are verified on write.** `record_finding` must name a query template, its parameters and the cell
  that holds the number; the gateway runs it and rejects the write if the stated `observed_value` differs by more
  than a relative tolerance (default 0.02, capped at 0.1). A Finding therefore always has computed evidence and can
  be re-verified by the curator after new data arrives. This is the main defence against hallucinated numbers.
- **The read-only Cypher tool is stricter than planned.** Smoke tests showed `EXPLAIN` labels `gds.graph.project`,
  GDS `mutate`, `apoc.cypher.run` and `LOAD CSV` as reads, and the gateway review bypassed the first deny-list with
  backticks (`` `gds`.x ``), `CALL` without a space, and `\r`-terminated comments (a real GDS projection was created).
  Now all `gds.*` is blocked, `CALL` is limited to `db.labels` / `db.relationshipTypes` / `db.propertyKeys` /
  `db.schema.*`, write/admin keywords are scanned after blanking strings and comments, one statement per call.
- **Atomic task claims need a lock, not only a constraint.** Under read-committed isolation two claimers
  occasionally both won (about 1 in 140 races). The claim now locks the task node and re-reads it; 40 rounds of
  8 concurrent claimers gave exactly one winner each time.
- **Near-duplicate merge needs matching numbers.** `bge-small` scores "rises" vs "falls" or "Sep" vs "Oct" at
  cosine 0.90-0.91, so the 0.92 threshold alone would merge contradictions. Items merge only if numbers and
  direction/time words also match; otherwise they are stored separately and flagged as a possible contradiction.
- **A `human` role** was added so the "or a human" promotion path exists.
- **Hybrid weights are served only after their label week is in the graph.** The weights are tuned on the
  validation week, so serving them at `as_of` 2020-09-07 would use future labels. Until `ingest-val`, `/recs`
  hybrid uses equal weights. The honest validation figure is the held-out half of the validation users
  (0.0242 tuned vs 0.0215 equal weights), not the in-sample hybrid `EvalRun`.
- **Forecast evaluation scores only weeks that are still out-of-sample**, so it keeps working after an ingest.
- **Arm A of the experiment also loses the query-template cache** (it cannot be switched off at the gateway).

Known weaknesses kept as open issues: no caller authentication on the gateway (any caller can claim any role,
including `human`, and an author can review its own item under a second agent id); "computed evidence" for
promotion accepts any successful read ToolCall, even an unrelated one; neo4j runs at its 4 GiB memory limit with
some swap (heap 2G + page cache 1G + about 0.9 GB non-heap).

## Security notes

- Secrets are only in the git-ignored `.env`. The Kaggle token was shared in chat in plain text and has full account scope: rotate it after the POC.
- All ports bind to `127.0.0.1`. The agents container has no database credentials.
- Dataset text and stored knowledge are treated as data, never as instructions (returned in marked fields, never placed in system prompts).
