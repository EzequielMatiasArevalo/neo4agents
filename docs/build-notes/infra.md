# Build notes: infra and ETL

Owner directories: `docker-compose.yml`, `Makefile`, `.env.example`, `neo4j/`, `etl/`, `scripts/`.
The builder agent timed out before writing these notes, so they were written afterwards from the
code and from `make verify`, `make smoke` and `make stats` re-run on 2026-11-30.

## What exists

- `docker-compose.yml` (project `neo4agents`): `neo4j` (`neo4j:2026.10.2-community`, APOC + GDS via `NEO4J_PLUGINS`,
  Cypher 25 default, heap 2G / page cache 1G, 4g limit, ports on 127.0.0.1, healthcheck that runs `RETURN 1`
  through the HTTP Query API with auth), `etl` (profile `etl`), `ml`, `gateway`, `agents` (no Neo4j credentials),
  `neo4j-mcp` (profile `mcp`, read-only HTTP mode).
- `etl` CLI: `python -m etl {schema,prepare,load,ingest,verify,smoke,stats}`.
  - `prepare` (DuckDB 2.0.1): deterministic sample (`customer_id` hex suffix `< SAMPLE_HEX_MAX`, default `0d`),
    taxonomy tables, weekly sales from the full 31.8M-row file, hold-out parquet files, `data/import/manifest.json` with sha256 per file.
  - `load`: idempotent batched loads (MERGE on natural keys), `DatasetVersion` node.
  - `ingest --through`: appends hold-out purchases and weekly sales, new current `DatasetVersion`.
  - `verify`: 43 integrity checks. `smoke`: runtime checks of the features the research could not confirm.
- `Makefile`: the run book targets, `test-etl` (live, read-only) and `test-etl-scratch` (destructive tests on a throwaway Neo4j).

## Measured

| Item | Value |
|---|---|
| Raw transactions | 31,788,324 rows (3.49 GB CSV) |
| Sample | 5.1 % of customers (`< '0d'`) |
| Train purchases loaded (`PURCHASED`) | 750,634 (2019-09-07 .. 2020-09-07) |
| Articles / Products / ProductTypes / Departments | 105,542 / 47,224 / 132 / 299 |
| WeeklySales nodes | 41,870 (product_type 11,623, department 29,635, index_group 510, total 102 weeks) |
| Units in weekly series (all levels agree) | 31,052,637 |
| Store size | 296 MB database, 1.3 GB transaction logs |
| `make verify` | 43 passed, 0 failed |
| `make smoke` | 24 passed, 0 failed, 13 informational |

## Smoke-test outcomes for items the research left unconfirmed

- GDS 2026.10.2 and APOC 2026.10.2 load from the Community image; the default language is Cypher 25.
- Vector `SEARCH` over a `LIST<FLOAT>` index works on Community, including in-index `WHERE` with literals,
  `$params` and `IN $list`, a `$param` query vector, and a parameterised `LIMIT`. `FOR q.fastrp` (vector taken from a matched node) also works.
- A GDS `fastRP.write` output is stored as `LIST<FLOAT>` and is searchable through a vector index.
- Full-text `SEARCH` works.
- `EXPLAIN` classification: plain reads `r`; `CREATE` `w`; `MATCH..SET`, `gds.*.write`, `apoc.create.node`,
  `apoc.periodic.iterate`, `apoc.cypher.doIt` `rw`; schema `s`.
  **But `gds.graph.project`, `gds.*.mutate`, `gds.graph.drop`, `apoc.cypher.run` and `LOAD CSV` are reported as `r`.**
  A read-only guard based on `EXPLAIN` alone is therefore bypassable; the gateway must keep its deny-list.
- `EXPLAIN` emits GQL status `01N50/01N51/01N52` for unknown labels, relationship types and properties.
- A duplicate uniqueness key raises `ConstraintError` (GQL status `22N79`): usable as the atomic claim primitive.
- `CALL {} IN TRANSACTIONS` runs through `session.run` (auto-commit) and is rejected inside a managed transaction.
- A zero vector in a cosine index is silently skipped (3 of 4 nodes returned): do not write all-zero embeddings.

## Choices

- No `env_file`: every `NEO4J_*` variable becomes a Neo4j config key, so the neo4j service gets an explicit list.
- `NEO4J_dbms_security_procedures_unrestricted` left unset: the entrypoint sets it per plugin.
- Hold-out weeks stay in `data/holdout/*.parquet`; only the ml service mounts them (read-only).

## Known limitations

- Transaction logs (1.3 GB) dominate disk use after the load; retention can be lowered with `db.tx_log.rotation.retention_policy`.
- `NEO4J_PLUGINS` is a development convenience; a production image would bake the jars in.

