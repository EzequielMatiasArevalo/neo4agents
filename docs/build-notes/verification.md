# End-to-end verification (2026-11-30)

The whole run book was executed on this machine (macOS, Apple silicon, Docker Compose v2.40.3) after the
component builds and reviews. `LLM_MODE=mock` throughout, because no `ANTHROPIC_API_KEY` is configured: every
agent step made real HTTP tool calls to the gateway and ml, but the "model" was the deterministic script.

## Run book, as executed

| Step | Result |
|---|---|
| `make up` | neo4j, ml, gateway, agents healthy in 12 s (images already built) |
| `make analytics` | embeddings: 0 to do (105,542 already embedded; a full run takes about 20 min). GDS refresh: 420,281 `SIMILAR_CF`, 94,284 FastRP vectors, 439,530 `SIMILAR_EMB`, 12 segments. Forecasts for 435 series. 68 s in total |
| `make eval` | validation week, 3,789 users, 32 s. MAP@12 below the 0.04 leak alarm for every strategy (table below) |
| `make demo` | 8 scripted steps, 2 s. Analyst and forecaster Findings reused from the KB, recommender Decision reused, task queued and deduplicated, critic approved 2 proposed items |
| `make curate` | audit 0 violations; nothing stale on the unchanged data version |
| `make ingest-val` | new `DatasetVersion` `hm-0d-2020-09-14`: 13,297 purchases on 7 dates, 436 weekly-sales rows, 0.8 s |
| `make curate` | `reverify_findings` re-ran all 21 active Findings against the new version: 21 refreshed, 0 superseded (all of them describe weeks before the ingested one, so their values were unchanged, which is the correct outcome) |
| `make analytics` | every derived artefact recomputed at `as_of` 2020-09-14 |
| `/eval/run {split: val}` | refused: "split 'val' starts 2020-09-08 but the graph already holds purchases through 2020-09-14 ... scoring it would leak" (the leak guard works) |
| `make eval-test` | test week, 3,375 users (table below); forecast evaluation on the remaining hold-out week |
| `make experiment` | 10 tasks x arms A and B, staleness trap passed (table below) |

## Recommendation quality (MAP@12, K=12)

| Strategy | Validation week (as_of 2020-09-07) | Test week (as_of 2020-09-14) |
|---|---|---|
| hybrid (weighted RRF) | 0.0225 (in-sample: weights tuned on val) | **0.0233** |
| repurchase | 0.0217 | 0.0232 |
| emb_knn (FastRP + kNN) | 0.0133 | 0.0147 |
| popular (last 7 days) | 0.0065 | 0.0067 |
| content (text embedding) | 0.0042 | 0.0046 |
| item_cf (GDS Node Similarity) | 0.0042 | 0.0047 |

Honest validation figure for the hybrid: on the half of the validation users not used for tuning,
tuned weights 0.0242 vs equal weights 0.0215. Tuned weights: repurchase 4, popular 1, emb_knn 1, content 0.5,
item_cf 0. For reference, the competition's best private score was 0.0379 on the full population with a GBDT
re-ranker. On the test week the hybrid's gain over repurchase alone is small (0.0233 vs 0.0232) but recall
(0.048 vs 0.041) and hit rate (8.8 % vs 7.3 %) are higher.

## Forecast accuracy

Two-week hold-out at `as_of` 2020-09-07 (from the ml build): WAPE total 0.056, index group 0.080,
product type 0.221, department 0.205; 80 % interval coverage 0.86-1.0.
One-week hold-out at `as_of` 2020-09-14 (after ingest): WAPE total 0.004, index group 0.197,
product type 0.146, department 0.211; 80 % coverage 0.90-1.0.

## KB experiment (mock LLM)

| | Arm A (no KB) | Arm B (shared KB) |
|---|---|---|
| tokens in / out (mock estimate) | 130,783 / 4,179 | 313,228 / 4,901 |
| gateway calls / ml calls | 13 / 10 | 36 / 5 |
| knowledge items used / written | 0 / 0 | 6 / 6 |
| wall time | 557 ms | 1,005 ms |

Arm B answered the overlapping tasks t04, t06 and t10 and the trap t08 from recorded Findings
(2 steps, about 35 ms each), and halved the ml calls. It used more tokens only because the mock's token count is
a characters/4 estimate dominated by arm B's larger tool list. **These numbers say nothing about Claude**; the
token and latency question needs the same experiment with an API key (`LLM_MODE=auto`). The staleness trap (t08 asks
for a different window than a stored Finding) was answered with the value for the requested window, which matches
arm A's recomputation (35,623 units).

## Test suites (against the live stack, after the ingest)

| Suite | Result |
|---|---|
| `make verify` | 43 passed, 0 failed |
| `make test-etl` | 25 passed, 6 skipped (the scratch tests; `make test-etl-scratch` passed 6/6 during review) |
| ml | 44 passed (after the fix below) |
| gateway | 54 passed |
| agents | 49 passed |

## Fixed during this verification

- `/forecast/eval` refused all scoring once `ingest-val` had moved a hold-out week into history; it now scores the
  weeks that remain out-of-sample (see `ml.md`). Its test was state-dependent and now covers both states.
- Added `make eval-test` and the post-ingest steps to the run book (Makefile and ARCHITECTURE section 8).

## Spot check of the read-only guard

Through `POST /tools/run_readonly_cypher` as an analyst: `` `gds`.graph.project(...) ``, ``CALL`apoc`.cypher.run(...)``
and `LOAD CSV` were all blocked with an explanation; `MATCH (d:Department) RETURN count(d)` returned 299.

## Not verified

- Any live Claude call (no API key): answer quality, real token use, prompt-cache hits, cost, refusals.
- Concurrency under several real LLM agents at once (only the claim stress test and tests).
- A clean first start on empty volumes (plugin download inside the healthcheck window).
- State after this run: the graph now holds the validation week (`hm-0d-2020-09-14`), so `make eval` (val) is
  refused until the graph is rebuilt with `make reset` + `make etl` + `make analytics`.
