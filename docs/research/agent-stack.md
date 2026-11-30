## Corrections

1. **Anthropic SDK pin (build risk).** The report said `langchain-anthropic` "pulls anthropic 2.x" and told you not to add `neo4j-graphrag[anthropic]`. The dependency is uncapped (`anthropic>=0.120.0`), so a resolver does pick 2.14.0, but `langchain_anthropic/_sdk_compat.py` says "`langchain-anthropic` supports `anthropic` 0.x and 1.x" and its lockfile tests 1.1.0. `neo4j-graphrag` locks 1.17.0 and `langchain` locks 0.120.2, so nothing in this stack tests 2.x. Changed to pin `anthropic>=1.17,<2`, which also removes the conflict with `neo4j-graphrag[anthropic]` (`<2.0.0`) and `neo4j-agent-memory[anthropic]` (`<2,>=1.0`). Sources: https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/anthropic/langchain_anthropic/_sdk_compat.py, https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/anthropic/uv.lock, https://raw.githubusercontent.com/neo4j/neo4j-graphrag-python/main/uv.lock
2. **API version and sampling (was UNCONFIRMED, now resolved).** `anthropic` 2.0.0 is the first Python SDK that sends `anthropic-version: 2026-10-21`, where `temperature`/`top_p`/`top_k` return 400 "even at the parameter's default value" — https://platform.claude.com/docs/en/api/migration-2026-10-21. `ChatAnthropic` hard-sets the default header `anthropic-version: 2023-06-01`, so through LangChain the per-model rules apply — https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/anthropic/langchain_anthropic/chat_models.py
3. **Tool errors would crash the run.** The report's tools raise `ToolException` with no handler. The default `ToolNode` handler only converts `ToolInvocationError` and re-raises everything else. Added `ToolErrorMiddleware` (needs `langchain>=1.3.14`). Sources: https://raw.githubusercontent.com/langchain-ai/langgraph/main/libs/prebuilt/langgraph/prebuilt/tool_node.py, https://docs.langchain.com/oss/python/langchain/middleware/built-in
4. **Limit-middleware arguments (was UNCONFIRMED, now confirmed).** `ModelCallLimitMiddleware(thread_limit, run_limit, exit_behavior)` and `ToolCallLimitMiddleware(tool_name, thread_limit, run_limit, exit_behavior)` — same built-in middleware page.
5. **Recursion limit.** `create_agent` compiles with `recursion_limit: 9_999`, not the 10,007 raw-graph default. The report's subagent `.invoke()` calls had no limit; added one — https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/langchain_v1/langchain/agents/factory.py
6. **Driver notifications API.** `ResultSummary.notifications` is deprecated since driver 6.0. The code now uses `summary.gql_status_objects` and `.gql_status` — https://raw.githubusercontent.com/neo4j/neo4j-python-driver/6.x/src/neo4j/_work/summary.py
7. **Vector quantization default (was UNCONFIRMED, now resolved).** `vector.quantization.type` (introduced 2026.06) defaults to `'binary'`; before 2026.08 it was `'scalar'`. `vector.quantization.enabled` is deprecated since 2026.06. The index DDL now sets it explicitly — https://neo4j.com/docs/cypher-manual/current/indexes/semantic-indexes/vector-indexes/
8. **`SEARCH` clause.** The page is tagged "Cypher 25 only", "Introduced in Neo4j 2026.01"; full-text `SEARCH` arrives in 2026.09 — https://neo4j.com/docs/cypher-manual/current/clauses/search/
9. **query.log (was UNCONFIRMED, now resolved).** The `db.logs.query.enabled` description says "This feature is available in the Neo4j Enterprise Edition", so Community has no query log — https://neo4j.com/docs/operations-manual/current/configuration/configuration-settings/
10. **Community limits (were "not re-verified", now confirmed).** Community has a single user database, no block format, slotted runtime only, uniqueness constraints only, no RBAC, and is GPLv3 — https://neo4j.com/docs/operations-manual/current/introduction/
11. **Docker env-var mapping (was "not re-verified", now confirmed).** Prefix `NEO4J_`, `_` becomes `__`, `.` becomes `_` — https://neo4j.com/docs/operations-manual/current/docker/ref-settings/
12. **Cache pricing.** Cache reads are 0.025x on Fable 5.2/5.1, 0.05x on Opus 5.5 / Sonnet 5.5, and 0.1x elsewhere. The write multipliers (1.25x / 2x) are on the pricing page, not the models overview — https://platform.claude.com/docs/en/about-claude/pricing
13. **`langchain-mcp-adapters` is archived**, not only "no longer actively maintained" — https://api.github.com/repos/langchain-ai/langchain-mcp-adapters (`archived: true`).
14. **`.text` versus `.content`.** The subagents page returns `result["messages"][-1].content`; the supervisor tutorial uses `.text` — https://docs.langchain.com/oss/python/langchain/multi-agent/subagents, https://docs.langchain.com/oss/python/langchain/supervisor
15. **`GraphCypherQAChain.allow_dangerous_requests`** defaults to `False`, and the chain refuses to construct unless you set it to `True` — https://raw.githubusercontent.com/langchain-ai/langchain-neo4j/main/libs/neo4j/langchain_neo4j/chains/graph_qa/cypher.py
16. **Structured output wording.** On models without forced tool choice, the default `function_calling` path does not hard-fail. It warns, binds the tool unforced, and raises `OutputParserException` if no tool call comes back (same `chat_models.py`).
17. **Voyage.** `input_type` is not API-mandatory; the docs say "Do not omit `input_type`" for retrieval. The provider is "Voyage AI by MongoDB", and `voyage-4-nano` is not served by the Atlas API — https://platform.claude.com/docs/en/build-with-claude/embeddings
18. **Deleted as unsupported.**
    - The quoted sentence "The embedding model must match the model that built the vector index" had no source; kept as plain guidance.
    - "Mongo" removed from the Store list; the cited page shows only Postgres, Redis and Oracle stores.
    - "5.x LTS line" for driver 5.28.8 had no source.
    - "Released 2026-11-24" for the Neo4j image is Docker Hub `last_updated`, not a confirmed release date.
19. **Added because they would break the build or design.**
    - Opus 5.5 / Sonnet 5.5 / Fable need an append-only history ("prefix check") — https://platform.claude.com/docs/en/models/opus-5-5/migration-guide
    - GDS needs `dbms.security.procedures.unrestricted=gds.*` — https://neo4j.com/docs/graph-data-science/current/installation/neo4j-server/
    - The enhanced schema path needs `apoc.any.*` on the allowlist — https://raw.githubusercontent.com/neo4j/neo4j-graphrag-python/main/src/neo4j_graphrag/schema.py
    - `neo4j/mcp` is GPL-3.0 — https://raw.githubusercontent.com/neo4j/mcp/main/LICENSE.txt
    - The documented prefix order is `CYPHER <option> EXPLAIN ...`; `read_cypher` now handles a leading `CYPHER 25` — https://neo4j.com/docs/cypher-manual/current/planning-and-tuning/query-tuning/
    - The memory write template now ends with `RETURN m.id`.

## Still unconfirmed

