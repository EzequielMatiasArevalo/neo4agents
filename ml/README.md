# ml service

FastAPI service that owns the Derived layer of the graph (contract: `docs/ARCHITECTURE.md` section 5.1):
GDS analytics, text embeddings, recommendation strategies, offline evaluation and weekly demand forecasts.
Build notes, measured numbers and known limitations: `docs/build-notes/ml.md`.

## Run

```sh
docker compose up -d --build ml                 # http://127.0.0.1:8001
make analytics                                  # embeddings -> GDS pipeline -> forecasts
make eval                                       # all strategies on the validation week (tunes hybrid)
docker compose exec ml python -m pytest -q tests   # tests against the live stack
```

The service reads `NEO4J_*`, `EMBED_MODEL`, `FASTEMBED_CACHE_PATH` (`/models`, shared volume) and
`HOLDOUT_DIR` (`/data/holdout`, read-only) from compose. Secrets come only from `.env` through compose.

## Endpoints

| Endpoint | Notes |
|---|---|
| `GET /health` | `{status, neo4j, data_version, embed_model}` |
| `POST /embed` | `{texts, kind: query\|passage}` -> 384-d unit vectors (fastembed `BAAI/bge-small-en-v1.5`) |
| `POST /embeddings/articles/refresh` | `{only_missing}`; pages of 2,048 articles, each committed, so a rerun resumes |
| `POST /graph/refresh` | `{steps?}` of `similarity_cf, fastrp, knn_emb, segments`; one `AnalyticsRun` per step |
| `GET /recs/strategies` | descriptions + latest `EvalRun` per strategy |
| `POST /recs` | `{customer_id, k=12, strategy="hybrid", persist=false}`; `persist` writes a `RecSet` |
| `POST /eval/run` | `{split, strategies?, k=12, max_users?, tune?}`; `tune` defaults to true on `val`, refused on `test` |
| `GET /series` | `?level=&target_id=` weekly units/revenue up to the graph cutoff |
| `POST /forecast/refresh` | `{levels?, horizon_weeks=4}`; model selection per level and demand class, then forecasts |
| `POST /forecast/demand` | `{level, ids, horizon_weeks=4, refresh=false}`; read-through |
| `POST /forecast/eval` | `{level}`; stored forecasts vs `weekly_sales_holdout.parquet` |

Heavy endpoints (embeddings refresh, graph refresh, forecast refresh, eval) run one at a time; a second
concurrent call gets `409`. Errors are `{ok: false, error}`.

## Layout

- `app/main.py` routes and request models; `app/db.py` driver wrapper; `app/runs.py` `AnalyticsRun` lifecycle.
- `app/gds_pipeline.py` GDS steps (plain Cypher `CALL gds.*`, estimate first, projections always dropped).
- `app/embeddings.py`, `app/recs.py`, `app/evaluation.py`, `app/forecasting.py`.
- `tests/` pytest suite against the live stack (read-mostly; it writes one `RecSet` and recomputes one forecast).
