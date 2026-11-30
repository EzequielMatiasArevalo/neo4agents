# Build notes: ml service

Owner directory: `ml/`. Contract: `docs/ARCHITECTURE.md` sections 4.2 and 5.1. Built and run on 2026-11-30
against the live stack (graph at `DatasetVersion hm-0d-2020-09-07`, train split only). The compose `ml`
stanza was used unchanged.

## What exists

- FastAPI app (`ml/app/main.py`) with every endpoint of section 5.1. Errors are `{ok: false, error}`.
  Heavy jobs (embedding refresh, graph refresh, forecast refresh, evaluation) are serialised by an in-process
  lock; a concurrent call gets `409`.
- `gds_pipeline.py`: steps `similarity_cf`, `fastrp`, `knn_emb`, `segments` as plain Cypher `CALL gds.*`.
- `embeddings.py`: fastembed `BAAI/bge-small-en-v1.5` (384 d), cached in the `model_cache` volume.
- `recs.py`: five base strategies, each one Cypher statement over `UNWIND $customer_ids` (used unchanged for one
  customer and for evaluation batches of 250), plus `hybrid` (weighted RRF, k0 = 60).
- `evaluation.py`: Kaggle MAP@12, recall, NDCG, hit rate, catalogue coverage; leak guards; hybrid tuning.
- `forecasting.py`: statsforecast 2.1.1, demand-class routing, rolling-origin selection, Forecast/ModelVersion writes.
- 42 pytest tests in `ml/tests` (run inside the container: `docker compose exec ml python -m pytest -q tests`).

## Dependencies

Direct pins in `ml/requirements.txt`; the full transitive set resolved inside `python:3.13-slim` (linux/arm64)
is frozen in `ml/constraints.txt` and used by the Dockerfile. All research pins existed and imported:
fastapi 0.165.0, uvicorn 0.54.0, pydantic 2.14.4, neo4j 6.4.1, pandas 2.3.3, statsforecast 2.1.1,
utilsforecast 0.2.17, fastembed 0.9.1 (onnxruntime 1.32.0). Added: numpy 2.3.5 (pinned conservatively below
2.4 as the research suggested; the combination pandas 2.3.3 + numpy 2.3.5 imports and runs), pyarrow 26.0.1
(parquet reads), pytest 9.2.0, httpx 0.29.0. Not installed because nothing uses them: hierarchicalforecast,
lightgbm, scikit-learn, graphdatascience.

## Design choices

- **Leak bound.** `as_of` is always the current `DatasetVersion.max_event_date`. Every projection and every
  strategy query filters `PURCHASED.date <= as_of`; `item_cf` also filters `SIMILAR_CF.as_of <= as_of`, and
  `/recs` refuses if a current `AnalyticsRun` has `as_of` after the graph cutoff.
- **GDS hygiene.** Projections are named `ml_<run_id>`, dropped in a `finally` (also before creation, in case of
  a leftover). Each algorithm runs `.estimate` first and refuses above 1.2 GB. Concurrency 4; kNN and K-Means use
  concurrency 1 because their `randomSeed` needs it (deterministic output).
- **Replacing outputs.** `SIMILAR_CF` / `SIMILAR_EMB`: GDS writes, then `CALL {} IN TRANSACTIONS` (via
  `session.run`) stamps `run_id`/`as_of` on unstamped relationships, then deletes those of older runs, so readers
  never see an empty graph. FastRP writes to `fastrp_next`, which is swapped into `fastrp` (+ `fastrp_run_id`,
  `fastrp_model`) and stale vectors are removed. Segments: old `IN_SEGMENT` relationships are deleted; old
  `Segment` nodes are deleted only when nothing else points at them (agent knowledge may reference them).
- **AnalyticsRun.** One node per step execution (`running` -> `succeeded`/`failed`); on success it becomes the
  only `is_current` run of its `algo`. The text-embedding refresh also records one (`algo: text_embedding`)
  unless there is nothing to embed. `knn_emb` and `segments` inherit `as_of` from the FastRP run they read.
