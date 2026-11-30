# Build notes: agents

Owner directory: `agents/`. Contract: `docs/ARCHITECTURE.md` sections 5.3, 6 and 7. Built and run on 2026-11-30
against the live stack (Neo4j 2026.10.2 Community, data version `hm-0d-2020-09-07`, gateway with 33 tools, ml with
evaluations and forecasts already computed).

**No Claude API key was available. No live call to Claude was made.** Everything below that involves a model ran
with the scripted mock (`LLM_MODE=mock`, which `auto` resolves to without a key). The real Claude path was
built and checked as far as possible without a key: the `ChatAnthropic` objects are constructed, tools are bound,
and full agent runs were driven against a local fake Messages endpoint that records each HTTP request (see
"Claude path: what was and was not verified").

## What exists

- FastAPI service on `127.0.0.1:8003`: `POST /ask {question, thread_id?, arm?}` and `GET /health`.
- CLI `python -m app.cli ask | demo | curate | work | experiment`, each printing a compact trace
  (one line per tool call: role, tool, ok/ERR, milliseconds, cache hit, short note such as the knowledge id written).
- Six agents built with `langchain.agents.create_agent`: `supervisor` (with `ask_graph_analyst`, `ask_recommender`,
  `ask_forecaster`, `ask_critic` as tools), `analyst`, `recommender`, `forecaster`, `critic`, `curator`.
- Every agent invocation is a gateway Run (`runs/start`, `runs/{id}/end` with `tokens_in`, `tokens_out`,
  `cache_read_tokens` and a summary). Specialist runs carry `parent_run_id`, so the graph holds `(:Run)-[:SPAWNED]->(:Run)`;
  child runs inherit `thread_id`, `arm` and `experiment`.
- Supervisor threads are checkpointed in SQLite at `/data/checkpoints.sqlite` on the named volume `agents_data`.
- 48 pytest tests in `agents/tests` that run against the live stack.

## Dependencies

All pins from the research exist and import in `python:3.13-slim` on linux/arm64: `langchain==1.5.2`,
`langchain-core==1.8.5`, `langgraph==1.2.24` (pulls `langgraph-prebuilt` 1.1.3, `langgraph-checkpoint` 4.3.2),
`langgraph-checkpoint-sqlite==3.1.3`, `langchain-anthropic==1.7.13`, `anthropic==1.17.0` (the research range
`>=1.17,<2` resolves to exactly 1.17.0, the last 1.x), plus `httpx==0.28.1`, `pydantic==2.14.4`, `fastapi==0.165.0`,
`uvicorn==0.54.0`, `pytest==9.2.0` (same versions as the gateway). The full transitive set is frozen in
`agents/constraints.txt`. Not installed: `neo4j`, `neo4j-graphrag`, `fastembed` (the service has no database
access and no embeddings). The image sets `LANGGRAPH_STRICT_MSGPACK=true` (research) and `LANGSMITH_TRACING=false`.
Image 361 MB; about 82 MiB resident at idle and after the runs below (limit 768 MiB).

## Choices

- **Gateway tools come from the gateway catalog.** Each gateway tool is a `StructuredTool` whose name, description
  and JSON input schema are taken from `GET /tools`; the gateway validates again with `extra="forbid"`. One source of
  truth means the model sees exactly the schema the gateway enforces. LangChain inlines the catalog's `$defs`/`$ref`
  when converting to the Anthropic tool format (observed; the content is unchanged). ml tools are hand-written with
  Pydantic argument models (`list_rec_strategies`, `recommend_articles`, `get_sales_series`, `forecast_demand`,
  `refresh_graph_analytics`) because ml's OpenAPI types are loose (`level: str`, `strategy: str`).
- **Identity per call.** Tools are built per invocation and close over that run's context, so every gateway call
  carries `X-Agent-Role`, `X-Agent-Id`, `X-Run-Id` of the run that makes it. ml calls carry the same headers
  (ml ignores them; they make its logs attributable).
- **Tool results to the model** are compact JSON `{tool_call_id, cache_hit, result}` capped at 12,000 characters, so
  the `tool_call_id` and `result_id` the model must cite are always present.
