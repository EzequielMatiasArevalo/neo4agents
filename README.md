# neo4agents

A local proof of concept of a **shared knowledge graph for a team of LLM agents**, built on Neo4j Community.
The agents answer retail questions about the H&M dataset: what a customer will buy next, how demand will move,
which recommendation strategy works. They do it through a graph that they also maintain themselves. What one
agent computes and verifies becomes a Finding, Decision or Procedure that the other agents can find, reuse,
challenge and re-verify when new data arrives.

Everything runs with Docker Compose on one machine. Without a Claude API key the agents run on a deterministic
scripted model that makes the same real tool calls, so the whole system can be run and tested end to end.

## What is in it

```
User / CLI ──> agents (LangGraph: supervisor + analyst, recommender, forecaster, critic, curator)
                 │  no database credentials
                 ├──> gateway  ── the only agent read/write path: typed tools, validation, provenance, audit
                 └──> ml       ── GDS pipeline, 6 recommenders + evaluation, forecasting, text embeddings
                                    │
                        Neo4j Community + APOC + GDS
                        Domain │ Derived │ Knowledge │ Ops │ Meta   (layers by label)
```

| Service | Port (127.0.0.1) | Role |
|---|---|---|
| `neo4j` | 7474, 7687 | `neo4j:2026.10.2-community`, APOC + GDS, Cypher 25, vector and full-text indexes |
| `etl` | (one-shot) | DuckDB staging of the H&M CSVs, deterministic 5 % customer sample, idempotent load, 43 integrity checks |
| `ml` | 8001 | FastAPI: GDS Node Similarity / FastRP / kNN / K-Means, recommenders and MAP@12 evaluation, statsforecast forecasts, fastembed embeddings. Writes the Derived layer |
| `gateway` | 8002 | FastAPI: 33 role-checked tools, seven-step knowledge write pipeline, guarded read-only Cypher, task blackboard, curator tools, `ToolCall` audit |
| `agents` | 8003 | LangGraph `create_agent` agents, `POST /ask`, CLI `ask / demo / curate / work / experiment` |
| `neo4j-mcp` | 8080 | optional, read-only, for humans (`make mcp`) |

Diagrams (components, one question end to end, knowledge lifecycle, curator and blackboard):
[docs/DIAGRAMS.md](docs/DIAGRAMS.md).

## How the agents use the graph

- **Search before compute.** Every agent starts with `search_knowledge` (vector + full-text `SEARCH` over active
  knowledge) and reuses a stored Finding, Forecast or Decision instead of recomputing it. Reuse is recorded as `USED`.
- **Verified writes only.** Agents never write Cypher. `record_finding` must name the query template and cell that
  back its number; the gateway re-runs it and rejects a wrong number. Every item carries provenance, a data version,
  confidence with its basis, a TTL, and a content hash for deduplication.
- **Append-only, bi-temporal knowledge.** Items move through proposed → active → disputed / superseded / retracted /
  expired / quarantined; nothing is deleted. A critic reviews proposed items; authors cannot review their own.
- **Self-maintenance.** After new data arrives, the curator re-runs every Finding's template, refreshes or supersedes
  it, expires stale items, reopens abandoned tasks, audits invariants and garbage-collects old ops data.
- **Coordination.** Background work goes through `Task` nodes: idempotent enqueue, atomic claim, leases.
- **ML results as shared memory.** Recommendation sets, evaluation runs, forecasts and segments are written back with
  model version and `as_of`, so the recommender chooses its strategy from the latest `EvalRun` and any agent reuses a
  forecast.

## Quick start

Requirements: Docker with about 8 GB of memory for the containers, `make`, `curl`, 5 GB of disk for the data.

```bash
cp .env.example .env
```