- `anthropic` 2.x under `langchain-anthropic` 1.7.13: no upstream lockfile or statement covers it.
- `Neo4jSaver` against `langgraph-checkpoint` 4.3.x: the `langchain-neo4j` lockfile tests 4.1.1 and `langgraph` 1.2.14.
- Server-side `fallbacks` (beta `server-side-fallback-2026-07-01`) through `ChatAnthropic`: there is no such field, and a `model_kwargs` passthrough is untested.
- LangChain history-editing middleware (`SummarizationMiddleware`, `ContextEditingMiddleware`, `dynamic_prompt`) against the Opus 5.5 prefix check: the docs say a failure "might or might not result in a 400 error".
- `MCPAdapter` with `StreamableHttpTransport` against `neo4j/mcp` HTTP mode, end to end.
- In `SEARCH`: whether `LIMIT` accepts a parameter (the docs show literals only) and whether `FOR $vec` works with a `LIST<FLOAT>` parameter (the type is listed as accepted, with no example).
- Whether `db.index.vector.queryNodes` still runs on 2026.10: it is deprecated since 2026.04 and no removal version is stated.
- Whether `EXPLAIN` emits 01N50–01N52 for every unknown label, type or property.
- Recall with binary quantization at 384 dimensions: not measured.
- Graphiti on Neo4j 2026.10 or Community; its failure on opus-5-5 / sonnet-5-5 is inferred from the forced `tool_choice`, not run.
- `neo4j-agent-memory` bolt backend on Community in Docker: the README says only "Neo4j 5.26+ (including 2025.x) or Neo4j AuraDB".
- GDS Community limits on 2026.10 (other workstream).
- The exact release date of Neo4j 2026.10.2.
- None of the code below has been executed.

---

# Agent stack research: LangGraph + Claude + Neo4j (Community) as shared KB and agent memory — state as of 2026-11-27

Versions were re-read on 2026-11-27 from `https://pypi.org/pypi/<pkg>/json`, raw GitHub sources and the Docker Hub tag API.

## 1. Version matrix

| Component | Latest | Uploaded | Notes / source |
|---|---|---|---|
| langgraph | 1.2.24 | 2026-11-20 | py>=3.10; needs langgraph-checkpoint>=4.3.0,<5 and langgraph-prebuilt>=1.1.3,<1.2 — https://pypi.org/pypi/langgraph/json |
| langgraph-prebuilt | 1.1.3 | 2026-11-19 | https://pypi.org/pypi/langgraph-prebuilt/json |
| langgraph-checkpoint | 4.3.2 | 2026-11-14 | needs ormsgpack>=1.12 |
| langgraph-checkpoint-sqlite | 3.1.3 | 2026-10-30 | deps aiosqlite and sqlite-vec (linux-aarch64 wheel exists); ships `langgraph.checkpoint.sqlite` and `langgraph.store.sqlite` — https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint-sqlite |
| langgraph-checkpoint-postgres | 3.2.1 | 2026-11-14 | PostgresSaver + PostgresStore |
| langchain | 1.5.2 | 2026-11-18 | py>=3.11; needs langgraph>=1.2.12,<1.3 and langchain-core>=1.8.0; extra `mcp` = fastmcp>=4.0.11 — https://pypi.org/pypi/langchain/json |
| langchain-core | 1.8.5 | 2026-11-25 | py>=3.11 |
| langchain-anthropic | 1.7.13 | 2026-11-25 | py>=3.11; `anthropic>=0.120.0` with no upper bound; source says it supports anthropic 0.x and 1.x |
| anthropic (SDK) | 2.14.0 | 2026-11-24 | 1.x ended at 1.17.0 (2026-10-20); 2.0.0 on 2026-10-21. 1.x and 2.x use `httpx2`. 2.x sends API version `2026-10-21` and is Apache-2.0; 1.17.0 is MIT. **Pin `>=1.17,<2` for this POC.** — https://pypi.org/pypi/anthropic/json |
| langchain-neo4j | 0.11.0 | 2026-10-09 | py>=3.10,<3.15; needs langchain-classic>=1.0, neo4j-graphrag>=1.12,<2, neo4j>=5.25,<7, langgraph>=1.0.2 |
| neo4j-graphrag | 1.24.0 | 2026-11-10 | py>=3.10,<3.15; needs neo4j>=6.3.1,<7; extra `anthropic` = anthropic>=0.77.0,<2.0.0; no torch in base deps |
| neo4j (Python driver) | 6.4.1 | 2026-10-15 | py>=3.10; 5.28.8 released the same day; optional `neo4j-rust-ext` 6.4.1.0 |
| langchain-mcp-adapters | 0.3.2 | 2026-08-06 | repo **archived**; requires mcp<2.0.0 |
| fastmcp / mcp | 4.2.6 / 2.3.0 | 2026-11-25 / 2026-10-02 | fastmcp needs py>=3.11 |
| neo4j-mcp-server (official PyPI wrapper) | 2.1.2 | 2026-11-23 | Docker `neo4j/mcp:v2.1.2` (amd64 + arm64, about 8 MB); GPL-3.0 — https://hub.docker.com/v2/repositories/neo4j/mcp/tags |
| mcp-neo4j-cypher (Labs) | 0.6.0 | 2026-04-10 | requires fastmcp>=2.10.5,<2.14 |
| mcp-neo4j-memory (Labs) | 0.4.5 | 2026-02-23 | requires fastmcp>=2,<3 |
| graphiti-core | 0.32.1 | 2026-11-24 | py>=3.10; hard deps include `openai` and `posthog` |
| neo4j-agent-memory (Labs) | 0.8.0 | 2026-10-22 | py>=3.11; classifier "Development Status :: 4 - Beta"; extra `anthropic` = anthropic<2,>=1.0 |
| fastembed | 0.9.1 | 2026-10-24 | ONNX runtime, no torch; Apache-2.0 |
| sentence-transformers | 6.3.0 | 2026-11-11 | pulls torch and transformers 5 |
| voyageai / langchain-voyageai | 0.6.0 / 0.4.1 | 2026-11-10 / 2026-08-14 | |
| langgraph-supervisor | 0.0.31 | 2025-11-19 | GitHub repo **archived** |
| langgraph-swarm | 0.1.0 | 2025-12-04 | not archived; no release in about 12 months |
| langmem | 0.0.30 | 2025-10-27 | hard-depends on langchain-openai |
| Neo4j server image | `neo4j:2026.10.2-community` | pushed 2026-11-24 | amd64 + arm64; the docs selector shows "2026.10 (Current)", "5.26 (LTS)"; the unsuffixed tag is also Community — https://hub.docker.com/v2/repositories/library/neo4j/tags, https://neo4j.com/docs/operations-manual/current/docker/introduction/ |

## 2. LangGraph / LangChain agent layer

- **`create_react_agent` is deprecated.** It carries `@deprecated("create_react_agent has been moved to `langchain.agents`. Please update your import to `from langchain.agents import create_agent`.", category=LangGraphDeprecatedSinceV10)` — https://raw.githubusercontent.com/langchain-ai/langgraph/main/libs/prebuilt/langgraph/prebuilt/chat_agent_executor.py
- **Successor:** `from langchain.agents import create_agent`.
  - Signature: `create_agent(model, tools=None, *, system_prompt, middleware=(), response_format, state_schema, context_schema, checkpointer, store, interrupt_before, interrupt_after, debug, name, cache, transformers)`. It returns a `CompiledStateGraph`.
  - It is compiled `.with_config({"recursion_limit": 9_999})` — https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/langchain_v1/langchain/agents/factory.py
  - Model strings use `"provider:model"`, e.g. `"anthropic:claude-sonnet-5"` — https://docs.langchain.com/oss/python/langchain/agents