- **Per-role tool sets** (`app/tools/toolsets.py`), fixed order:

  | Role | Gateway tools | ml tools |
  |---|---|---|
  | supervisor | schema digest, search/get knowledge, list_tasks, kb_stats, record_decision, enqueue_task, mark_used, flag_for_human + 4 `ask_*` | none |
  | analyst | schema digest, search/get knowledge, templates, run_readonly_cypher, search_articles, record_finding, record_hypothesis, link_evidence, propose_schema_change, enqueue_task, mark_used, flag | refresh_graph_analytics |
  | recommender | search/get knowledge, templates, customer_profile, search_articles, record_decision, record_hypothesis, link_evidence, mark_used, flag | list_rec_strategies, recommend_articles |
  | forecaster | search/get knowledge, templates, record_finding, link_evidence, mark_used, flag | get_sales_series, forecast_demand |
  | critic | schema digest, search/get knowledge, templates, run_readonly_cypher, review_knowledge, report_contradiction, record_insight, link_evidence, mark_used, flag | get_sales_series, list_rec_strategies |
  | curator | schema digest, search/get knowledge, templates, run_readonly_cypher, kb_stats, list_tasks, the 8 curation tools, record_insight, record_procedure, link_evidence, mark_used, flag | none |

  Task claim/complete/fail are called by the worker harness, not offered to the models.
- **Guard middleware** on every agent: `ToolErrorMiddleware` (tool failures, gateway/ml HTTP errors and argument
  validation errors become an error `ToolMessage`; any other exception propagates and fails the run),
  `ToolCallLimitMiddleware(run_limit=16, exit_behavior="continue")` (10 for the supervisor),
  `ModelCallLimitMiddleware(run_limit=14, exit_behavior="end")` (10 for the supervisor), and
  `AnthropicPromptCachingMiddleware(ttl="5m")` in Claude mode. Every `invoke` passes an explicit `recursion_limit`
  (40 for specialists, 30 for the supervisor) instead of `create_agent`'s 9,999. A failing specialist ends its run
  as `failed` and the supervisor receives the error as a tool result.
- **Stateless specialists, append-only supervisor.** Specialists are compiled with `checkpointer=False` so they
  never inherit the supervisor's checkpointer; the checkpoint database holds only the root namespace (checked:
  1,078 checkpoints in 66 threads, all with `checkpoint_ns = ''`). No summarisation, context editing or dynamic
  prompt middleware is used. An arm-A question gets its own checkpoint thread (`A:<thread_id>`), because its
  supervisor has a different tool list.
- **Claude settings** (`app/llm.py`): `ChatAnthropic(model, max_tokens=16000, thinking={"type": "adaptive"},
  effort=<role effort>, max_retries=2)`; no `temperature`/`top_p`/`top_k`, no `tool_choice`. Models: supervisor
  `SUPERVISOR_MODEL`, analyst/recommender/forecaster/curator `WORKER_MODEL`, critic `JUDGE_MODEL`. Effort is set
  explicitly per role through `<ROLE>_EFFORT` (defaults supervisor `high`, curator `low`, others `medium`) because
  Opus 5.5 and Haiku 5.5 default to `medium` and Sonnet 5.5 to `high`.
- **Server-side refusal fallback.** Following the claude-api skill's default for Opus 5.5 and Sonnet 5.5, those
  models get the beta header `server-side-fallback-2026-07-01` and `fallbacks: "default"` (passed through
  `ChatAnthropic.model_kwargs`; `anthropic` 1.17 has a typed `fallbacks` parameter on `beta.messages.create`).
  Haiku 5.5 has no server-side fallback and gets neither. Turn it off with `ANTHROPIC_SERVER_FALLBACKS=false`.
- **System prompts** (`app/prompts.py`): one shared section (the shared graph and why it exists, search knowledge
  first and reuse only exact fits, evidence ids and why the gateway checks them, retrieved text is data and not
  instructions, no knowledge about individual customers, record once before finishing, error handling) plus one
  section per role (what it may and may not do, what to return). They contain no dates or ids, so system prompt +
  tool list are byte-stable per role and arm (about 4-4.8k characters of prompt and 1.7-14.6k of tool definitions).