Set `NEO4J_PASSWORD` in `.env`, and optionally `ANTHROPIC_API_KEY`. To fetch the data you need a Kaggle token
(`KAGGLE_API_TOKEN`) and must accept the
[H&M competition rules](https://www.kaggle.com/competitions/h-and-m-personalized-fashion-recommendations/rules) once in
the browser. Then download into `data/raw/hm`:

```bash
kaggle competitions download -c h-and-m-personalized-fashion-recommendations -f transactions_train.csv -p data/raw/hm
```

Repeat for `articles.csv` and `customers.csv`, then unzip. The images are not needed.

Then follow the run book (each step is idempotent):

```bash
make up
```

```bash
make etl
```

```bash
make analytics
```

The first `make analytics` embeds all 105,542 articles and takes about 20 minutes on CPU; later runs take about a minute.

```bash
make eval
```

```bash
make demo
```

```bash
make curate
```

```bash
make ingest-val
```

```bash
make curate
```

```bash
make analytics
```

```bash
make eval-test
```

```bash
make experiment
```

Ask a question directly:

```bash
curl -s localhost:8003/ask -H 'content-type: application/json' -d '{"question": "Forecast demand for product type 272 for the next four weeks."}'
```

`make help` lists all targets. `make down` stops the stack and keeps the data; `make reset` deletes the graph
(it asks for confirmation).

## Results (measured on 2026-11-30)

Full numbers and the exact run: [docs/build-notes/verification.md](docs/build-notes/verification.md).

- **Graph:** 69,569 customers, 105,542 articles, 750,634 train purchases (one year, 5 % sample), 41,870 weekly-sales
  nodes from all 31.8 M transactions; 420k co-purchase and 440k embedding similarity edges; 12 customer segments.
- **Recommendations, MAP@12 on the test week:** hybrid 0.0233, repurchase 0.0232, FastRP kNN 0.0147, popular 0.0067.
  Hybrid weights tuned on the validation week only; on held-out validation users tuned 0.0242 vs equal weights 0.0215.
  Every score is below the 0.04 leak alarm (the competition's best was 0.0379).
- **Forecasts:** two-week hold-out WAPE total 0.056, product type 0.221, department 0.205; 80 % interval coverage 0.86-1.0.
- **Knowledge maintenance:** after the new week was ingested the curator re-verified all 21 active Findings
  (21 still correct, 0 superseded); audit 0 violations; the evaluator refused to score a week already in the graph.
- **Tests:** ETL 25 + 43 integrity checks, ml 44, gateway 54, agents 49, all passing against the live stack.
- **KB experiment:** with the mock model, arm B (shared KB) answered every repeated question from recorded knowledge in
  2 steps and halved ml calls. Its token numbers are a mock estimate and do not measure Claude.

## Not verified yet

- **No live Claude call has been made** (no API key during the build). Set `ANTHROPIC_API_KEY` in `.env`, run
  `docker compose up -d agents`, then rerun `make demo` and `make experiment` to measure real token use, prompt-cache
  hits and answer quality.
- The gateway has no caller authentication (it binds to 127.0.0.1 only); see the open issues in
  [docs/DECISIONS.md](docs/DECISIONS.md) D12.
- neo4j runs at its 4 GiB container limit with some swap; giving it 0.5 GB more is the first thing to change.

## Documentation

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | The build contract: components, data split and leak rule, graph model per layer, service APIs, agent roles, measurement, run book |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decision log D1-D12: dataset, split, Neo4j Community and its compensations, gateway, layers, agent stack, embeddings, recommenders, forecasting, KB measurement, changes made during build and review |
| [docs/DIAGRAMS.md](docs/DIAGRAMS.md) | Mermaid diagrams of the components and agent interactions |
| [docs/research/](docs/research/) | Five fact-checked research reports (Neo4j Community, datasets, agent stack, recsys and forecasting, KB governance) |
| [docs/build-notes/](docs/build-notes/) | Per-component build notes with measured numbers, review findings and fixes; end-to-end verification |
| `etl/`, `ml/`, `gateway/`, `agents/` | Each has its own README with commands and tests |

## Licence

The code is licensed under GPL-3.0 (see [LICENSE](LICENSE)), matching Neo4j Community Edition.

The H&M data is for non-commercial and academic research under the competition rules and may not be redistributed.
It lives only in the git-ignored `data/` folder.
