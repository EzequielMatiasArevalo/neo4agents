# kg-gateway

The one guarded path through which agents read and write the Knowledge, Ops and Meta layers of the
shared Neo4j graph (contract: `docs/ARCHITECTURE.md` section 5.2; build notes: `docs/build-notes/gateway.md`).
FastAPI + Pydantic + neo4j driver 6.4.1 over `bolt://`, local embeddings with fastembed
(`BAAI/bge-small-en-v1.5`, 384 dimensions, cached in the shared `model_cache` volume).

## Run

```sh
docker compose up -d --build gateway          # 127.0.0.1:8002 -> 8000
curl -s localhost:8002/health                 # {status, neo4j, data_version, schema_version, embed_model, ...}
docker compose exec -T gateway python -m pytest -q tests   # live-stack tests (about 5 s)
```

On startup the service applies the Knowledge/Ops/Meta DDL (constraints, `knowledge_vec`, `knowledge_ft`,
range indexes) and seeds the Meta registry (`NodeType`, `RelType`, `QueryTemplate`, `Policy`,
`SchemaVersion`). Both steps are idempotent; policies are only created, never overwritten.

## API

| Endpoint | Body | Returns |
|---|---|---|
| `GET /health` | | `{status, neo4j, data_version, schema_version, embed_model, embed_ready, tools}` |
| `GET /tools[?role=]` | | `{ok, tools: [{name, kind, description, input_schema, roles}]}` |
| `POST /runs/start` | `{goal, role, agent_id, thread_id?, parent_run_id?, arm?, experiment?, model?}` | `{ok, run_id}` |
| `POST /runs/{run_id}/end` | `{status="completed", tokens_in, tokens_out, cache_read_tokens, summary}` | `{ok, run_id, status, tool_calls, duration_s}` |
| `POST /tools/{name}` | tool arguments | `{ok, result, tool_call_id, cache_hit}` |

Tool calls need the headers `X-Agent-Role`, `X-Agent-Id` and `X-Run-Id`; they must match a running run.
Errors are `{ok: false, error, tool_call_id?}` with 400 (bad request / bad Cypher / unknown schema name),
403 (role or rule), 404 (unknown id), 409 (state conflict), 422 (validation), 429 (quota),
503 (kill switch), 504 (query timeout). Roles: `supervisor`, `analyst`, `recommender`, `forecaster`,
`critic`, `curator`, `human`.

```sh
RUN=$(curl -s -XPOST localhost:8002/runs/start -H 'content-type: application/json' \
  -d '{"goal":"demo","role":"analyst","agent_id":"analyst-1"}' | python3 -c 'import json,sys;print(json.load(sys.stdin)["run_id"])')
curl -s -XPOST localhost:8002/tools/run_template -H 'content-type: application/json' \
  -H 'X-Agent-Role: analyst' -H 'X-Agent-Id: analyst-1' -H "X-Run-Id: $RUN" \
  -d '{"name":"top_product_types","params":{"from_week":"2020-08-03","to_week":"2020-08-31","limit":5}}'
```

## Tools (33)

| Kind | Tools | Roles |
|---|---|---|
| read | `get_schema_digest`, `search_knowledge`, `get_knowledge`, `list_templates`, `run_template`, `search_articles`, `customer_profile`, `kb_stats`, `list_tasks` | all |
| guarded_read | `run_readonly_cypher` | analyst, critic, curator |
| knowledge_write | `record_finding` (analyst, forecaster), `record_insight` (critic, curator), `record_hypothesis` (analyst, recommender), `record_decision` (supervisor, recommender), `record_procedure` (supervisor, critic, curator), `link_evidence`, `mark_used` (all) | per kind |
| review | `review_knowledge` (critic, human), `report_contradiction` (critic), `flag_for_human` (all) | |
| curation | `supersede`, `retract`, `expire_stale`, `quarantine_run`, `reverify_findings`, `gc_ops`, `audit_invariants`, `reopen_stale_tasks` | curator |
| task | `enqueue_task`, `claim_task`, `complete_task`, `fail_task` | all |
| schema | `propose_schema_change` | all |

Query templates (read-only, cached in `AnalysisResult` per template, params and data version):
`data_version_info`, `top_product_types`, `top_departments`, `top_articles`, `sales_trend`, `sales_total`,
`article_details`, `customer_purchase_summary`, `co_purchased_with`, `similar_articles`, `segment_sizes`,
`segment_top_product_types`, `latest_eval_metrics`, `latest_forecast`, `analytics_runs`.
Templates over the Derived layer return no rows until `ml` has written those nodes.

## Layout

```
app/main.py        FastAPI app, lifespan (connect, DDL + registry seed, embedder load), routes
app/runtime.py     run start/end, dispatcher (role check, kill switch, validation, ToolCall audit)
app/registry.py    DDL, NodeType/RelType/Policy definitions, registry loader
app/templates.py   starter QueryTemplates
app/db.py          driver wrapper (metadata + timeouts), JSON conversion that drops vectors
app/text.py        hygiene, hashing, Lucene escaping, claim signature
app/tools/*.py     the tools, one module per kind
tests/             pytest against the live stack (test data is removed at the end of the session)
```