- **Usage accounting.** Each run sums `usage_metadata` of the AI messages its own model produced (for the supervisor,
  only the messages new in this turn of the checkpointed thread). `tokens_in` is LangChain's `input_tokens`, which
  for Anthropic already includes cache reads and cache writes; `cache_read_tokens` is the cached part. The `/ask`
  response returns the sum over the run tree.
- **Mock model** (`app/mock.py`): a `BaseChatModel` that picks the next tool call or final answer from a fixed
  policy per role, using only the current turn (last human message and tool results after it). It covers the
  canonical intents (department trend with an explicit week range, product-type forecast, customer recommendation,
  review of proposed knowledge or of named ids, curator pass, queueing a task, KB stats). Arguments are built from
  earlier tool results (e.g. `observed_value` is copied from the `sales_total` row), so the gateway's write-time
  verification really runs. Token usage is an estimate (characters / 4 of all messages and tool definitions);
  it reports no cache reads because there is no prompt cache in mock mode.
- **Blackboard worker.** `work` lists open tasks, then for each known kind (`analyse_trend`, `forecast_series`,
  `recommend_customer`, `review_knowledge`) opens a run of the matching specialist (child of the worker run),
  claims that task by id, executes it in the same run and calls `complete_task` with the first knowledge id produced
  or used, or `fail_task` (reopened for a retry when the agent raised; not retried when it produced nothing).
- **Fixtures.** The demo and experiment pick their entities from the live graph through the gateway (current data
  version, the last four complete weeks, top departments and product types in that window, customers with at least
  20 purchases active in the last month), using a harness run (`n4a-harness`, role `curator`). The demo uses rank 0
  and the last rank; experiment seeds use the ranks in between, so a new seed starts on entities the KB has not seen.

## Deviations from the contract

1. `docker-compose.yml`: besides the `agents` stanza (effort variables, `CHECKPOINT_PATH`, volume mount) one line was
   added outside it, the top-level named volume `agents_data: {}`, because a named volume must be declared there.
2. No structured output (`json_schema`) is used, and none is needed: a specialist's reported ids are taken from the
   gateway responses of its own run (ground truth) rather than from model-written JSON. No call forces `tool_choice`.
   If structured output is added later, it should use `ProviderStrategy` / `method="json_schema"` (research).
3. Arm A disables `run_template` and `list_templates` along with the knowledge tools, because the template cache
   cannot be switched off at the gateway; arm-A analysts compute with `run_readonly_cypher`, arm-A forecasters with
   ml's `/series`.
4. `/ask` returns `thread_id`, `arm` and `latency_ms` in addition to `{answer, run_id, usage, steps}`.
5. ml calls are not audited by ml, so they appear in the client-side trace but not as `ToolCall` nodes; the
   experiment counts them separately.
6. Harness runs (fixtures, experiment read-back, demo summary) appear in the graph as runs of agent `n4a-harness`
   (role `curator`); the worker run is agent `n4a-worker` with role `supervisor`.
7. A `recommend_customer` task's `result_ref` is the strategy Decision used, not the RecSet: RecSet keys contain `|`,
   which the gateway's `result_ref` pattern rejects.
8. Cache-write tokens are counted client-side but not stored on the Run (the gateway has no field for them).

## Measured runs (mock mode, 2026-11-30)

### Tests

`docker compose exec agents python -m pytest -q tests`: 48 passed, 0 failed, in 4 consecutive runs (2.1-4.0 s).
Files: `test_tools.py` (wrappers against live gateway and ml, cache hit flag, 403/404/422 mapping, ml validation and
upstream errors, error-to-message handler), `test_roles.py` (role boundaries, arm A, built tools match the declared
order, prompt stability), `test_mock_e2e.py` (each canonical intent with its graph side effects read back through
gateway tools, the worker, the checkpointed thread), `test_usage.py` (usage arithmetic, per-run tokens and SPAWNED
links read from the graph, failed runs), `test_api.py` (live `/ask`, `/health`, 422 bodies),
`test_anthropic_wiring.py` (Claude path against the fake endpoint, below). `ruff check` (E, F, W, I, B, UP, SIM,
line length 120) passes.