- **Step parameters.** `similarity_cf`: purchases of the last 180 days, weighted cosine on purchase counts,
  topK 20, degreeCutoff 2, similarityCutoff 0.05. `fastrp`: 128 d, iterationWeights [1, 1, 0.5],
  nodeSelfInfluence 0, weights = sum of 0.5^(age/60 days), seed 42. `knn_emb`: topK 10, cutoff 0.5,
  sampleRate 0.5. `segments`: K-Means k = 12 on customer FastRP, 3 restarts, kmeans++.
  nodeSelfInfluence was first 1.0; the per-customer random self vector made the K-Means clusters noise, so it was
  set to 0 before the evaluation below.
- **Strategies.** `popular`: last 28 days, half-life 7 days (one global list, fanned out by the same statement).
  `repurchase`: own purchases, half-life 30 days. `item_cf` / `content`: the 10 most recent distinct articles as
  seeds, recency-weighted, neighbours via `SIMILAR_CF` / `SEARCH ... article_text_vec` (20 per seed, seed itself
  excluded). `emb_knn`: `SEARCH ... article_fastrp_vec FOR c.fastrp`. `hybrid`: 50 candidates per base strategy,
  weights from the latest `ModelVersion {name: 'hybrid_rrf'}` with `train_cutoff <= as_of`, equal weights otherwise.
- **Evaluation.** Refuses when `DatasetVersion.max_event_date >= split start`, when any `PURCHASED` is dated on or
  after the split start, or when any current `AnalyticsRun`, `SIMILAR_*` relationship, `Segment` or FastRP vector
  has `as_of` after the cutoff (split start - 1 day). Users = everyone with a purchase in the hold-out week
  (cold-start customers included, as in Kaggle). A MAP@12 above 0.04 adds a leak warning to the response.
- **Hybrid tuning (val only).** Coordinate ascent over weights {0, .25, .5, 1, 2, 4} maximising MAP@12 on a
  deterministic half of the validation users (sha256 parity); the other half is reported as an honest check.
  Weights and both scores are stored in `ModelVersion.params_json`. Tuning on `test` is refused (`422`).
- **Forecasting.** Series from `WeeklySales` (complete weeks up to `as_of`), zero-filled from the first sale.
  Classes: `short` (< 28 weeks: HistoricAverage, no backtest), `intermittent` (ADI >= 1.32: CrostonSBA, TSB,
  ADIDA + benchmarks; conformal intervals, 2 windows), `smooth` (AutoETS, AutoTheta, season 1, + benchmarks;
  native intervals). Benchmarks: SeasonalNaive(52), HistoricAverage. Winner per (level, class) by rolling-origin
  CV (4 windows of 4 weeks, step 4): lowest mean MASE (scale = mean one-step naive error before the backtest),
  then WAPE. A model that produces any NaN in the backtest (SeasonalNaive on series shorter than 52 weeks +
  backtest) is disqualified for that group. Forecasts and bounds clipped at 0. Forecast key
  `<level>:<target_id>:<as_of>:h<horizon>`; ModelVersion key `fc-<level>-<class>-<model>-<as_of>-h<horizon>`.
  `/forecast/demand` reads a forecast with the current `as_of` and `horizon >= requested`; missing series are
  computed with the winner already selected for their class (or selected on the fly) and stored.

## Deviations from the contract

- Extra optional request field `tune` on `/eval/run` (default true on `val`, refused on `test`).
- Extra properties: `EvalRun.as_of` and `EvalRun.model_key` (hybrid), `RecSet.model_key`,
  `ModelVersion.backtest_mase/backtest_wape` (forecast models).
- Forecast `backtest_mase/wape` are null for series computed on demand with a reused winner (no per-series backtest).
- The hybrid `EvalRun` on `val` is in-sample by construction (the contract tunes on val); the held-out half
  score is in the ModelVersion. `test` was deliberately not scored (see limitations).

## Measured (2026-11-30)

