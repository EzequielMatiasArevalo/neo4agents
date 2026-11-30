#!/bin/sh
# Destructive ETL tests (fresh load, repair, ingest) against a throwaway Neo4j container on the
# compose network. The shared neo4j service and its volumes are never touched.
# Needs about 2 GB of free Docker memory for a few minutes and the staged files from `make prepare`.
set -eu
cd "$(dirname "$0")/.."

NAME=neo4agents-etl-scratch
IMAGE=neo4j:2026.10.2-community
# Throwaway credentials, passed through the environment so they never appear on a command line.
NEO4J_PASSWORD="scratch-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
NEO4J_AUTH="neo4j/$NEO4J_PASSWORD"
export NEO4J_PASSWORD NEO4J_AUTH

cleanup() { docker rm -f -v "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup

docker run -d --name "$NAME" --network neo4agents_default --memory 2g \
  -e NEO4J_AUTH \
  -e NEO4J_db_query_default__language=CYPHER_25 \
  -e NEO4J_server_memory_heap_initial__size=1G \
  -e NEO4J_server_memory_heap_max__size=1G \
  -e NEO4J_server_memory_pagecache_size=512M \
  "$IMAGE" >/dev/null

# The etl service takes NEO4J_PASSWORD from this shell (it overrides .env); tests wait for Bolt.
docker compose run --rm --build --quiet-build --no-deps \
  -e NEO4J_URI="bolt://$NAME:7687" -e ETL_SCRATCH=1 \
  --entrypoint python etl -m pytest -q -s tests/test_scratch.py