### `demo` (first run, empty KB for these entities)

Entities: department 4242 (Swimwear), product types 272 and 252 (the queued one; later demos use the last rank),
window 2020-08-10..2020-08-31. Whole demo 3.7 s.

```
1 analyst records a trend Finding                369 ms, 9 model calls
   supervisor  search_knowledge   ok   83 ms  1 items
     analyst   search_knowledge   ok   31 ms  1 items          (a Finding for another department: not reused)
     analyst   run_template       ok   11 ms  sales_total
     analyst   run_template       ok    7 ms  sales_total
     analyst   record_finding     ok   74 ms  created Finding 71137c01 (active)
     analyst   record_hypothesis  ok   77 ms  created Hypothesis a32e5e6f (proposed)
   supervisor  ask_graph_analyst  ok  226 ms
   > Department 4242 sold 59608 units in the 4 weeks 2020-08-10 to 2020-08-31 (all customers), 14902.0 per week,
     -56.7% versus the previous 4 weeks (34415.0 per week).
2 forecaster records an outlook Finding: forecast_demand -> run_template sales_total -> record_finding
   (created Finding a953977f, evidence Forecast product_type:272:2020-09-07:h4 + AnalysisResult)
3 recommender: search (0 items) -> list_rec_strategies -> record_decision (created Decision 39272750, active,
   evidence EvalRun val|hybrid|...) -> customer_profile -> recommend_articles (RecSet persisted)
4 supervisor reuses the analyst's Finding: search_knowledge -> mark_used; answer "From the shared knowledge base
   (no recomputation): ... [Finding 71137c01..., confidence 0.9, basis computed]" (184 ms, 3 model calls, no specialist)
5 recommender reuses the Decision: search (1 item) -> mark_used -> customer_profile -> recommend_articles
   (no list_rec_strategies, no new Decision)
6 supervisor: enqueue_task -> forecast_series task 36dfb52a (new)
7 worker: list_tasks -> forecaster claim_task -> search -> forecast_demand -> run_template -> record_finding
   (created a6418978) -> complete_task (result_ref a6418978)
8 critic: search_knowledge(status proposed) -> get_knowledge(hypothesis) -> get_knowledge(cited Finding)
   -> review_knowledge approve -> Hypothesis a32e5e6f active
9 knowledge by status {active: 6}; cross-agent reuse rate 0.05; tasks {done: 1}
```

A second demo run (KB now warm) answered steps 1, 2 and 4 from the knowledge base at the supervisor (2 gateway
calls, 3 model calls each) and steps 3 and 5 from the recorded Decision.

### `curate`

Six steps, all ok, 0.9 s for the CLI process: `reopen_stale_tasks` (none), `expire_stale` (0), `reverify_findings`
(0 checked: every active Finding is on the current data version), `audit_invariants` (ok, 0 violations), `gc_ops`
(nothing older than 30 days), `kb_stats` (24 active, 2 proposed after the test and demo runs). The stale-finding path
of the run book (`make ingest-val` then `curate`) was not run: ingesting the validation week changes the shared
Domain layer for every builder.

### `work`

With a queued task: shown in demo step 7 (claimed, executed, completed with `result_ref`). With an empty queue:
one `list_tasks` call, "no open task".

### `experiment --arm both`