| Step | Result |
|---|---|
| Article text embeddings | 105,542 written in 19 min 42 s (89 articles/s, 4 ONNX threads, batch 128, pages of 2,048); rerun with `only_missing` is a 0.3 s no-op |
| `/graph/refresh` all steps | 57.5 s |
| `similarity_cf` | projection 65,831 nodes / 346,519 rels; 21,364 articles compared; 420,281 `SIMILAR_CF`; compute 12.9 s; estimate 37 MB |
| `fastrp` | 94,284 nodes (50,331 customers + 43,953 articles), 1,298,958 rels; compute 0.1 s; estimate 154 MB |
| `knn_emb` | 43,953 articles; 439,530 `SIMILAR_EMB`; ~12-13 s compute; did not converge in 100 iterations; estimate 30 MB |
| `segments` | 12 segments, 50,331 members, sizes 3,765-4,664 |
| `/eval/run` val, all strategies | 33.5 s; 3,789 users (3,391 with history) |
| `/forecast/refresh` all levels | 13.4 s; 435 series |
| `/recs` single customer | hybrid ~150 ms, base strategies ~20-30 ms |
| ml container memory (docker stats samples) | ~850 MiB during embedding, ~390 MiB during eval, ~290 MiB during forecasting, ~320 MiB idle after; limit 2 GiB, no change needed |

Validation week (2020-09-08..14), k = 12, graph `as_of` 2020-09-07:

| Strategy | MAP@12 | Recall@12 | NDCG@12 | Hit rate | Coverage |
|---|---|---|---|---|---|
| hybrid (tuned, in-sample) | 0.0225 | 0.0421 | 0.0319 | 0.0847 | 0.1639 |
| repurchase | 0.0217 | 0.0362 | 0.0296 | 0.0723 | 0.1327 |
| emb_knn | 0.0133 | 0.0240 | 0.0184 | 0.0454 | 0.2360 |
| popular | 0.0065 | 0.0223 | 0.0130 | 0.0578 | 0.0001 |
| content | 0.0042 | 0.0146 | 0.0081 | 0.0296 | 0.1659 |
| item_cf | 0.0042 | 0.0105 | 0.0067 | 0.0206 | 0.1203 |

Hybrid weights: repurchase 4, popular 1, emb_knn 1, content 0.5, item_cf 0. MAP@12 on the held-out half of
val: 0.0242 tuned vs 0.0215 with equal weights (tuning half: 0.0210).

Leak check (nothing above 0.04, but repurchase is above the "own history about 0.009" band): the graph holds no
purchase after 2020-09-07, `purchases_train.parquet` ends 2020-09-07, and every derived `as_of` is 2020-09-07.
In the val week only 421 of 11,979 (customer, article) pairs repeat a train pair, held by 337 of 3,789 users,
so the repurchase hit rate (7.2 % = 274 users) is within that ceiling; recency weighting puts those repeats at
rank 1-2, which explains the MAP. The band's 0.009 refers to frequency-ranked own history.

Forecast backtest (rolling origin, mean MASE / WAPE of the winner) and hold-out check
(`/forecast/eval`, weeks 2020-09-07 and 2020-09-14, the only two hold-out weeks):

| Level | Class: winner (backtest MASE / WAPE) | Hold-out WAPE | Hold-out MASE | Coverage 80 / 95 |
|---|---|---|---|---|
| total | smooth: SeasonalNaive (0.74 / 0.14) | 0.056 | 0.23 | 1.00 / 1.00 |
| index_group | smooth: SeasonalNaive (0.92 / 0.16) | 0.080 | 0.73 | 0.90 / 1.00 |
| product_type | smooth: AutoTheta (1.43 / 0.32); intermittent: ADIDA (0.77 / 0.76); short: HistoricAverage | 0.221 | 1.05 | 0.86 / 0.92 |
| department | smooth: AutoETS (1.06 / 0.33); intermittent: TSB (0.93 / 0.93); short: HistoricAverage | 0.205 | 0.71 | 0.93 / 0.98 |

## Smoke-test outcomes for items the research left unconfirmed

- Weighted COSINE Node Similarity works on GDS 2026.10.2 Community.
- A Cypher projection with only source nodes (`gds.graph.project($g, a, null, ...)`) needs both
  `targetNodeLabels: null` and `targetNodeProperties: null` when source labels/properties are given.
- `gds.nodeSimilarity.write.estimate`, `gds.fastRP.write.estimate`, `gds.knn.write.estimate`,
  `gds.kmeans.stream.estimate` all exist and run.
