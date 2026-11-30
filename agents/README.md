# agents

Supervisor and specialist agents (LangChain `create_agent` on LangGraph) that share the Neo4j knowledge graph.
Contract: `docs/ARCHITECTURE.md` sections 5.3, 6 and 7. Build notes: `docs/build-notes/agents.md`.

The service holds no Neo4j credentials and no Neo4j driver. Everything goes over HTTP to `gateway`
(knowledge, ops, templates, audited tool calls) and `ml` (recommendations, series, forecasts, analytics).

## Layout

| Module | What it does |
|---|---|
| `app/config.py` | Settings from env: URLs, `LLM_MODE`, model and effort per role, loop limits |
| `app/clients.py` | HTTP clients for gateway and ml; `ToolFailure` carries status, message, `tool_call_id` |
| `app/runs.py` | One gateway Run per agent invocation (`runs/start` ... `runs/end` with token usage), trace |
| `app/tools/` | Gateway tools built from `GET /tools`, typed ml tools, per-role tool sets |
| `app/prompts.py` | One fixed system prompt per role |
| `app/llm.py` | `ChatAnthropic` per role, or the scripted mock |
| `app/mock.py` | Deterministic scripted model that drives real tool calls |
| `app/agents.py` | Agent construction, guard middleware, specialists, supervisor, SQLite checkpointer |
| `app/worker.py` | Claims and executes queued `Task` nodes |
| `app/demo.py`, `app/experiment.py`, `app/fixtures.py` | Scripted demo, KB benefit experiment, entity picking |
| `app/main.py`, `app/cli.py` | FastAPI (`POST /ask`, `GET /health`) and CLI |

Roles and their tools are listed in `app/tools/toolsets.py`; the gateway checks roles again on every call.

## Run

```sh
docker compose up -d --build agents
curl -s localhost:8003/health
curl -s localhost:8003/ask -H 'content-type: application/json' \
     -d '{"question": "Forecast demand for product type 272 for the next four weeks."}'

docker compose exec agents python -m app.cli ask "Recommend articles for customer <64-hex id>"
docker compose exec agents python -m app.cli demo
docker compose exec agents python -m app.cli curate
docker compose exec agents python -m app.cli work --max 5
docker compose exec agents python -m app.cli experiment --arm both --seed 2
```

`POST /ask {question, thread_id?, arm?}` returns `{answer, run_id, thread_id, arm, usage, latency_ms, steps}`.
`arm: "A"` runs without the shared knowledge base and the template cache.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `LLM_MODE` | `auto` | `auto` = Claude when `ANTHROPIC_API_KEY` is set, else mock; `anthropic`; `mock` |
| `SUPERVISOR_MODEL` / `WORKER_MODEL` / `JUDGE_MODEL` | `claude-opus-5-5` / `claude-sonnet-5-5` / `claude-haiku-5-5` | supervisor / analyst, recommender, forecaster, curator / critic |
| `<ROLE>_EFFORT` | supervisor `high`, curator `low`, others `medium` | sent as `output_config.effort` |
| `ANTHROPIC_SERVER_FALLBACKS` | `true` | server-side refusal fallback (`fallbacks: "default"`, beta header) on Opus/Sonnet 5.5 |
| `CHECKPOINT_PATH` | `/data/checkpoints.sqlite` | supervisor threads (volume `agents_data`) |
| `AGENT_ID_PREFIX` | `n4a` | agent ids are `<prefix>-<role>` |

## Tests

Run inside the container against the live stack (gateway, ml, Neo4j):

```sh
docker compose exec agents python -m pytest -q tests
```

Tests use agent ids `test-agents-<session>-*`. The service cannot delete from Neo4j, so the runs and the
(verified) knowledge they write stay in the graph; identical knowledge writes reinforce instead of duplicating.
`tests/test_anthropic_wiring.py` runs the real `ChatAnthropic` path against a local fake Messages endpoint;
no live Claude call is made by the tests.