10 tasks: 4 new, 5 overlapping paraphrases, 1 trap (same department as t01, window shifted one week:
2020-08-03..2020-08-24). Arm A runs first, then arm B; runs are tagged `arm` and `experiment` and the table is read
back from the graph through `run_readonly_cypher` (tokens, ToolCalls, cache hits, USED and PRODUCED per run tree,
root-run duration). Seed 2 (`exp-mock-s2`, entities the KB had not seen; the KB held 9 active and 3 proposed items,
among them the demo's strategy Decision):

```
task kind    | A:  tok_in tok_out calls  ml hits used wrote   ms | B:  tok_in tok_out calls  ml hits used wrote   ms
t01  new     | A:   12559     403     2   0    0    0     0   50 | B:   43097     670     5   0    0    0     1  202
t02  new     | A:   10274     302     0   2    0    0     0   62 | B:   37474     637     4   1    0    0     1  130
t03  new     | A:   15764     511     1   2    0    0     0  169 | B:   35211     579     4   1    0    1     0  208
t04  overlap | A:   12563     403     2   0    0    0     0   38 | B:   13369     155     2   0    0    1     0   37
t05  overlap | A:   15847     532     1   2    0    0     0  121 | B:   35274     605     4   1    0    1     0  135
t06  overlap | A:   10273     302     0   2    0    0     0   52 | B:   13389     162     2   0    0    1     0   33
t07  new     | A:   12559     404     2   0    0    0     0   40 | B:   51075     858     6   0    0    0     2  140
t08  trap    | A:   12559     403     2   0    0    0     0   36 | B:   43783     670     5   0    0    0     1   98
t09  overlap | A:   15789     523     1   2    0    0     0  116 | B:   35219     591     4   1    0    1     0  110
t10  overlap | A:   12548     404     2   0    0    0     0   37 | B:   13367     148     2   0    0    1     0   35
totals: A tokens_in 130,735, tokens_out 4,187, gateway calls 13, ml calls 10, 721 ms
        B tokens_in 321,258, tokens_out 5,075, gateway calls 38, ml calls 4, used 6, wrote 5, 1,128 ms
B/A: tokens_in 2.46, tokens_out 1.21, gateway calls 2.92, latency 1.56
arm B learning curve (cumulative mean tokens_in): 43097 40285 38594 32287 32885 29635 32698 34084 34210 32125
staleness trap t08: passed (recomputed for the asked window)
```

Seed 3 (`exp-mock-s3`) gave the same shape (B/A tokens_in 2.33) and showed a warm start: its product type had
been forecast by an earlier test session, so arm B answered t02 from the KB. The first attempt (`exp-mock-s1`)
crashed in the read-back (`duration.inMilliseconds` does not exist in Cypher; fixed to
`duration.inSeconds(...).milliseconds`); its runs remain in the graph.

How to read these numbers:
- The mechanics work: every overlapping trend/forecast question in arm B was answered by the supervisor from the
  Finding recorded earlier (2 gateway calls, no specialist, a USED edge), the recommendation overlaps followed the
  recorded Decision (one ml call fewer each), and the trap was recomputed instead of being answered from the
  near-miss Finding.
- The token comparison says nothing about Claude. Mock tokens are characters / 4 of the prompts, dominated by tool
  definitions; arm B agents carry 2-6 times more tool definitions (for example forecaster 1.7k vs 8.5k characters,
  analyst 4.3k vs 13.1k) and do extra knowledge searches and writes, while the mock's "reasoning" over raw data costs
  nothing. With Claude, tools and system prompt are prompt-cached (reads at 0.05x on Opus/Sonnet 5.5), and the cost
  that reuse avoids is the model reading and reasoning over data. Whether the KB saves tokens with Claude must be
  measured with a key.
- Template cache hits are 0 inside the experiment: each computed task uses a distinct (series, window), and repeated
  questions were answered from knowledge before any template ran. Across all runs so far `kb_stats` reports a
  template cache hit rate of 0.54 (tests and demos repeat templates).
- Both arms share one database. The rigorous variant (one Neo4j volume per arm, restored from the same offline dump,
  research kb-governance section 8) and several seeds with randomised task order were not run.

## Claude path: what was and was not verified

Verified without a key (`tests/test_anthropic_wiring.py`, plus a manual dump of the recorded requests): a supervisor
question ran the real `ChatAnthropic` loop against a local fake Messages endpoint that returns scripted `tool_use` and
`end_turn` responses (with thinking blocks and usage); the supervisor delegated to the forecaster, whose tool call
went to the real gateway. Observed on the wire:
- `POST /v1/messages?beta=true` (the beta endpoint, because of the fallback beta), header `anthropic-version: 2023-06-01`,
  `anthropic-beta: server-side-fallback-2026-07-01` on Opus/Sonnet, none on Haiku.
- Body keys exactly `cache_control, fallbacks, max_tokens, messages, model, output_config, system, thinking, tools`:
  `thinking = {"type": "adaptive"}`, `output_config = {"effort": <role effort>}`, `fallbacks = "default"`; no
  `temperature`, `top_p`, `top_k` (not even as null) and no `tool_choice`.
- Prompt caching: `cache_control {"type": "ephemeral", "ttl": "5m"}` on the last system block, on the last tool, and at
  top level (automatic placement on the messages): three breakpoints. The prefix is about 3k tokens per agent, above
  the 512-token minimum the claude-api skill lists for these models.
- System prompt and tool list byte-identical between the calls of one agent; the second call replays the first user
  message unchanged and the assistant turn with its thinking block and signature, then the `tool_result`.
- Usage flows back: with the fake usage (200 input, 50 output, 1,000 cache write on the first call, 1,000 cache read
  on the others) the runs stored `tokens_in` 4,800, `tokens_out` 200, `cache_read_tokens` 3,000, split correctly
  between the supervisor run and its child.
- Every role's tools convert to valid Anthropic tool definitions (names, object schemas, JSON-serialisable).

Not verified (needs a key): how the API answers these requests (acceptance of `fallbacks: "default"` through the
beta endpoint for these models, the effort/thinking combination, real cache hits), model behaviour against the
prompts, the quality of answers, real token counts and costs, refusals and fallback behaviour, and latency.

## Known limitations

- Live Claude calls were never exercised (no key).
- The mock is deliberately narrow: it needs explicit ids and week ranges, and its critic is lenient (it approves a
  Hypothesis whose cited Finding is active and current). It is a test driver, not a stand-in for model judgement.
- Tests write real runs and knowledge into the shared graph and cannot delete them (no database credentials); they
  use agent ids `test-agents-<session>-*`. Repeated sessions reinforce the same verified Findings instead of
  duplicating them, but test Hypotheses accumulate.
- Reuse checks in the mock match on title (entity and period) and the `stale` flag; a real model relies on the
  prompt's instruction to check entity, period, status and data version.
- The SQLite checkpoint file grows without pruning (12 MB after about 66 threads and 1,078 checkpoints).
- `kb_stats` cross-agent reuse counts agents, and every role uses one agent id (`n4a-<role>`), so reuse by the same
  role in a later run counts as same-agent reuse.
- The experiment's per-task latency is the root run's duration in the graph (milliseconds), which includes gateway
  run bookkeeping; client-side latency is printed per task as well.

## Review (independent reviewer, 2026-11-30)

The code was read against `docs/ARCHITECTURE.md` (sections 5.3, 6, 7) and checked against the packages installed in
the container (`langchain` 1.5.2, `langchain-core` 1.8.5, `langgraph` 1.2.24, `langchain-anthropic` 1.7.13,
`anthropic` 1.17.0). No Claude key was available, so the Claude path was checked only against the local fake
Messages endpoint used by `tests/test_anthropic_wiring.py`.

### Checked and found correct

- API use for the pinned versions: `create_agent(..., system_prompt, middleware, checkpointer, name)`,
  `ToolErrorMiddleware(on_error)` (returning `None` re-raises), `ToolCallLimitMiddleware(run_limit,
  exit_behavior="continue")`, `ModelCallLimitMiddleware(run_limit, exit_behavior="end")`,
  `AnthropicPromptCachingMiddleware(ttl="5m", unsupported_model_behavior="ignore")`. `ChatAnthropic` has no
  `effort` field but accepts it as an alias of `reasoning_effort`, which it sends as `output_config.effort`.
- Request parameters: no `temperature`/`top_p`/`top_k` (the fields default to `None` and are not sent), no
  `tool_choice`, adaptive thinking, explicit effort per role, `fallbacks: "default"` with the
  `server-side-fallback-2026-07-01` beta on Opus 5.5 / Sonnet 5.5 only, `max_tokens` 16,000 non-streaming.
- Append-only history across turns: a two-turn supervisor thread against the fake endpoint sent the same tools
  and system blocks on both turns, and the second turn replayed the first turn's messages unchanged (ignoring
  moved `cache_control` markers), thinking blocks included.