- `SEARCH ... FOR c.fastrp LIMIT $n` and `FOR seed.text_embedding` work inside a `CALL (x) { }` subquery fed by
  `UNWIND $customer_ids`.
- Customer-to-article cosine on bipartite FastRP is useful on the hold-out: `emb_knn` MAP@12 0.0133, twice
  popularity.
- `CALL {} IN TRANSACTIONS` through `session.run` works for stamping and deletes (420k relationships in seconds).
- pandas 2.3.3 with numpy 2.3.5 runs statsforecast 2.1.1 fine (numpy 2.5.5 was not tried).

## Known limitations

- `test` was not scored: the run book scores it after `etl ingest --through 2020-09-14` with refreshed analytics.
  Scoring it now is allowed by the guard (gap of 7 days) but would not be the intended protocol.
- K-Means segments on FastRP are weakly separated (index shares differ by a few points); names show the most
  over-represented index / product group with its lift, e.g. "Sport x2.17 / Underwear x1.06".
- `item_cf` and `content` are weak alone; hybrid tuning gives `item_cf` weight 0.
- kNN did not converge within 100 iterations at `sampleRate 0.5`; relationships are still written.
- The embedding refresh is CPU-bound at ~90 articles/s (about 20 minutes for the catalogue).
- The job lock is per process (one uvicorn worker by design).
- Forecast hold-out covers horizon steps 1-2 only; steps 3-4 cannot be checked with the staged data.
- Two `knn_emb` runs failed during development (projection config) and remain as `failed` `AnalyticsRun`
  evidence. One no-op `text_embedding` run created before the "nothing to do" short-circuit was removed by hand.
- Memory figures are `docker stats` samples, not cgroup peaks.

## Review (independent reviewer, 2026-11-30)

Scope: every module in `ml/app`, the tests, the Dockerfile and pins, read against `docs/ARCHITECTURE.md`
sections 3, 4.2 and 5.1, then checked against the live stack (graph `hm-0d-2020-09-07`).

### Checked and found sound

- Leak bounds: every projection and strategy query filters `PURCHASED.date <= as_of`; popularity uses the
  28 days before `as_of`; `item_cf` filters `SIMILAR_CF.as_of`; `knn_emb`/`segments` inherit the FastRP `as_of`;
  the eval guard refuses a split inside the graph and derived artefacts after the cutoff; tuning on `test` is
  refused. The graph holds no purchase after 2020-09-07 and no `AnalyticsRun` after it.
- Metrics: MAP@12 divides by `min(|truth|, 12)` (Kaggle); users are exactly the customers with a purchase in
  the hold-out week (val 3,789, test 3,375, all of them sample customers present in the graph); users without
  recommendations score 0. Hold-out `article_id`s are 10-character strings and `t_dat` is a date, so the
  comparisons match.
- Single and batch paths: base strategies use one statement over `UNWIND $customer_ids`; hybrid uses the same
  `run_base` + `fuse` in `/recs` and in evaluation (strategies with weight 0 are skipped in `/recs` and
  contribute nothing in evaluation, so the results are the same).
- Forecasting: only complete Monday weeks before `as_of` are used, CV refits per window, the MASE scale uses
  only history before the first backtest cutoff, the hold-out weeks (2020-09-07, 2020-09-14) are the first two
  forecast steps, and the overlap guard is correct.
- GDS: concurrency at most 4, estimates before every write, projections named per run and dropped in
  `finally`; none left behind. Memory stays in bounded batches.
- Pins: `pip freeze` inside the running container is identical to `ml/constraints.txt`; every direct dependency
  is used. The password is only read from the environment and excluded from `repr`.
- Re-run numbers: `/eval/run` val reproduces the table above exactly (deterministic, 36 s); `/forecast/refresh`
  (14.4 s) and `/forecast/eval` reproduce the winners, backtest and hold-out figures above.

### Defects found and fixed

