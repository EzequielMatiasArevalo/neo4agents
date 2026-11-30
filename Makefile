# Run book for the neo4agents POC (docs/ARCHITECTURE.md section 8).
# Order: up -> etl -> analytics -> eval -> demo -> curate -> ingest-val -> curate -> analytics -> eval-test -> experiment.

SHELL   := /bin/sh
COMPOSE := docker compose
ETL     := $(COMPOSE) run --rm --build --quiet-build etl
AGENTS  := $(COMPOSE) exec -T agents python -m app.cli
ML_URL  := http://127.0.0.1:8001
# --fail-with-body: a refused request still exits non-zero but shows ml's {"ok": false, "error": ...}.
POST    := curl --fail-with-body -sS --max-time 3600 -H 'Content-Type: application/json' -X POST

.DEFAULT_GOAL := help
.PHONY: help up schema etl prepare load verify stats analytics eval eval-test demo curate ingest-val \
        experiment smoke test-etl test-etl-scratch mcp ps logs down reset

help: ## list the targets
	@awk -F':.*## ' '/^[a-z-]+:.*## /{printf "  %-18s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

up: ## start neo4j, apply the schema, then start ml, gateway and agents
	$(COMPOSE) up -d --wait neo4j
	$(ETL) schema
	$(COMPOSE) up -d --build --wait ml gateway agents

schema: ## apply neo4j/init/schema.cypher (idempotent)
	$(ETL) schema

etl: prepare load verify ## stage the raw files, load the train split, check the result

prepare: ## DuckDB staging: data/raw/hm -> data/import + data/holdout
	$(ETL) prepare

load: ## load the staged train split into Neo4j (idempotent)
	$(ETL) load

verify: ## row-count and integrity checks of the loaded graph
	$(ETL) verify

stats: ## Domain-layer counts and on-disk size of the database
	$(ETL) stats
	$(COMPOSE) exec -T neo4j du -sh /data/databases/neo4j /data/transactions/neo4j

analytics: ## ml: article embeddings, GDS pipeline, forecasts
	$(POST) $(ML_URL)/embeddings/articles/refresh -d '{"only_missing": true}'
	$(POST) $(ML_URL)/graph/refresh -d '{}'
	$(POST) $(ML_URL)/forecast/refresh -d '{}'

eval: ## ml: score the recommendation strategies on the validation week
	$(POST) $(ML_URL)/eval/run -d '{"split": "val"}'

eval-test: ## ml: score the test week (only after ingest-val and a new analytics run)
	$(POST) $(ML_URL)/eval/run -d '{"split": "test"}'
	$(POST) $(ML_URL)/forecast/eval -d '{"level": "product_type"}'

demo: ## agents: scripted scenario
	$(AGENTS) demo

curate: ## agents: one curator pass
	$(AGENTS) curate

ingest-val: ## append the validation week (new DatasetVersion, older findings go stale)
	$(ETL) ingest --through 2020-09-14

experiment: ## agents: KB benefit experiment, arms A and B
	$(AGENTS) experiment --arm both

smoke: ## runtime checks of the Neo4j features the research could not confirm from docs
	$(ETL) smoke

test-etl: ## ETL tests against the live stack (read-only or idempotent)
	$(COMPOSE) run --rm --build --quiet-build --entrypoint python etl -m pytest -q tests

test-etl-scratch: ## destructive ETL tests (fresh load, repair, ingest) on a throwaway Neo4j
	./scripts/etl-scratch-test.sh

mcp: ## optional read-only Neo4j MCP server on 127.0.0.1:8080
	$(COMPOSE) --profile mcp up -d neo4j-mcp

ps: ## service status
	$(COMPOSE) ps

logs: ## follow the logs of all services
	$(COMPOSE) logs -f --tail=100

down: ## stop the stack; volumes (graph, model cache) are kept
	$(COMPOSE) --profile etl --profile mcp down

reset: ## DESTRUCTIVE: stop the stack and delete the Neo4j volumes; asks for confirmation
	@printf 'This deletes the whole Neo4j database of project "neo4agents": the loaded data,\n'
	@printf 'all derived analytics and everything the agents have written. The model cache is kept.\n'
	@printf 'Type "reset" to continue: '; read answer; [ "$$answer" = "reset" ] || { echo "aborted"; exit 1; }
	$(COMPOSE) --profile etl --profile mcp down
	docker volume rm neo4agents_neo4j_data neo4agents_neo4j_logs neo4agents_neo4j_plugins