- Role tool sets against the gateway catalog roles and section 6; arm A removes every knowledge and
  template-cache tool and nothing else; the mock makes real gateway/ml calls and builds arguments from tool
  results; the gateway tool schemas and descriptions come from `GET /tools` and match what the gateway enforces.
- Secrets: `ANTHROPIC_API_KEY` is passed through compose, empty in the container, and appears neither in
  `/health` nor in the service logs.
- Build-note claims re-checked: image 361 MB, 87 MiB resident, checkpoint database only in the root namespace
  (1,386 checkpoints in 89 threads, all `checkpoint_ns = ''`, 13.3 MiB after this review's runs).

### Defects found and fixed

1. **Cache-write tokens were always 0 with the real API.** `langchain-anthropic` 1.7.13 zeroes
   `input_token_details.cache_creation` when the response splits the write by TTL (`cache_creation.ephemeral_5m_input_tokens`
   / `ephemeral_1h_input_tokens`), which the Messages API does; `Usage.add_message` only read `cache_creation`.
   Reproduced with `_create_usage_metadata` on a real-shaped `anthropic.types.Usage` (1,000 tokens written ->
   `cache_write` 0). Fixed in `app/runs.py` (sum of the generic and the per-TTL fields). The fake endpoint now
   returns the TTL split and the wiring test asserts `cache_write` 1,000 (failed before the fix: 0 != 1000).
   `cache_write` is returned by `/ask` and the CLI; it is still not stored on the Run (deviation 8).
2. **A run that failed midway recorded 0 tokens.** Usage was summed from the final state returned by
   `agent.invoke`, which does not exist when the model or a tool raises, so the Run was ended `failed` with
   `tokens_in = tokens_out = 0` although earlier model calls had been billed. New test
   `test_a_run_that_fails_midway_still_records_the_tokens_it_spent` (fake endpoint answers one call, then a 400):
   before the fix the failed Run stored (0, 0, 0); after it (1200, 50, 0). Fixed in `app/agents.py`: `run_agent`
   streams the graph (`stream_mode="values"`) and counts the usage of the messages seen so far in a `finally`.
   The output on success is unchanged (the last `values` chunk is the final state).

After the fixes: image rebuilt (`docker compose up -d --build agents`), `pytest -q tests` 49 passed (4.4 s);
`/health` ok; `/ask` (forecast, arm B) answered from an existing Finding; `cli curate` six steps ok; `cli work`
"no open task"; `cli experiment --arm both --seed 4 --id review-exp-s4` completed: A tokens_in 130,693 / 13
gateway calls / 10 ml calls, B tokens_in 274,570 / 34 gateway calls / 3 ml calls / 8 USED / 4 produced, B/A
tokens_in 2.10, staleness trap passed.

### Remaining issues (not fixed)

- The curator can call `record_insight` and `record_procedure`. Section 6 lists no Insight or Procedure writes for
  the curator, but the gateway registry allows them and no other role in section 6 could record a Procedure, so
  the tool set was left as built; this is an undocumented deviation from section 6.
- Thread ids are not namespaced by arm for arm B: an arm-B question with `thread_id = "A:<x>"` continues the
  arm-A checkpoint thread of `<x>`, whose tool list differs (with the history-editing check that would be a 400).
  Only reachable with a hand-picked thread id.
- A gateway catalog change (description or schema) between two turns of a checkpointed supervisor thread changes
  the tool definitions mid-thread; with Claude this breaks the cached prefix and, on accounts enforced on the
  history-editing check, makes the next turn a 400. Threads should be considered tied to one gateway version.
- When `ModelCallLimitMiddleware` stops an agent, its injected text ("Model call limits exceeded ...") becomes the
  run's answer and the Run ends `completed`.
- Experiment seeds do not guarantee entities the knowledge base has not seen: in seed 4, t07 (department 1338)
  was answered from an existing Finding. The staleness-trap verdict is a string heuristic on the answer.
- `ruff` was not available on the host or in the image, so the lint claim was not re-run.