1. **Hybrid weights carried the wrong `train_cutoff` (temporal leak).** The weights are tuned on the
   validation labels (2020-09-08..14) but the `ModelVersion` stored `train_cutoff = 2020-09-07` (the graph
   `as_of`). Consequences: `/eval/run {split: val, tune: false}` scored the hybrid with weights fitted on the
   same week while reporting `tuned: false`, and `/recs` served future-tuned weights at `as_of` 2020-09-07.
   Reproduced: `recs.hybrid_model(graph, 2020-09-07)` returned `recs-hybrid_rrf-2020-09-07-99fdc6f216`.
   Fix (`recs.py`, `evaluation.py`): `train_cutoff` is now the last day of the label window; untuned evaluation
   only uses weights with `train_cutoff <=` the split cutoff, serving only those with `train_cutoff <= as_of`.
   The stored node was corrected by re-running `/eval/run` val (same weights, same key, `MERGE` updated it to
   2020-09-14). After: `hybrid_model(graph, 2020-09-07)` returns no model (equal weights);
   `hybrid_model(graph, 2020-09-14)` returns the tuned model, so `test` scoring and serving after
   `etl ingest --through 2020-09-14` use the tuned weights. Behaviour change: until the validation week is
   ingested, `/recs` hybrid uses equal weights and returns no `model_key` (agents tests: 49 passed afterwards).
2. **Forecast weeks could be misaligned for a subset of series.** `load_series` zero-filled each series to the
   last week present among the loaded series (`fill_gaps(end="global")`). `/forecast/demand` loads only the
   requested ids, so a series that stopped selling would have been forecast from the week after its last sale.
   Reproduced with a stub series ending 2020-06-29 at `as_of` 2020-09-07: last `ds` 2020-06-29. Fix
   (`forecasting.py`): fill to `last_complete_week(as_of)`; after the fix the same input ends 2020-08-31. The
   current ETL writes zero-unit weeks up to the last complete week, so stored forecasts were not affected
   (the refresh after the fix gives the same numbers).

Tests: two added (`test_val_tuned_weights_are_not_used_to_score_val`,
`test_series_are_zero_filled_to_the_last_complete_week`) and `test_hybrid_weights_stored_on_model_version`
now checks `train_cutoff` against the label window instead of enshrining the old value.
`docker compose exec ml python -m pytest -q tests`: 44 passed.

### Remaining (not fixed)

- The hybrid `EvalRun` on val is in-sample (tuned on half of the same users); `/recs/strategies` shows it next to
  untuned strategies, so hybrid (0.0225) vs repurchase (0.0217) is not a fair comparison. The honest number is
  `map_check_half` in the `ModelVersion` (0.0242 vs 0.0215 with equal weights).
- `/forecast/demand` reuses a stored winner regardless of horizon, so a forecast at another horizon links to a
  `ModelVersion` whose `params_json` says horizon 4.
- `/forecast/demand {refresh: true}` rewrites the forecast under the same key with `backtest_mase/wape` null
  (the test suite does this for index group 1); `/forecast/refresh` restores them.
- `/recs` and `/forecast/demand` are not behind the job lock, so during a graph refresh `item_cf` can briefly
  see old and new `SIMILAR_CF` relationships together.

## End-to-end verification fix (2026-11-30, orchestrator)

Running the full run book showed one more defect. After `make ingest-val`, the hold-out week 2020-09-07 is part of
the graph's history, and `/forecast/eval` refused the whole comparison with 409 ("hold-out weeks overlap the graph's
history"), although the week 2020-09-14 was still out-of-sample for forecasts made at `as_of` 2020-09-14.
`test_forecast_eval_against_holdout` failed for the same reason. Fix (`forecasting.evaluate`): hold-out weeks that are
already complete in the graph are dropped and only the remaining weeks are scored; 409 only when none remain. The test
now expects both weeks before the ingest and only 2020-09-14 after it. `make test`-equivalent for ml: 44 passed.

One-step-ahead results at `as_of` 2020-09-14 (week 2020-09-14, a single week, so noisy):

| Level | WAPE | MASE | Coverage 80 / 95 |
|---|---|---|---|
| total | 0.004 | 0.02 | 1.00 / 1.00 |
| index_group | 0.197 | 0.77 | 1.00 / 1.00 |
| product_type | 0.146 | 0.72 | 0.90 / 0.94 |
| department | 0.211 | 0.63 | 0.96 / 0.97 |