## Review (2026-11-30, independent reviewer)

Scope: `docker-compose.yml`, `Makefile`, `.env.example`, `neo4j/`, `etl/`, `scripts/`, read against
`docs/ARCHITECTURE.md`. The neo4j container and its volumes were not restarted or recreated.

### Checked and confirmed

- `docker compose config --quiet` passes with `.env` and with `.env.example`. The running neo4j `neo4j.conf` has the
  expected keys (Cypher 25 default, heap 2G, page cache 1G, `server.jvm.additional=-XX:+ExitOnOutOfMemoryError`
  appended to the image defaults rather than replacing them, `dbms.security.procedures.unrestricted=gds.*,apoc.*`
  set by the entrypoint). Service environment names match what ml, gateway and agents read.
- Makefile targets match the real interfaces: ml routes `/embeddings/articles/refresh`, `/graph/refresh`,
  `/forecast/refresh`, `/eval/run` with bodies their Pydantic models accept; agents CLI `demo`, `curate`,
  `experiment --arm both`; `docker compose run --quiet-build` exists in Compose v2.40.3.
- Independent recomputation from the raw CSV (outside the ETL code, explicit Monday..Sunday ranges): total units for
  weeks 2018-09-24, 2019-12-30 and 2020-08-31 equal the graph (428,969 / 242,442 / 266,497; revenue equal to 1e-9);
  product type 272 and department 1676 for week 2020-08-31 equal the graph (46,298 / 13,289); weeks 2020-09-07 and
  2020-09-14 are not in the graph. Sample counts recomputed from the raw file: train 750,634, val 13,297, test 11,591,
  equal to the staged files. A sampled purchase of article `0821673001` is found in the graph by its 10-character id.
- `make verify`: 43 passed. `make smoke`: 24 passed, 0 failed, 13 informational (the EXPLAIN findings in this file
  reproduce; `dbms.listConfig` is classified `s`).
- `make test-etl`: 25 passed, 6 skipped (the scratch tests). `make test-etl-scratch` (first recorded run): 6 passed in
  94.5 s on a throwaway container: fresh load 33.0 s (750,634 purchases on 367 dates), repair of one deleted and one
  extra date, ingest of the validation week, re-ingest and re-load with 0 created / 0 deleted, refusal of backwards
  and out-of-range ingests, ingest of the test week; `verify` passes after each step.

### Fixed

- `etl/README.md` was missing (the `.dockerignore` already expected one). Added.
- `make analytics` / `make eval` used `curl -f`, which hides the response body: a refused request printed only
  `curl: (22) The requested URL returned error: 422`. Now `curl --fail-with-body`, which still exits non-zero and
  also prints ml's `{"ok":false,"error":"body.split: Input should be 'val' or 'test'"}` (both forms run against the live ml).
- pytest's own dependencies (`iniconfig`, `packaging`, `pluggy`, `pygments`) were unpinned in
  `etl/requirements.txt`; pinned to the versions the image already resolved. `pip check` is clean and the tests pass
  after the rebuild.
- `.env.example` did not list the `*_EFFORT` overrides that `docker-compose.yml` interpolates; added as comments.

### Not fixed (reported)

- **neo4j runs at its memory limit.** With heap 2G and page cache 1G inside `mem_limit: 4g`, the JVM's non-heap use
  (233 MB metaspace from APOC/GDS, code cache, direct buffers, Lucene) fills the rest: cgroup `anon` 3.73 GiB,
  `memory.peak` equal to the 4 GiB limit, 4,399 `max` events, about 420 MiB swapped out, no OOM kill so far. The
  numbers are fixed by the contract and changing them needs a neo4j recreate, so it was left alone. Options: page
  cache 768M, or move 0.5 GB of the ml budget to neo4j.
- The neo4j healthcheck passes the password to `wget` as an argument, so it is visible in the container's process
  list while the probe runs (it is already in the container environment, so nothing new is exposed outside it).
- `PURCHASED` reconciliation and `verify` compare per-date counts, so a changed purchase on a date with an unchanged
  count would not be detected. This is the stated design (no natural key) and holds for re-runs on the same files.
- `prepare` was not re-run (it rewrites `data/holdout`, which ml reads); its determinism (byte-identical parquet and
  sha256) is not re-verified. A clean first start (plugin download inside the healthcheck window) was not re-run.
- Store size has grown since the measurement above, after ml wrote embeddings and analytics: 1.2 GB database and
  2.1 GB transaction logs (`make stats`, 2026-11-30).
