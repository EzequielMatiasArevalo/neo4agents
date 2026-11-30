# etl

One-shot loader of the Domain layer (contract: `docs/ARCHITECTURE.md` sections 3 and 4.1). Not an agent and not
a long-running service: it runs under the compose profile `etl` through the Makefile.

```
python -m etl schema                    # apply neo4j/init/schema.cypher (all IF NOT EXISTS)
python -m etl prepare                   # DuckDB: data/raw/hm -> data/import + data/holdout + manifest.json
python -m etl load                      # schema, then MERGE the train split up to 2020-09-07 (idempotent)
python -m etl ingest --through DATE     # append hold-out purchases and whole weeks up to DATE (<= 2020-09-21)
python -m etl verify                    # graph == staged files up to the current max_event_date
python -m etl smoke                     # runtime checks of Neo4j features the docs could not confirm
python -m etl stats                     # DatasetVersions and Domain-layer counts
```

Make targets: `make schema | prepare | load | etl | verify | ingest-val | smoke | stats`.

- Sample: customers whose `customer_id` ends in a hex pair below `SAMPLE_HEX_MAX` (default `0d`). All articles.
- Split: train 2019-09-07..2020-09-07 (graph), val 2020-09-08..14 and test 2020-09-15..21 (`data/holdout/*.parquet`).
- Weekly sales: from the full transaction file, Monday weeks from 2018-09-24, zero-filled, per product type,
  department, index group and total; a week enters the graph once its Sunday is not after `max_event_date`.
- Ids are strings; `article_id` keeps its leading zero. `PURCHASED` has no natural key, so purchases are reconciled
  per date (a date whose count differs from the staged rows is replaced in one transaction).

Configuration (environment, set by `docker-compose.yml`): `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`,
`NEO4J_DATABASE`, `SAMPLE_HEX_MAX`, `DATA_DIR` (`/data`), `SCHEMA_FILE` (`/schema/schema.cypher`).

## Tests

- `make test-etl`: unit tests, the staged files and the loaded graph on the shared stack (read-only or idempotent).
- `make test-etl-scratch`: fresh load, repair, ingest of the validation and test weeks against a throwaway Neo4j
  container (`scripts/etl-scratch-test.sh`); the shared database is never touched.