- **Middleware** exported from `langchain.agents.middleware` includes:
  - `HumanInTheLoopMiddleware`, `ModelCallLimitMiddleware`, `ToolCallLimitMiddleware`, `ToolRetryMiddleware`, `ToolErrorMiddleware`, `ModelRetryMiddleware`, `ModelFallbackMiddleware`, `ModelRefusalMiddleware`, `SummarizationMiddleware`, `ContextEditingMiddleware`, `PIIMiddleware`, `TodoListMiddleware`.
  - Decorators `wrap_tool_call`, `wrap_model_call`, `before_model`, `after_model`, `dynamic_prompt`.
  - Source: https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/langchain_v1/langchain/agents/middleware/__init__.py
- **Middleware arguments** (https://docs.langchain.com/oss/python/langchain/middleware/built-in):
  - `ModelCallLimitMiddleware(thread_limit=, run_limit=, exit_behavior="end")`.
  - `ToolCallLimitMiddleware(tool_name=None, thread_limit=, run_limit=, exit_behavior="continue"|"error"|"end")`; at least one limit is required, and `thread_limit` needs a checkpointer.
  - `ToolErrorMiddleware(on_error, aon_error=None, tools=None)` with `on_error(exc, request) -> str | None`; returning `None` lets the exception propagate. Needs langchain>=1.3.14.
  - `ToolRetryMiddleware(max_retries=3, on_failure="error")`.
  - `ModelRefusalMiddleware()` needs langchain>=1.4.9 and is listed after `ModelFallbackMiddleware(...)`.
- **Tool errors.** Without middleware, an exception raised inside a tool (including `ToolException`) propagates and halts the run. The default `ToolNode` handler only converts `ToolInvocationError` — https://raw.githubusercontent.com/langchain-ai/langgraph/main/libs/prebuilt/langgraph/prebuilt/tool_node.py
- **Multi-agent patterns.** The docs list five: subagents (the main agent calls subagents as tools), handoffs, skills, router, custom workflow — https://docs.langchain.com/oss/python/langchain/multi-agent
  - Supervisor: "The langgraph-supervisor package is no longer actively maintained" (https://docs.langchain.com/oss/python/migrate/langgraph-supervisor). The supervisor is a `create_agent` whose tools are `@tool` wrappers that call `subagent.invoke(...)` and return the last message. The supervisor repo is archived — https://github.com/langchain-ai/langgraph-supervisor-py
  - Handoffs: tools return `Command(goto="sales_agent", update={...}, graph=Command.PARENT)` with a `ToolMessage(tool_call_id=runtime.tool_call_id)`. The page does not mention `langgraph-swarm` — https://docs.langchain.com/oss/python/langchain/multi-agent/handoffs
- **Graph API (unchanged core).**
  - `from langgraph.graph import StateGraph, START, END, MessagesState`; `from langgraph.types import Command, Send`; `from langgraph.runtime import Runtime`.
  - `StateGraph(State, context_schema=Ctx)`; `graph.invoke(input, context={...})`.
  - The raw-graph default recursion limit is 10,007 super-steps since 1.1.4. Override with `LANGGRAPH_DEFAULT_RECURSION_LIMIT` or a top-level `recursion_limit` config key, not under `configurable` — https://docs.langchain.com/oss/python/langgraph/graph-api
- **Tools.**
  - `from langchain.tools import tool, ToolRuntime, ToolException`.
  - `runtime.state`, `runtime.context`, `runtime.store`, `runtime.stream_writer`, `runtime.tool_call_id` and `runtime.config` replace the legacy `InjectedState` / `InjectedStore` / `InjectedToolCallId`.
  - Use snake_case names; the docstring is the description; `@tool("name", description="...")` is supported — https://docs.langchain.com/oss/python/langchain/tools
- **Checkpointers.**
  - `InMemorySaver` (`langgraph.checkpoint.memory`), `SqliteSaver` / `AsyncSqliteSaver` (`langgraph.checkpoint.sqlite[.aio]`), `PostgresSaver`, plus MongoDB, Redis and Oracle savers.
  - Config is `{"configurable": {"thread_id": ...}}` — https://docs.langchain.com/oss/python/langgraph/persistence, https://docs.langchain.com/oss/python/langgraph/add-memory
  - Set `LANGGRAPH_STRICT_MSGPACK=true` — https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-sqlite/README.md
- **Store (long-term memory).**
  - `InMemoryStore(index={"embed": ..., "dims": N})`, `PostgresStore`, Redis and Oracle stores (docs), and `SqliteStore` / `AsyncSqliteStore` (package source `langgraph/store/sqlite/__init__.py`).
  - API: `store.put(namespace_tuple, key, dict)`, `store.get(ns, key)`, `store.search(ns, query=..., filter=..., limit=...)`. Tools use `runtime.store`; pass `store=` to `create_agent` — https://docs.langchain.com/oss/python/langchain/long-term-memory
  - **There is no first-party Neo4j `BaseStore`**: `langgraph-store-neo4j` returns 404 on PyPI.

## 3. Claude via `langchain-anthropic` 1.7.13

- **Current model IDs** ("Every Claude model ID is a pinned snapshot, including the dateless IDs"):
  - `claude-fable-5-2`: $8/$40 per MTok, default effort `high`.
  - `claude-opus-5-5`: $4/$20, default effort `medium`.
  - `claude-sonnet-5-5`: $2/$10, default effort `high`.
  - `claude-haiku-5-5`: $0.10/$0.50 for prompts up to 100K tokens, $0.50/$2.50 above; default effort `medium`.
  - All have 1M context and 128K max output. "If you're unsure which model to use, start with Claude Opus 5.5" — https://platform.claude.com/docs/en/about-claude/models/overview, https://platform.claude.com/docs/en/about-claude/pricing
- **Sampling parameters.**
  - Opus 5.5: "Omit `temperature`, `top_p`, and `top_k`" — https://platform.claude.com/docs/en/models/opus-5-5/migration-guide
  - `ChatAnthropic` raises `ValueError` client-side for non-default values on `claude-fable-5*`, `claude-mythos-5-2` and `claude-sonnet-5-5`. Otherwise it drops `None` values and, on SDK >=1, moves sampling params into `extra_body` (`chat_models.py`, `_sdk_compat.py`).
  - On API version `2026-10-21` (the default in `anthropic` >=2.0.0) the three params return 400 on every model "even at the parameter's default value". `ChatAnthropic` pins the header `anthropic-version: 2023-06-01`.
  - **Never set `temperature=0`**, which most Text2Cypher samples still do.
- **Forced tool choice is gone on the newest models.**
  - `_supports_forced_tool_choice()` returns False for `claude-fable-5-1`, `claude-fable-5-2`, `claude-mythos-5-2`, `claude-opus-5-5`, `claude-sonnet-5-5`. The API error is `tool_choice: type "tool" and "any" are not supported for this model.`
  - `with_structured_output` still defaults to `method="function_calling"`. On these models it degrades to an unforced tool call with a warning and can raise `OutputParserException`.
  - Use `method="json_schema"`, or `response_format=ProviderStrategy(Schema)` (`from langchain.agents.structured_output import ProviderStrategy`) in `create_agent`.
- **Thinking / effort.**
  - `thinking={"type": "adaptive"}`; `reasoning_effort` (constructor alias `effort`) takes `"low"|"medium"|"high"|"xhigh"|"max"`.
  - `ChatAnthropic` rejects `thinking: disabled` on Fable and Sonnet 5.5, and on `claude-opus-5*` at `xhigh`/`max`. `thinking: enabled` + `budget_tokens` is rejected on all of them.
  - The Opus 5.5 default effort is `medium`, so set effort explicitly per role.
- **Append-only history on Opus 5.5 (also Sonnet 5.5 and Fable).**
  - "Keep the conversation append-only (no edits to the `system` prompt, `tools`, or earlier messages mid-conversation) so the thinking blocks pass the prefix check"; a failure "might or might not result in a 400 error" — https://platform.claude.com/docs/en/models/opus-5-5/migration-guide
  - Design consequence: within one `thread_id`, do not use `SummarizationMiddleware`, `ContextEditingMiddleware`, `dynamic_prompt` or a per-turn tool list unless you have tested them.
  - Stateless subagents (a fresh conversation per call) are unaffected.
- **Tool calling.** `bind_tools([...], strict=True)` (>=1.1.0); `extras={"defer_loading": True}`, `extras={"eager_input_streaming": True}`, `extras={"cache_control": ...}` on `@tool`. `max_retries` defaults to 2 — https://docs.langchain.com/oss/python/integrations/chat/anthropic
- **Prompt caching, three levels.**
  - `AnthropicPromptCachingMiddleware(type="ephemeral", ttl="5m"|"1h", min_messages_to_cache=0, unsupported_model_behavior="warn")` from `langchain_anthropic.middleware`. It tags the last system block and the last tool definition and passes `cache_control` to the model — https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/anthropic/langchain_anthropic/middleware/prompt_caching.py
  - Invocation-level `cache_control={"type": "ephemeral"}` (>=1.4.0).
  - Explicit `cache_control` on content blocks.
  - Writes cost 1.25x (5m) or 2x (1h). Reads cost 0.1x of base input on most models, 0.05x on Opus 5.5 / Sonnet 5.5, and 0.025x on Fable 5.2/5.1 (pricing page).
- **Refusals / fallbacks.**
  - `ChatAnthropic` has a `betas` field but no `fallbacks` field.
  - Client-side: `middleware=[ModelFallbackMiddleware("<fallback model>"), ModelRefusalMiddleware()]`.
  - When a conversation moves to a model that cannot read Opus 5.5 thinking blocks, "The API drops those blocks ... and the request succeeds".
- **No embeddings.** "Anthropic does not offer its own embedding model. One embeddings provider ... is Voyage AI by MongoDB" — https://platform.claude.com/docs/en/build-with-claude/embeddings

## 4. Neo4j Python libraries

**Driver 6.4.1** (https://github.com/neo4j/neo4j-python-driver/tree/6.x/src/neo4j)
- `driver.execute_query(query_: LiteralString | Query, parameters_=None, routing_=RoutingControl.WRITE, database_=None, ..., result_transformer_=Result.to_eager_result)`.
- `Query(text, metadata=None, timeout=None)`; `Result.fetch(n)`.
- `ResultSummary.query_type` is one of `'r'`, `'rw'`, `'w'`, `'s'`.
- `ResultSummary.notifications` is deprecated since 6.0. Use `summary.gql_status_objects`, whose items expose `gql_status`, `status_description`, `classification`, `severity`, `position`.
- Read mode is not a security boundary: "Although executing a write query in read mode results in a runtime error, you should not rely on this for access control" and "There is no security guarantee that a write query submitted in read mode will be rejected" — https://neo4j.com/docs/python-manual/current/transactions/
- Timeouts: `Query(text, timeout=...)` or `unit_of_work(timeout=...)`; "Transactions that run longer will be terminated by the server".
- `Query(metadata=...)` is visible in `SHOW TRANSACTIONS YIELD *` (driver docstring).

**langchain-neo4j 0.11.0** exports `Neo4jGraph`, `Neo4jVector`, `GraphCypherQAChain`, `Neo4jChatMessageHistory`, `LLMGraphTransformer` (since 0.10.0), `Neo4jSaver` and `AsyncNeo4jSaver` (since 0.8.0) — https://github.com/langchain-ai/langchain-neo4j/blob/main/CHANGELOG.md
- `Neo4jGraph(url, username, password, token, database, timeout, sanitize=False, refresh_schema=True, *, driver_config, enhanced_schema=False)`. `query()` runs `execute_query(Query(text=query, timeout=self.timeout), ...)` with default WRITE routing and no read-only check. Schema refresh needs `apoc.meta.data`.
- `GraphCypherQAChain.from_llm(llm | cypher_llm + qa_llm, graph, validate_cypher=False, top_k=10, return_direct=False, include_types / exclude_types, allow_dangerous_requests=False)`.
  - It raises unless `allow_dangerous_requests=True`.
  - It executes generated Cypher through `graph.query()`, so it is write-capable; the docstring demands narrowly scoped credentials.
- `Neo4jVector.from_existing_index(embedding, index_name, search_type, keyword_index_name, retrieval_query, ...)`, `from_existing_graph(...)`, `SearchType.HYBRID`.
- `Neo4jSaver.from_conn_string(uri, user, password, database=None)` is a context manager; then call `.setup()`.
  - Labels: `Thread`, `Checkpoint`, `ChannelState`, `PendingWrite`, `Branch`.
  - Relationship types: `HAS_CHECKPOINT`, `PREVIOUS`, `HAS_CHANNEL`, `HAS_WRITE`, `HAS_BRANCH`, `ACTIVE_BRANCH`, `HEAD`, `ON_BRANCH`.
  - It uses only uniqueness constraints (one composite, on `Thread(thread_id, checkpoint_ns)`) and range indexes, which is Community-compatible — https://raw.githubusercontent.com/langchain-ai/langchain-neo4j/main/libs/neo4j/langchain_neo4j/checkpoint/base.py
- Discrepancy: Neo4j's own LangGraph page still shows `from langgraph.checkpoint.neo4j import AsyncNeo4jSaver`, `langchain-mcp-adapters` / `MultiServerMCPClient` and `mcp-neo4j-cypher` — https://neo4j.com/labs/genai-ecosystem/genai-frameworks/langgraph/. The PyPI package `langgraph-checkpoint-neo4j` 0.0.1 is a single-author third-party project. Prefer `from langchain_neo4j import Neo4jSaver`.

**neo4j-graphrag 1.24.0** (first-party; lockfile tests anthropic 1.17.0 and neo4j 6.4.1)
- Retrievers: `VectorRetriever`, `VectorCypherRetriever(driver, index_name, retrieval_query, embedder=None, result_formatter=None, neo4j_database=None)`, `HybridRetriever`, `HybridCypherRetriever`, `Text2CypherRetriever(driver, llm, neo4j_schema=None, examples=None, result_formatter=None, custom_prompt=None, neo4j_database=None)`, `ToolsRetriever`, plus optional Weaviate/Pinecone/Qdrant.
  - `search(query_text=..., top_k=5, ...)`; `retriever.convert_to_tool(name, description, parameter_descriptions)`.
- Since 1.16.0, `Text2CypherRetriever` runs `EXPLAIN` first, refuses anything whose `query_type != "r"` (raising `Text2CypherRetrievalError`), then executes with `routing_=RoutingControl.READ` — https://github.com/neo4j/neo4j-graphrag-python/blob/main/CHANGELOG.md
- LLMs: `AnthropicLLM(model_name, model_params=None, rate_limit_handler=None, base_url=None)`. Since 1.19.0, `supports_structured_output=True`, which "requires a Claude 4.5+ model".
- Embedders: `SentenceTransformerEmbeddings(model="all-MiniLM-L6-v2")`, OpenAI, AzureOpenAI, Ollama, Cohere, MistralAI, VertexAI, `GeminiEmbedder`, Bedrock.
  - There is **no Voyage and no fastembed embedder**. Subclass `Embedder`, implement `embed_query`, and since 1.24 override the `embedding_model_name` property (it defaults to `""`).
- Schema helpers: `get_schema(driver, is_enhanced=False, database=None, timeout=None, sanitize=False, sample=1000)` and `get_structured_schema` use `apoc.meta.data` and `apoc.schema.nodes`. Enhanced mode also uses `apoc.meta.graph`, `apoc.any.property` and `apoc.schema.properties.distinct`. APOC Core is required.
- Index helpers: `create_vector_index(driver, name, label, embedding_property, dimensions, similarity_fn, fail_if_exists=False, neo4j_database=None, filterable_properties=None)`, `create_fulltext_index(driver, name, label, node_properties, ...)`, `upsert_vectors(driver, ids, embedding_property, embeddings, ...)`. The helper has no quantization option.
- KG builder: `SimpleKGPipeline`. Components moved out of `experimental` in 1.19.0; the old imports warn and go away in 2.0.
- On Neo4j 2026+, the vector retrievers "prefix SEARCH queries with `CYPHER 25` and fall back to procedure-based vector search when SEARCH is unsupported or fails".

**Neo4j server facts that constrain the agent design**
- Community has no RBAC: "In Neo4j Community Edition there are no roles, but all users have implied administrator privileges" — https://neo4j.com/docs/operations-manual/current/authentication-authorization/manage-users/. You cannot create a read-only DB user for the Text2Cypher path.
- Community also has one user database, standard/aligned store format only, slotted runtime only, property uniqueness constraints only, vector and full-text indexes, and APOC Core — https://neo4j.com/docs/operations-manual/current/introduction/
- Vector indexes: "available in both Neo4j Enterprise Edition and Community Edition".
  - Community indexes `LIST<INTEGER | FLOAT>` properties; native `VECTOR` properties need block format (Enterprise/Aura).
  - `vector.dimensions` is 1–4096; similarity is `'cosine'` or `'euclidean'`.
  - Other `indexConfig` keys: `vector.quantization.type` (`'none'|'scalar'|'binary'`), `vector.default_search_expansion_factor` (since 2026.07; defaults 1.0 / 1.5 / 3.0 by type), `vector.hnsw.m` (16), `vector.hnsw.ef_construction` (100).
  - "As of Neo4j 2026.01, the preferred way of querying vector indexes is by using the Cypher SEARCH clause"; `db.index.vector.queryNodes` is "Deprecated in Neo4j 2026.04" — https://neo4j.com/docs/cypher-manual/current/indexes/semantic-indexes/vector-indexes/
- `SEARCH` is "Cypher 25 only". The form is `MATCH (n:L) SEARCH n IN (VECTOR INDEX idx FOR <vector> [WHERE ...] LIMIT k) SCORE AS score`. The query vector may be "a literal, a parameter or a property".
- `db.query.default_language` defaults to `CYPHER_5`, so `SEARCH` queries need the `CYPHER 25` prefix.
- Settings (none Enterprise-only) — https://neo4j.com/docs/operations-manual/current/configuration/configuration-settings/:
  - `db.transaction.timeout` (`0s`, dynamic), `db.lock.acquisition.timeout` (`0s`, dynamic).
  - `db.memory.transaction.max` (`0B`, minimum 1 MiB), `dbms.memory.transaction.total.max` (70% of heap).
  - `db.transaction.concurrent.maximum` (1000).
  - `dbms.security.procedures.allowlist` (`*`; an empty value loads nothing; wildcards allowed).
  - `db.logs.query.enabled` is Enterprise-only.

## 5. MCP

- **Official `neo4j/mcp`** (Go, v2.1.2 on 2026-11-23, GPL-3.0).
  - Tools: `get-schema`, `read-cypher` ("enforced via `EXPLAIN` and Neo4j's query-type classification"; misclassified custom procedures "may bypass this check"), `write-cypher` (disabled by `NEO4J_MCP_READ_ONLY=true`), `list-gds-procedures`.
  - APOC is required and is checked at the MCP `initialize` handshake (v2.0.0 changelog) — https://github.com/neo4j/mcp, https://raw.githubusercontent.com/neo4j/mcp/main/CHANGELOG.md
  - STDIO (default): `NEO4J_MCP_URI`, `NEO4J_MCP_USERNAME`, `NEO4J_MCP_PASSWORD`, `NEO4J_MCP_DATABASE` are all required. Since v2.0.0, "NEO4J_MCP_DATABASE no longer defaults to "neo4j"".
  - Common options: `NEO4J_MCP_READ_ONLY` (false), `NEO4J_MCP_TELEMETRY` (**true**), `NEO4J_MCP_SCHEMA_SAMPLE_SIZE` (100), `NEO4J_MCP_TOOLS`, `NEO4J_MCP_REQUEST_TIMEOUT` (3m, max 30m), `NEO4J_MCP_TRANSPORT_MODE` (`stdio`|`http`), `NEO4J_MCP_LOG_LEVEL` (info) — https://neo4j.com/docs/mcp/current/stdio-configuration/
  - HTTP mode: `POST /db/{databaseName}/mcp`.
    - Required headers: `Authorization` (basic or bearer; 401 if missing), `X-Neo4j-MCP-URI` (400 if missing), and `Accept` containing both `application/json` and `text/event-stream`.
    - Optional headers: `X-Neo4j-MCP-ReadOnly`, `X-Neo4j-MCP-Tools`, `X-Neo4j-MCP-Request-Timeout`.
    - The server "refuses to start" if the URI, USERNAME, PASSWORD or DATABASE env vars are set.
    - `NEO4J_MCP_HTTP_HOST` defaults to `127.0.0.1`; `NEO4J_MCP_HTTP_PORT` to 80 (443 with TLS) — https://neo4j.com/docs/mcp/current/http-mode/, https://neo4j.com/docs/mcp/current/http-configuration/
  - The image is `FROM scratch` with `ENTRYPOINT ["/app/neo4j-mcp"]` and `USER 65532:65532`. It has no shell, so no `CMD-SHELL` healthcheck — https://raw.githubusercontent.com/neo4j/mcp/main/Dockerfile
- **Labs `neo4j-contrib/mcp-neo4j`:** "not supported by the Neo4j product team"; last push 2026-09-09.
  - `mcp-neo4j-cypher` 0.6.0: `get_neo4j_schema` (APOC `apoc.meta.schema`), `read_neo4j_cypher` (`NEO4J_READ_TIMEOUT`=30s, `NEO4J_RESPONSE_TOKEN_LIMIT`), `write_neo4j_cypher` (`NEO4J_READ_ONLY=true` disables it), `NEO4J_NAMESPACE`. The write check moved to `EXPLAIN` in 0.6.0.
  - `mcp-neo4j-memory` 0.4.5: tools `read_graph`, `search_nodes`, `find_nodes`, `create_entities`, `create_relations`, `add_observations`, `delete_entities`, `delete_observations`, `delete_relations`. No embeddings and no temporal model.
  - Docker images `mcp/neo4j-cypher:latest` and `mcp/neo4j-memory:latest` were last updated 2026-04-11 — https://github.com/neo4j-contrib/mcp-neo4j
- **LangChain client side:** the `langchain-mcp-adapters` README says "This repository is no longer actively maintained. MCP support has moved into LangChain under the `langchain.mcp` namespace", and the repo is archived — https://github.com/langchain-ai/langchain-mcp-adapters
  - New API (beta, `langchain[mcp]>=1.4.0`, built on FastMCP): `from langchain.mcp import MCPAdapter`; `async with MCPAdapter(target) as adapter: tools = await adapter.list_tools()`.
  - The tools are async, so use `agent.ainvoke`.
  - The target can be an http(s) URL string, a `Path` (stdio), a FastMCP transport such as `fastmcp.client.transports.StreamableHttpTransport(url, headers=...)`, an in-process `FastMCP`, an `{"mcpServers": {...}}` dict, or a prebuilt `fastmcp.Client`.
  - Multi-server tools are auto-prefixed `{server}_{tool}`; interceptors are replaced by `@wrap_tool_call` — https://docs.langchain.com/oss/python/langchain/mcp, https://docs.langchain.com/oss/python/migrate/langchain-mcp-adapters
- **Dependency conflict:** `langchain[mcp]` needs fastmcp>=4.0.11, while `mcp-neo4j-cypher` pins fastmcp<2.14 and `mcp-neo4j-memory` pins <3. Never install the Labs servers in the agent's virtualenv; run MCP servers as separate containers.

## 6. Agent-memory options on Neo4j

| Option | What it is | Fit for this POC |
|---|---|---|
| `Neo4jSaver` (langchain-neo4j) | Thread checkpoints as graph nodes | Optional. Community has one user database, so its five labels share the database and the schema introspection with the domain KG. |
| LangGraph Store | Namespaced key/value plus vector search | No Neo4j backend; use `SqliteStore` / `PostgresStore`, or skip it. |
| Graphiti 0.32.1 | Temporal KG: episodes, entities, facts with validity windows | Skip (reasons below). |
| neo4j-agent-memory 0.8.0 | Labs beta; short-term, long-term (POLE+O) and reasoning memory; MCP server | Skip for v1, revisit later. |
| mcp-neo4j-memory | Simple entity/observation memory over MCP | Skip. |
| langmem 0.0.30 | Store-based memory tools | Skip (stale, pulls langchain-openai). |
| Custom memory subgraph + typed tools | `(:Memory)-[:ABOUT]->(domain node)` with provenance | **Recommended.** |

- **Graphiti details** (https://github.com/getzep/graphiti, https://raw.githubusercontent.com/getzep/graphiti/main/graphiti_core/llm_client/anthropic_client.py):
  - The README requires "Neo4j 5.26".
  - "Graphiti defaults to OpenAI for LLM inference and embedding"; it hard-depends on `openai` and `posthog`.
  - Embedder modules are OpenAI, Azure OpenAI, Gemini and Voyage (default `voyage-3`); the `sentence-transformers` extra feeds the BGE reranker.
  - `AnthropicClient` defaults to `claude-haiku-5-5`, lists haiku-5-5 / sonnet-5 / opus-5 / fable-5, and builds `tool_choice = {'type': 'tool', 'name': ...}`.
  - `SEMAPHORE_LIMIT` defaults to 10.
- **neo4j-agent-memory details** (https://github.com/neo4j-labs/agent-memory):
  - "async-only".
  - `MemorySettings(backend="bolt", neo4j={...}, llm="anthropic/<model>", embedding=...)`; the embedding accepts shorthands such as `"BAAI/bge-small-en-v1.5"`.
  - LangChain integration: `from neo4j_agent_memory.integrations.langchain import Neo4jAgentMemory`.
  - `client.schema.adopt_existing_graph(...)`.
  - MCP server profiles: core (6 tools) and extended (16, the default).

## 7. Embeddings

| Option | Model | Dims | Notes |
|---|---|---|---|
| fastembed 0.9.1 (ONNX) | `BAAI/bge-small-en-v1.5` (library default) | 384 | 0.067 GB, 512 tokens, MIT model licence, MTEB retrieval 51.68; onnxruntime 1.32.0 ships `manylinux_2_28_aarch64` wheels for cp311–cp314 — https://github.com/qdrant/fastembed, https://huggingface.co/BAAI/bge-small-en-v1.5 |
| fastembed | `BAAI/bge-base-en-v1.5` / `snowflake/snowflake-arctic-embed-m` | 768 | 0.21 / 0.43 GB |
| sentence-transformers 6.3.0 | `all-MiniLM-L6-v2` (neo4j-graphrag default) or any HF model | 384+ | Pulls torch |
| Voyage (API) | `voyage-4-lite` / `voyage-4` / `voyage-4-large` | 1024 default (256/512/2048) | Needs `VOYAGE_API_KEY` (a MongoDB Atlas model API key; voyageai>=0.3.7). Use `input_type="document"|"query"` for retrieval. `voyage-4-nano` is open-weight (Apache 2.0), 2048 default, self-hosted only — https://platform.claude.com/docs/en/build-with-claude/embeddings |

- Text embeddings cover product and memory semantics only. Collaborative signals (co-purchase, next basket) should come from graph structure and GDS, which is another workstream.
- Embed queries and documents with the same model and dimension as the index. Store the model name next to the index; in a custom `Embedder`, return it from `embedding_model_name`.
- fastembed exposes `embed()`, `query_embed()` and `passage_embed()`.

## 8. Text2Cypher safety (layered, because Community has no read-only role)

1. **No free-form writes.** All agent writes go through typed tools with fixed, parameterized Cypher templates.
2. **EXPLAIN first.** Accept only `summary.query_type == "r"`. This is what neo4j-graphrag >=1.16, official `read-cypher` and mcp-neo4j-cypher 0.6.0 do. It also catches syntax errors before execution, which you return to the model for bounded self-repair.
3. **READ routing** (`routing_=RoutingControl.READ`) as a second net, not as access control.
4. **Deny-list and procedure allowlist.** EXPLAIN classification can be bypassed by procedures misclassified as read (neo4j/mcp README). Reject `LOAD CSV`, `CALL ... IN TRANSACTIONS`, `dbms.*` and `apoc.load|export|import|cypher|periodic|trigger.*` by regex, and set `dbms.security.procedures.allowlist` so those are never loaded.
5. **Schema grounding.** Inject a compact schema string from `neo4j_graphrag.schema.get_schema()`; exclude infrastructure labels; add 5–10 domain few-shot pairs. Keep the system prompt byte-stable within a thread, for both caching and the Opus 5.5 prefix check.
6. **Planner notifications from EXPLAIN.** Hard-fail on GQLSTATUS `01N50` (UnknownLabelWarning), `01N51` (UnknownRelationshipTypeWarning), `01N52` (UnknownPropertyKeyWarning). Soft-warn on `03N90` (CartesianProduct), `03N91` (UnboundedVariableLengthPattern), `03N92` (ExhaustiveShortestPath) — https://neo4j.com/docs/status-codes/current/notifications/all-notifications/
7. **Timeouts and memory.** Per-query `Query(text, timeout=15)` plus server `db.transaction.timeout`, `db.memory.transaction.max`, `db.lock.acquisition.timeout`.
8. **Result control.** Row cap with `Result.fetch(n)`, never return embedding lists, apply a character cap, always pass literals as `$params`.
9. **Semantic-layer tools first.** Parameterized `recommend_for_customer`, `similar_products`, `customer_history`; free-form `read_cypher` is the fallback.
10. **Loop bounds and audit.** Explicit `recursion_limit` on every `invoke` including subagents, plus `ToolCallLimitMiddleware` / `ModelCallLimitMiddleware`. Community has no query.log, so log every tool call app-side and tag transactions with `Query(metadata={...})`.

## Recommendations for the POC

**Decision for you: model tier.** The default below is `claude-opus-5-5` for every agent, per Anthropic's "start with Claude Opus 5.5" guidance. Workers on `claude-haiku-5-5` ($0.10/$0.50) or everything on `claude-sonnet-5-5` ($2/$10) is far cheaper. It is one env var per role, so cost is your call.

**Runtime:** `python:3.13-slim` (arm64 available). LangChain requires >=3.11 and neo4j-graphrag <3.15.

**Pinned dependency set (`requirements.txt`):**
```
langgraph==1.2.24
langchain==1.5.2
langchain-core==1.8.5
langchain-anthropic==1.7.13
anthropic>=1.17,<2               # langchain-anthropic documents 0.x/1.x support; nothing in the stack locks 2.x
langgraph-checkpoint-sqlite==3.1.3
neo4j==6.4.1
neo4j-graphrag==1.24.0           # retrievers, schema and index helpers; base install has no torch
fastembed==0.9.1
pydantic>=2.11,<3
httpx>=0.28
# optional:
# langchain-neo4j==0.11.0        # Neo4jSaver / Neo4jVector / Neo4jGraph
# fastmcp>=4.0.11,<5             # = langchain[mcp], for langchain.mcp.MCPAdapter (beta)
# voyageai==0.6.0                # hosted embeddings upgrade
```
Transitive: langgraph-prebuilt 1.1.3, langgraph-checkpoint 4.3.2. Lock with `uv pip compile`.

**Architecture choices**
- Agents: `langchain.agents.create_agent`; supervisor = subagents-as-tools; plain `StateGraph` only for deterministic pipelines such as nightly memory consolidation.
- Graph access: in-process `@tool` functions over one shared `neo4j` driver. MCP is optional, behind a compose profile, for external clients.
- Short-term memory: `SqliteSaver` on a volume. Optional `Neo4jSaver` behind `CHECKPOINTER=neo4j`, with its five labels excluded from the schema prompt.
- Long-term shared memory: a `Memory` subgraph in Neo4j, written only through typed tools, with a curator agent that deduplicates and retires entries.
- ML: a separate `ml-api` container (FastAPI). Tools are thin HTTP clients, and results are written back as `(:Forecast)` nodes so other agents can reuse them.
- Embeddings: fastembed `BAAI/bge-small-en-v1.5`, 384 dims, cosine. Swap to a multilingual model if the chosen dataset is not English.
- Keep each thread append-only on Opus 5.5: fixed system prompt and tool list per agent, no summarization or context-editing middleware.

**Neo4j service (compose; env mapping per the Docker reference):**
```yaml
neo4j:
  image: neo4j:2026.10.2-community
  environment:
    NEO4J_AUTH: neo4j/${NEO4J_PASSWORD}            # min 8 chars
    NEO4J_PLUGINS: '["apoc"]'                      # add "graph-data-science" for the GDS workstream
    NEO4J_db_transaction_timeout: 30s
    NEO4J_db_lock_acquisition_timeout: 10s
    NEO4J_db_memory_transaction_max: 512m
    NEO4J_dbms_memory_transaction_total_max: 1g
    NEO4J_dbms_security_procedures_allowlist: apoc.meta.*,apoc.schema.*,apoc.any.*,apoc.coll.*,apoc.map.*,apoc.text.*,apoc.date.*,gds.*
    NEO4J_dbms_security_procedures_unrestricted: gds.*   # only if GDS is installed
  ports: ["127.0.0.1:7474:7474", "127.0.0.1:7687:7687"]
  volumes: ["neo4j_data:/data"]
```

**Cypher: memory subgraph and indexes (Community-safe, LIST<FLOAT> vectors):**
```cypher
CREATE CONSTRAINT memory_id IF NOT EXISTS FOR (m:Memory) REQUIRE m.id IS UNIQUE;
CREATE VECTOR INDEX memory_embedding IF NOT EXISTS FOR (m:Memory) ON m.embedding
OPTIONS { indexConfig: { `vector.dimensions`: 384, `vector.similarity_function`: 'cosine',
                         `vector.quantization.type`: 'scalar' } };
CREATE VECTOR INDEX product_embedding IF NOT EXISTS FOR (p:Product) ON p.embedding
OPTIONS { indexConfig: { `vector.dimensions`: 384, `vector.similarity_function`: 'cosine',
                         `vector.quantization.type`: 'scalar' } };
CREATE FULLTEXT INDEX memory_text IF NOT EXISTS FOR (m:Memory) ON EACH [m.text];

// write template used by the remember() tool
MERGE (a:Agent {name: $agent})
CREATE (m:Memory {id: randomUUID(), kind: $kind, text: $text, embedding: $embedding,
                  confidence: $confidence, status: 'active', run_id: $run_id, created_at: datetime()})
MERGE (a)-[:WROTE]->(m)
WITH m
CALL (m) { UNWIND $customer_ids AS cid MATCH (c:Customer {customer_id: cid}) MERGE (m)-[:ABOUT]->(c) }
CALL (m) { UNWIND $product_ids AS pid MATCH (p:Product {product_id: pid}) MERGE (m)-[:ABOUT]->(p) }
RETURN m.id AS id;

// vector query (SEARCH is Cypher 25 only; keep LIMIT a literal until parameters are tested)
CYPHER 25
MATCH (p:Product)
  SEARCH p IN (VECTOR INDEX product_embedding FOR $vec LIMIT 10) SCORE AS score
RETURN p.product_id AS id, p.name AS name, score;
```
- `'scalar'` is set explicitly so the index does not silently take the 2026.08+ `'binary'` default; `'none'` is also valid for a small catalogue.
- The `CALL (var) { ... }` scope clause is current syntax; the importing-`WITH` form is deprecated.

**Python: guarded graph tools, ML tool, supervisor:**
```python
import json, os, re
import httpx
from fastembed import TextEmbedding
from neo4j import GraphDatabase, Query, RoutingControl
from neo4j.exceptions import Neo4jError
from neo4j_graphrag.embeddings.base import Embedder
from neo4j_graphrag.retrievers import VectorCypherRetriever
from neo4j_graphrag.schema import get_schema
from langchain.agents import create_agent
from langchain.agents.middleware import (ModelCallLimitMiddleware, ToolCallLimitMiddleware,
                                         ToolErrorMiddleware)
from langchain.tools import tool, ToolException
from langchain_anthropic import ChatAnthropic
from langchain_anthropic.middleware import AnthropicPromptCachingMiddleware
from langgraph.checkpoint.sqlite import SqliteSaver

driver = GraphDatabase.driver(os.environ["NEO4J_URI"],
                              auth=(os.environ["NEO4J_USERNAME"], os.environ["NEO4J_PASSWORD"]))
DB = "neo4j"
EMBED_MODEL = "BAAI/bge-small-en-v1.5"

class FastEmbedEmbedder(Embedder):
    def __init__(self, model: str = EMBED_MODEL):
        super().__init__(); self._name = model; self._m = TextEmbedding(model_name=model)
    def embed_query(self, text: str) -> list[float]:
        return list(self._m.embed([text]))[0].tolist()
    @property
    def embedding_model_name(self) -> str:
        return self._name
embedder = FastEmbedEmbedder()

_DENY = re.compile(r"(?is)\b(load\s+csv|in\s+transactions|call\s+dbms\.|"
                   r"call\s+apoc\.(load|export|import|cypher|periodic|trigger))")
_PREFIX = re.compile(r"(?is)^\s*(CYPHER\s+(?:5|25))\s+(.*)$")
_SCHEMA_GQL = {"01N50", "01N51", "01N52"}   # unknown label / rel type / property key

def _explain(query: str) -> str:            # documented order: CYPHER <option> EXPLAIN <query>
    m = _PREFIX.match(query)
    return f"{m.group(1)} EXPLAIN {m.group(2)}" if m else "EXPLAIN " + query

@tool
def get_graph_schema() -> str:
    """Return node labels, relationship types and properties of the retail knowledge graph."""
    return get_schema(driver, database=DB, sample=1000)   # needs apoc.meta.* / apoc.schema.*

@tool
def read_cypher(query: str, params: dict | None = None) -> str:
    """Run ONE read-only Cypher query. Use $params for literals. Max 200 rows returned."""
    if _DENY.search(query):
        raise ToolException("Query uses a forbidden clause or procedure.")
    _, plan, _ = driver.execute_query(Query(_explain(query), timeout=5),
                                      parameters_=params or {}, database_=DB,
                                      routing_=RoutingControl.READ)
    if plan.query_type != "r":
        raise ToolException(f"Only read queries are allowed (got type {plan.query_type!r}).")
    bad = [s.status_description for s in plan.gql_status_objects if s.gql_status in _SCHEMA_GQL]
    if bad:
        raise ToolException("Schema mismatch: " + "; ".join(bad))
    rows = driver.execute_query(Query(query, timeout=15, metadata={"app": "kg-agents"}),
                                parameters_=params or {}, database_=DB,
                                routing_=RoutingControl.READ,
                                result_transformer_=lambda r: r.fetch(200))
    return json.dumps([r.data() for r in rows], default=str)[:20_000]

_products = VectorCypherRetriever(
    driver, index_name="product_embedding", embedder=embedder, neo4j_database=DB,
    retrieval_query="RETURN node.product_id AS id, node.name AS name, score")

@tool
def search_products(text: str, k: int = 10) -> str:
    """Semantic search over products by name or description."""
    return json.dumps([i.content for i in _products.search(query_text=text, top_k=k).items])

@tool
def remember(kind: str, text: str, customer_ids: list[str] | None = None,
             product_ids: list[str] | None = None, confidence: float = 0.7) -> str:
    """Persist a reusable insight to the shared knowledge graph for all agents."""
    recs, _, _ = driver.execute_query(MEMORY_WRITE_CYPHER, database_=DB, parameters_={
        "agent": "recommender", "kind": kind, "text": text,
        "embedding": embedder.embed_query(text), "confidence": confidence,
        "run_id": os.getenv("RUN_ID", "adhoc"),
        "customer_ids": customer_ids or [], "product_ids": product_ids or []})
    return recs[0]["id"]

@tool
def forecast_demand(product_id: str, horizon_days: int = 14) -> dict:
    """Forecast daily demand for a product; returns dates, yhat and intervals."""
    r = httpx.post(f"{os.environ['ML_API_URL']}/forecast",
                   json={"product_id": product_id, "horizon_days": horizon_days}, timeout=60)
    r.raise_for_status(); return r.json()

def _tool_error(exc, request):               # str -> ToolMessage(status="error"); None -> propagate
    if isinstance(exc, (ToolException, Neo4jError, httpx.HTTPError)):
        return f"{request.tool_call['name']} failed: {exc}"
    return None

def guards(tool_calls: int = 12):            # fresh instances per agent
    return [ToolErrorMiddleware(_tool_error),
            ToolCallLimitMiddleware(run_limit=tool_calls),
            ModelCallLimitMiddleware(run_limit=15, exit_behavior="end"),
            AnthropicPromptCachingMiddleware(ttl="5m")]

def llm(role: str) -> ChatAnthropic:         # never pass temperature / top_p / top_k
    extra = {"effort": e} if (e := os.getenv(f"{role}_EFFORT")) else {}
    return ChatAnthropic(model=os.getenv(f"{role}_MODEL", "claude-opus-5-5"),
                         max_tokens=16000, **extra)

analyst = create_agent(llm("ANALYST"), [get_graph_schema, read_cypher, search_products],
                       system_prompt=ANALYST_PROMPT, middleware=guards(), name="graph_analyst")
recommender = create_agent(llm("RECOMMENDER"),
                           [read_cypher, search_products, forecast_demand, remember],
                           system_prompt=RECO_PROMPT, middleware=guards(), name="recommender")
SUB_CFG = {"recursion_limit": 30}            # create_agent's own default is 9,999

@tool("ask_graph_analyst", description="Answer factual questions from the retail knowledge graph.")
def ask_graph_analyst(request: str) -> str:
    out = analyst.invoke({"messages": [{"role": "user", "content": request}]}, SUB_CFG)
    return out["messages"][-1].text

@tool("ask_recommender", description="Produce product recommendations or next-purchase predictions.")
def ask_recommender(request: str) -> str:
    out = recommender.invoke({"messages": [{"role": "user", "content": request}]}, SUB_CFG)
    return out["messages"][-1].text

with SqliteSaver.from_conn_string("/data/checkpoints.sqlite") as cp:
    supervisor = create_agent(llm("SUPERVISOR"), [ask_graph_analyst, ask_recommender],
                              system_prompt=SUPERVISOR_PROMPT, checkpointer=cp,
                              middleware=guards(tool_calls=8))
    supervisor.invoke({"messages": [{"role": "user", "content": "What should customer 42 buy next?"}]},
                      {"configurable": {"thread_id": "demo-1"}, "recursion_limit": 40})
```
- Structured outputs: `llm.with_structured_output(Schema, method="json_schema")`, or `response_format=ProviderStrategy(Schema)` in `create_agent`. Do not rely on the default `function_calling` path on opus-5-5 / sonnet-5-5.
- Refusal handling (optional): prepend `ModelFallbackMiddleware("<fallback model>")` and `ModelRefusalMiddleware()` to the supervisor's middleware. Which fallback model to use is your call.
- `MEMORY_WRITE_CYPHER` and the `*_PROMPT` constants are the template above and your prompts.

**Optional MCP service (compose profile `mcp`):**
```yaml
neo4j-mcp:
  image: neo4j/mcp:v2.1.2
  environment:
    NEO4J_MCP_TRANSPORT_MODE: http
    NEO4J_MCP_HTTP_HOST: 0.0.0.0
    NEO4J_MCP_HTTP_PORT: "8080"
    NEO4J_MCP_READ_ONLY: "true"
    NEO4J_MCP_TELEMETRY: "false"
    # do NOT set NEO4J_MCP_URI / USERNAME / PASSWORD / DATABASE in HTTP mode (startup error)
  ports: ["127.0.0.1:8080:8080"]
```
Client (beta):
```python
from fastmcp.client.transports import StreamableHttpTransport
from langchain.mcp import MCPAdapter
t = StreamableHttpTransport("http://neo4j-mcp:8080/db/neo4j/mcp",
        headers={"Authorization": "Basic <b64 user:pass>", "X-Neo4j-MCP-URI": "bolt://neo4j:7687"})
async with MCPAdapter(t) as adapter:
    tools = await adapter.list_tools()   # async tools: get-schema, read-cypher, list-gds-procedures
```

**Skip for the POC**
- `langgraph.prebuilt.create_react_agent` (deprecated), `langgraph-supervisor` (archived), `langgraph-swarm` (no release since 2025-12).
- `langchain-mcp-adapters` (archived) and the Labs `mcp-neo4j-cypher` / `mcp-neo4j-memory` servers (fastmcp pin conflict, last release April 2026).
- `GraphCypherQAChain` and a nested `Text2CypherRetriever`: the chain is write-capable with no read-only check, and the agent tool loop above replaces both.
- Graphiti: it needs an OpenAI, Azure, Gemini or Voyage embedder, has heavy per-episode LLM cost, and suits conversational text rather than transactional retail data.
- neo4j-agent-memory: Labs beta, async-only; revisit if conversational memory becomes a goal.
- `SimpleKGPipeline`: the Kaggle data is structured, so load it with Cypher/CSV; use the pipeline only if you later ingest reviews or descriptions.
- A LangGraph `Store` on Neo4j (none exists), `langmem`, Voyage (optional upgrade), `Neo4jSaver` as the default checkpointer, and `anthropic` 2.x until `langchain-anthropic` declares support.