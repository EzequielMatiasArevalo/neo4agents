## Corrections

Re-checked 2026-11-27 against Docker Hub/PyPI JSON APIs, the docker-neo4j entrypoint source, and the AsciiDoc sources behind the published "current" docs. Nothing was pulled or run.

1. **`ALTER DATABASE … SET DEFAULT LANGUAGE` is Enterprise-only** (was "UNCONFIRMED"). The page carries `:page-role: enterprise-edition`. Also new: `db.query.default_language` "does not affect existing databases", so in Community it must be set before the first start. https://neo4j.com/docs/operations-manual/current/database-administration/standard-databases/alter-databases/ and https://neo4j.com/docs/operations-manual/current/configuration/cypher-version-configuration/
2. **A `genai.*` env var does not reach `genai.conf`** (was "UNCONFIRMED"). The entrypoint routes only `apoc.*` to `apoc.conf`; everything else goes to `neo4j.conf`. `genai.conf` must be created by hand next to `neo4j.conf`. https://github.com/neo4j/docker-neo4j/blob/master/docker-image-src/calver/coredb/docker-entrypoint.sh and https://neo4j.com/docs/genai/plugin/current/reference/config/
3. **`SEARCH … WHERE` accepts non-literal right-hand sides** (was "docs show literals only"). The docs example uses `movie.rating >= snowWhite.rating`; the rule is only that the expression must not reference the binding variable. A `$param` on the right-hand side is still not shown. I also added pattern and predicate limits the report missed. https://neo4j.com/docs/cypher-manual/current/clauses/search/
4. **The GDS snippet was semantically wrong.** Node Similarity "compares each node that has outgoing relationships with each other such node", so on the UNDIRECTED Customer–Product projection it would also write customer–customer `SIMILAR` relationships. Fixed with a separate `REVERSE` projection. https://neo4j.com/docs/graph-data-science/current/algorithms/node-similarity/
5. **2026.10.2 release date is confirmed as 6 Nov 2026** (was inferred). The image repo has a "Publishing 2026.10.2" commit at 2026-11-06T10:12Z. The Hub tags were rebuilt on 24 Nov, so the digest has moved since release. https://github.com/neo4j/docker-neo4j-publish/commits/master/2026.10.2 and https://hub.docker.com/v2/repositories/library/neo4j/tags?page_size=100&name=2026.1
6. **GDS bundling is mostly resolved.** The GDS manual says the plugin is bundled in `products` "for both the Neo4j Enterprise Edition and Neo4j Community Edition"; the Operations Manual still hedges. https://neo4j.com/docs/graph-data-science/current/installation/neo4j-server/ and https://neo4j.com/docs/operations-manual/current/configuration/plugins/
7. **GDS licence wording was too simple.** The repo's `LICENSE.txt` is GPLv3 unless a commercial agreement applies, but the README says the distributed jar also contains closed sources and is used "under the constraints of its license". https://github.com/neo4j/graph-data-science/blob/2026.10/README.adoc
8. **`pyarrow` pin was imprecise and hides a conflict.** `graphdatascience` 2.4 needs `pyarrow>=26.0.1,<27`; the driver's optional `neo4j[pyarrow]` extra needs `pyarrow<26`. https://pypi.org/pypi/graphdatascience/json and https://pypi.org/pypi/neo4j/json
9. **GenAI providers made precise.** Identifiers are `OpenAI`, `Azure-OpenAI`, `VertexAI`, `Bedrock`, `Bedrock-Nova`, `Bedrock-Titan`. The `Bedrock` text provider "supports most Bedrock models" through the Converse API. https://neo4j.com/docs/genai/plugin/current/generate-text/
10. **Doc URLs updated.** `…/indexes/semantic-indexes/…` and `…/constraints/` now 301-redirect to `…/indexes/search-indexes/…` and `…/schema/constraints/`. The vector-index memory page is in the published manual, not only on `dev`.
11. **Driver licence** is "Apache-2.0 AND Python-2.0" on PyPI, not plain Apache-2.0. https://pypi.org/pypi/neo4j/json
12. **Additions that affect the build:**
    - `NEO4J_PLUGINS` is documented as a development convenience, "not recommended for production". https://neo4j.com/docs/operations-manual/current/docker/plugins/
    - Mounting `/conf` wipes the shipped conf directory, including its `db.query.default_language=CYPHER_25` line (entrypoint source).
    - Every `NEO4J_*` variable inside the container is written to `neo4j.conf` (entrypoint source).
    - 2026.10 has a uniqueness-constraint race for `1` versus `1.0`, fixed in the 2026.11 changelog. https://github.com/neo4j/neo4j/wiki/Neo4j-2026-changelog
    - `vector.quantization.enabled` is deprecated since 2026.06.

Everything else in the report matched the sources.

## Still unconfirmed

- What changed in 2026.10.2: there is no release-notes page (the URL redirects to the index) and no changelog heading.
- Whether the GDS and GenAI jars are physically inside the Community image. Docs say yes, and the Community tarball grew from 158 MB (5.26.0) to 246 MB (2026.10.2), but I did not list its contents. The entrypoint downloads GDS if it is absent; GenAI has no download fallback and would be skipped with a warning.
- Which GenAI plugin version ships with 2026.10.2.
- `$param` on the right-hand side of `SEARCH … WHERE`, and `SEARCH` over `LIST<FLOAT>` vectors in Community at runtime.
- Whether the APOC Extended 2026.04.0 jar loads on 2026.10.2.
- Whether a stray key in `neo4j.conf` (for example `genai.openai.baseurl` or a custom `NEO4J_FOO`) blocks startup. `server.config.strict_validation.enabled` defaults to `true`, but the docs scope it to "the neo4j settings namespace".
- APOC trigger procedures under Cypher 25, and `NEO4J_apoc_trigger_enabled` end to end. The entrypoint does write it to `apoc.conf`, which is where the docs want it.
- The 2026.11 release date, which release will be the next LTS (docs say "planned for release in November 2026" / "by the end of 2026"), and the Community aligned-to-block migration path.
- All compose, Cypher and GDS snippets below are untested.

---

# Neo4j Community Edition (late 2026): capabilities and Docker setup

Checked 2026-11-27 against primary sources. Nothing was pulled or run: every snippet is untested and must be smoke-tested. No project files were written. Where the published docs and the docs `dev` branch differ, both are cited.

## 1. Version, image, arm64

- **Latest stable is Neo4j 2026.10.2.** Docker Hub has `2026.10.2`, `2026.10.2-community` and `2026.10.2-community-trixie`, all one digest (`sha256:eedb3acecd599df040cc3eef195f7b2bc723876b12dbef87de470989a3104bf0`), plus `-ubi10` and `-enterprise` variants. `latest`, `2026`, `2026.10` and `community` currently alias the same digest. https://hub.docker.com/v2/repositories/library/neo4j/tags?page_size=100&name=2026.1
- **arm64 is supported.** Each tag carries `amd64` and `arm64` manifests; community arm64 is 377.9 MB compressed (same Hub URL). "ARM64 (such as Apple Silicon, Graviton)" is a supported CPU. https://neo4j.com/docs/operations-manual/current/installation/requirements/
- **Release dates:**
  - 2026.10.0 on 20 Oct 2026. https://neo4j.com/release-notes/database/neo4j-2026-10/
  - 2026.10.1 on about 23 Oct 2026 (APOC release date).
  - 2026.10.2 on 6 Nov 2026 (image-repo commit; APOC and GDS 2026.10.2 releases the same day). https://github.com/neo4j/docker-neo4j-publish/commits/master/2026.10.2
  - The Hub tags were re-pushed on 24 Nov 2026, so pin by digest if you need byte-level reproducibility.
- **No 2026.11 image exists yet**, but a 2026.11.0 changelog entry is drafted. https://github.com/neo4j/neo4j/wiki/Neo4j-2026-changelog
- **Versioning:** CalVer `YYYY.MM.Patch` since 2025.01; 5.26 is the current LTS line (5.26.34 on Hub). https://neo4j.com/docs/operations-manual/current/introduction/
- **Image internals** (released Dockerfile for 2026.10.2): `debian:trixie-slim` with the JDK copied from `eclipse-temurin:25`. `wget`, `jq`, `tini`, `procps` stay; `curl` is purged. Volumes `/data` and `/logs`; ports 7474, 7473, 7687. https://github.com/neo4j/docker-neo4j-publish/blob/ee28cddedce0e46411e8eb0005f6d7f71415d2c7/2026.10.2/trixie/community/Dockerfile
- **Base variants:** trixie is the default since 2026.01, `-ubi10` is the alternative, bullseye/ubi9 are unsupported from 2026.05. https://neo4j.com/docs/operations-manual/current/docker/introduction/
- **Browser:** 2026.10 bundles "Browser 2026.10.14+0". The legacy Browser is announced for removal in 2026.11.0. The default minimum password length rises from 8 to 16 after the next LTS. https://neo4j.com/release-notes/database/neo4j-2026-10/

## 2. Cypher 25 vs Cypher 5

- Cypher 25 arrived with 2025.06 and Cypher 5 is frozen; new features land only in Cypher 25. https://neo4j.com/docs/cypher-manual/current/queries/select-version/
- **Default language:** `db.query.default_language`, values `CYPHER_5` or `CYPHER_25`, built-in default `CYPHER_5`. Since 2026.02 the shipped `neo4j.conf` sets `CYPHER_25` explicitly. https://neo4j.com/docs/operations-manual/current/configuration/cypher-version-configuration/
- **The setting applies only to newly created databases.** "Changing this setting in an existing DBMS does not affect existing databases" (same URL). Set it before the first start on an empty `/data`.
- **`ALTER DATABASE … SET DEFAULT LANGUAGE` is Enterprise-only.** In Community, the fallback for an existing database is the per-query prefix. https://neo4j.com/docs/operations-manual/current/database-administration/standard-databases/alter-databases/
- **Per query:** prefix with `CYPHER 25 …` or `CYPHER 5 …`. In Docker: `NEO4J_db_query_default__language=CYPHER_25`. Check with `SHOW DATABASES YIELD name, defaultLanguage`.
- **Cypher 25-only features we care about:** the `SEARCH` clause, the `VECTOR` type, GenAI `ai.*` functions, graph types (Enterprise), and map merge with `+` (2026.10).
- **Deprecated but still working:**
  - `db.index.vector.queryNodes` / `queryRelationships`, since 2026.04. https://neo4j.com/docs/cypher-manual/current/indexes/search-indexes/vector-indexes/
  - `db.index.fulltext.queryNodes` / `queryRelationships`, "deprecated in Cypher 25 as of Neo4j 2026.10". https://neo4j.com/docs/cypher-manual/current/indexes/search-indexes/full-text-indexes/
- Procedures are tied to a Cypher version; for example `apoc.create.uuids()` was removed for Cypher 25 (select-version URL).

## 3. Community vs Enterprise

Source unless noted: the edition table at https://neo4j.com/docs/operations-manual/current/introduction/ (`main` and `dev` are identical today).

| Feature | Community | Notes |
|---|---|---|
| Range, text, point, token-lookup, composite indexes | Yes | |
| Full-text indexes | Yes | `CREATE FULLTEXT INDEX … ON EACH […]` |
| Vector indexes | Yes | HNSW on Lucene, up to 4096 dimensions, `cosine` or `euclidean` |
| Property uniqueness constraints | Yes | `REQUIRE x.p IS UNIQUE` |
| Existence, property type, key constraints | **No** | https://neo4j.com/docs/cypher-manual/current/schema/constraints/ |
| Graph types (Cypher 25, GA 2026.06) | **No** | https://neo4j.com/docs/cypher-manual/current/schema/graph-types/ |
| RBAC, property/sub-graph access control, LDAP, Kerberos | **No** | "all users have implied administrator privileges": https://neo4j.com/docs/operations-manual/current/authentication-authorization/manage-users/ |
| Multiple databases, composite DBs, clustering | **No** | Only `system` plus one default database |
| CDC | **No** | |
| Online backup/restore, store copy, incremental import | **No** | Offline dump and offline full import are available |
| Slotted runtime | Yes (default) | https://neo4j.com/docs/cypher-manual/current/planning-and-tuning/runtimes/concepts/ |
| Pipelined and parallel runtimes | **No** | |
| Block format | **No in 2026.10** | Community default is `aligned` |
| Prometheus metrics endpoint, Ops Manager | **No** | |
| APOC Core, GDS Community, GenAI plugin | Yes | |

- `CALL { … } IN [n] CONCURRENT TRANSACTIONS` has no Enterprise label and "can currently only use the slotted runtime", so it works for batched loads. https://neo4j.com/docs/cypher-manual/current/subqueries/subqueries-in-transactions/
- **Block format changes in 2026.11 (unreleased):** "Make a limited version of block format available for community edition, which also becomes the default store format." (https://github.com/neo4j/neo4j/wiki/Neo4j-2026-changelog). The dev store-formats page agrees and says `db.format` can keep `aligned`. https://github.com/neo4j/docs-operations/blob/dev/modules/ROOT/pages/database-internals/store-formats.adoc
- Do not set `db.format=block` on 2026.10 Community: "The `high_limit` and `block` formats are available for Enterprise Edition only." https://neo4j.com/docs/operations-manual/current/configuration/configuration-settings/
- **Uniqueness caveat in 2026.10:** the 2026.11 changelog fixes a "race condition that allowed semantically equal values, e.g. 1 and 1.0, to be missed by uniqueness constraint checking". Keep ID properties one type.

## 4. Vector search and the VECTOR type

- **Native `VECTOR` type** (2025.10): `vector(list, dimension, coordinateType)`, types `FLOAT`, `FLOAT32`, `INTEGER`, `INTEGER32`, `INTEGER16`, `INTEGER8` (aliases `INT32` and so on), max 4096 dimensions. https://neo4j.com/docs/cypher-manual/current/values-and-types/vector/
- **Community cannot store `VECTOR` properties in 2026.10.** "Community Edition cannot store `VECTOR` values as properties"; store embeddings as `LIST<INTEGER | FLOAT>` (same URL). The dev docs say Community gets this in 2026.11. https://github.com/neo4j/docs-cypher/blob/dev/modules/ROOT/pages/values-and-types/vector.adoc
- Returning `VECTOR` values needs driver 6.0 or later (same published URL).
- **Index options** (https://neo4j.com/docs/cypher-manual/current/indexes/search-indexes/vector-indexes/):
  - `vector.dimensions` (1–4096), `vector.similarity_function` (default `'cosine'`), `vector.hnsw.m` (16, range 1–512), `vector.hnsw.ef_construction` (100, range 1–3200).
  - `vector.quantization.type` is `'none'`, `'scalar'` or `'binary'` (new in 2026.06). **The default is `'binary'` since 2026.08** (before that `'scalar'`). `vector.quantization.enabled` is deprecated since 2026.06.
  - `vector.default_search_expansion_factor` (2026.07) defaults to 1.0 / 1.5 / 3.0 for none / scalar / binary. Above 1.0 with binary, results are rescored with full-precision vectors.
  - Current provider is `vector-2026.08`; a provider cannot be chosen in Cypher 25.
- **Since 2026.01:** multi-label indexes (`FOR (n:A|B)`) and extra filterable properties via `WITH [n.p1, n.p2]`. Allowed filter types: INTEGER, FLOAT, STRING, BOOLEAN, DATE, the date-time and time types, DURATION.
- **`SEARCH` clause** (Cypher 25 only; vector since 2026.01, full-text since 2026.09). https://neo4j.com/docs/cypher-manual/current/clauses/search/
  ```
  [OPTIONAL] MATCH pattern
    SEARCH binding_variable IN (
      VECTOR INDEX index_name
      FOR query_vector
      [WHERE ...]
      LIMIT top_k
    ) [SCORE AS score_alias]
  ```
  - A `WHERE` inside `SEARCH` filters in the index (vector only). It allows property predicates joined by `AND`, plus `IN` from 2026.06.
  - Not allowed there: `<>`, `OR`, `NOT` (except on boolean properties), string operators, type predicates, `POINT` or `VECTOR` expressions, or two same-direction predicates on one property.
  - The right-hand expression must not reference the binding variable. Other variables' properties are allowed.
  - Filter properties must be declared in the index's `WITH […]`.
  - The vector index name must be a literal (a full-text index name may be a parameter). The query vector may be a parameter.
  - The `MATCH` pattern is limited to one bound variable, one pattern part, at most one hop, and no predicates on other elements.
  - A `WHERE` outside `SEARCH` post-filters, so over-fetch with a higher inner `LIMIT`.
  - No edition label appears on the page; verify in Community at runtime.
- Changes made within a transaction are not visible to the index in that transaction.
- **Memory:** vector indexes live in the OS filesystem cache, not the Neo4j page cache. Estimate `4 bytes × dims × count` for full precision (÷4 scalar, ÷32 binary) plus `8 bytes × count × M` for the HNSW graph. https://neo4j.com/docs/operations-manual/current/performance/vector-index-memory-configuration/

## 5. GenAI plugin

- **It is listed for Community.** "Both Neo4j Community Edition (CE) and Enterprise Edition (EE) come with a range of pre-installed products, such as Gen AI, Bloom, and Graph Data Science in the _products_ directory, and the APOC Core jar file in the _labs_ directory." https://neo4j.com/docs/operations-manual/current/configuration/plugins/
- Enable with `NEO4J_PLUGINS='["genai"]'`. The entrypoint copies `/var/lib/neo4j/products/neo4j-genai-plugin-*.jar` and sets `dbms.security.procedures.unrestricted=genai.*,ai.*`. There is no download fallback for this plugin. https://github.com/neo4j/docker-neo4j/blob/master/docker-image-src/calver/coredb/neo4j-plugins.json
- **Functions and procedures (Cypher 25)** (https://neo4j.com/docs/genai/plugin/current/reference/functions-procedures/):
  - `ai.text.embed(resource, provider, configuration = {}) :: VECTOR` and the procedure `ai.text.embedBatch` (2025.11).
  - `ai.text.completion` (2025.11), `ai.text.chat` (2025.12), `ai.text.structuredCompletion` (2026.02).
  - `ai.text.aggregateCompletion` (2026.03), `ai.text.tokenCount` and `ai.text.chunkByTokenLimit` (2026.04), `ai.file.embedBatch` (2026.05), `ai.image.embed` (2026.06).
  - `genai.vector.encode` / `encodeBatch` are deprecated since 2025.11. https://neo4j.com/docs/genai/plugin/current/reference/changelog/
- **Providers:** OpenAI, Azure OpenAI, Vertex AI, Amazon Bedrock. **There is no Anthropic API provider.** Embeddings support OpenAI, Azure OpenAI, Vertex AI and Bedrock Titan only. Claude is reachable from Cypher only indirectly through the `Bedrock` text provider. https://neo4j.com/docs/genai/plugin/current/ and https://neo4j.com/docs/genai/plugin/current/generate-text/
- `genai.openai.baseurl` (2025.12) and `genai.azure.openai.baseurl` (2026.04) live in `genai.conf`, which is "not created automatically". A `NEO4J_genai_*` env var lands in `neo4j.conf` instead, so supply `genai.conf` through a mounted conf directory. https://neo4j.com/docs/genai/plugin/current/reference/config/
- **Community caveat:** `ai.text.embed` returns `VECTOR`, so store it with `CALL db.create.setNodeVectorProperty(n, 'embedding', toFloatList(vector))`. https://neo4j.com/docs/genai/plugin/current/embeddings/

## 6. APOC

- **APOC Core 2026.10.2** (Apache-2.0, released 6 Nov 2026) is bundled in `$NEO4J_HOME/labs`. "Make sure that the year and month of the APOC version match those of the Neo4j version. Patch numbers do not need to match." https://neo4j.com/docs/apoc/current/installation/ and https://neo4j.github.io/apoc/versions.json
- Enable with `NEO4J_PLUGINS='["apoc"]'`; the jar is copied from `/var/lib/neo4j/labs/apoc-*-core.jar` inside the image.
- `NEO4J_apoc_*` env vars are written to `apoc.conf`, e.g. `NEO4J_apoc_export_file_enabled=true`, `NEO4J_apoc_import_file_enabled=true`, `NEO4J_apoc_import_file_use__neo4j__config=true`.
- **Triggers are a CDC substitute.** Set `apoc.trigger.enabled=true` in `apoc.conf`, then call `apoc.trigger.install(databaseName, name, statement, selector, config)` in a `system` database session. https://neo4j.com/docs/apoc/current/background-operations/triggers/
  - Phases are `before` (default), `after`, `afterAsync` (preferred), `rollback`.
  - Installation is eventually consistent (`apoc.trigger.refresh`, default 60000 ms). `apoc.trigger.list()` shows what is active.
  - The `after` phase cannot modify entities.
- **APOC Extended is lagging.** Its newest CalVer release is 2026.04.0 (5 May 2026), and its `versions.json` maps Neo4j 2026.10.2 to that jar, which breaks the year/month rule. The Operations Manual calls it a "Labs project". https://github.com/neo4j-contrib/neo4j-apoc-procedures/releases and https://neo4j-contrib.github.io/neo4j-apoc-procedures/versions.json

## 7. Graph Data Science

- **GDS 2026.10.2 pairs with Neo4j 2026.10.2** (https://graphdatascience.ninja/versions.json). GDS moved to CalVer at 2026.03; before that 2.27 mapped to Neo4j 2026.02. https://neo4j.com/docs/graph-data-science/current/installation/supported-neo4j-versions/
- Enable with `NEO4J_PLUGINS='["graph-data-science"]'`. The entrypoint uses `/var/lib/neo4j/products/neo4j-graph-data-science-*.jar` if present, otherwise downloads the 70 MB jar, and sets `unrestricted=gds.*`.
- **Licence:** the GDS repo's `LICENSE.txt` is GPLv3 unless a commercial agreement applies. The README adds that the distributed jar includes closed sources and is used "under the constraints of its license". https://github.com/neo4j/graph-data-science/blob/2026.10/LICENSE.txt and https://github.com/neo4j/graph-data-science/blob/2026.10/README.adoc
- **Community limits** (https://neo4j.com/docs/graph-data-science/current/introduction/):
  - "Includes all algorithms."
  - Concurrency is capped at 4 cores. This depends on the GDS licence, not the Neo4j edition. https://neo4j.com/docs/graph-data-science/current/installation/System-requirements/
  - The model catalog holds at most 3 models.
  - No model persistence to disk, model publishing, graph backup/restore, Arrow import/export, optimised in-memory graph, or configurable defaults and limits.
- **Production-tier algorithms:** FastRP, HashGNN, Node2Vec, kNN, Filtered kNN, Node Similarity, Filtered Node Similarity, Louvain, Leiden, Label Propagation, WCC, PageRank, ArticleRank, K-Means, HDBSCAN. https://neo4j.com/docs/graph-data-science/current/operations-reference/algorithm-references/
- **Beta:** GraphSAGE (`gds.beta.graphSage.*`). The newer unsupervised and supervised GraphSAGE variants are "only available on Aura Graph Analytics". https://neo4j.com/docs/graph-data-science/current/machine-learning/node-embeddings/graphsage/
- **ML pipelines** (https://neo4j.com/docs/graph-data-science/current/operations-reference/machine-learning-references/):
  - Beta: link prediction and node classification (`gds.beta.pipeline.linkPrediction.*`, `gds.beta.pipeline.nodeClassification.*`). Link prediction has `predict.mutate` and `predict.stream` only, no `predict.write`.
  - Alpha: node regression, MLP (`addMLP`), auto-tuning (`configureAutoTuning`).
  - Each trained model counts toward the 3-model cap.
- **Python client `graphdatascience` 2.4** (19 Nov 2026, Apache-2.0): Python `>=3.11,<3.16`, `neo4j>=5.26.0,<7.0`, `pyarrow>=26.0.1,<27`, `pandas>=2.0,<4`. https://pypi.org/pypi/graphdatascience/json
  - Supports GDS `>= 2.13, < 2.28, < 2026.11`, so it covers 2026.10.x. https://neo4j.com/docs/graph-data-science-client/current/installation/
  - **2.x is a breaking change from 1.x:** snake_case names, no `alpha`/`beta` prefixes, typed results. Examples: `gds.graph.project.native(...)`, `gds.fast_rp.write(G, write_property=..., embedding_dimension=...)`, `gds.pipeline.link_prediction.create`. `gds.run_cypher(q, auto_commit=True)` is needed for `CALL { … } IN TRANSACTIONS`. https://neo4j.com/docs/graph-data-science-client/current/migration-from-1x/
- **Python driver `neo4j` 6.4.1** (15 Oct 2026), Python ≥ 3.10, licence "Apache-2.0 AND Python-2.0". Its optional `pyarrow` extra requires `pyarrow<26`, which conflicts with `graphdatascience` 2.4. https://pypi.org/pypi/neo4j/json

## 8. Docker mechanics

- **Env var naming:** prefix `NEO4J_`, `.` becomes `_`, `_` becomes `__`. https://neo4j.com/docs/operations-manual/current/docker/ref-settings/
- **Env vars override everything**, including plugin defaults. If you set `NEO4J_dbms_security_procedures_unrestricted` yourself, list every plugin (`apoc.*,gds.*,genai.*,ai.*`) or leave it unset. https://github.com/neo4j/docker-neo4j/blob/master/docker-image-src/calver/coredb/docker-entrypoint.sh
- **Every `NEO4J_*` variable becomes a config line**, except the control variables such as `NEO4J_AUTH`, `NEO4J_PLUGINS`, `NEO4J_ACCEPT_LICENSE_AGREEMENT`, `NEO4J_DEBUG`, `NEO4J_EDITION` and `*_FILE` (same source). Do not `env_file` a shared `.env` into the neo4j service.
- `NEO4J_server_jvm_additional` appends instead of replacing (same source).
- **Mounting `/conf` replaces the shipped conf directory** (`rm -rf conf/*`, then copy; same source). You lose the shipped `db.query.default_language=CYPHER_25` unless you set it yourself.
- **`NEO4J_PLUGINS` is a development convenience**, "not recommended for production environments". https://neo4j.com/docs/operations-manual/current/docker/plugins/
- **Auth:** `NEO4J_AUTH=neo4j/<password>`; the username must be `neo4j`, minimum 8 characters, and the password cannot be `neo4j`. It "does not override the existing authentication" on an existing `/data`. `NEO4J_AUTH_FILE` works with Docker secrets. https://neo4j.com/docs/operations-manual/current/docker/introduction/ and https://neo4j.com/docs/operations-manual/current/docker/docker-compose-standalone/
- `/import` is wired to `server.directories.import` automatically when mounted, and `/plugins` likewise.
- **Memory:**
  - Docker default page cache is 512M; heap is heuristic if unset (entrypoint source).
  - Set `server.memory.heap.initial_size` equal to `max_size`. https://neo4j.com/docs/operations-manual/current/performance/memory-configuration/
  - `dbms.memory.transaction.total.max` "defaults to 70% of the heap size limit".
  - `neo4j-admin server memory-recommendation --memory=4g --docker` prints ready-made env vars and recommends `-XX:+ExitOnOutOfMemoryError`. https://neo4j.com/docs/operations-manual/current/docker/operations/
  - GDS projections and algorithm state live on the heap.
- **Healthcheck:** the standalone compose docs have none. The clustering tutorial uses `wget --no-verbose --tries=1 --spider localhost:7474 || exit 1`. https://neo4j.com/docs/operations-manual/current/tutorial/tutorial-clustering-docker/
- **Backup in Community is offline only**, with the database stopped. `neo4j/neo4j-admin:2026.10.2` exists for arm64. https://neo4j.com/docs/operations-manual/current/docker/dump-load/
  ```
  docker run --rm -v <data>:/data -v <backups>:/backups neo4j/neo4j-admin:2026.10.2 \
    neo4j-admin database dump neo4j --to-path=/backups
  ```
- Usage reporting is on by default (`dbms.usage_report.enabled=true`).

## 9. Licensing (GPLv3)

"Neo4j Community Edition is an open source product licensed under GPLv3"; Enterprise "requires a commercial license" (https://github.com/neo4j/neo4j/blob/2026.10.2/README.asciidoc). The licensing page lists "Neo4j Community Edition (GPL v3)" among developer offerings that are "generally provided for free and internal, non-production use", and says the linked licences define the permitted usage (https://neo4j.com/licensing/). The Enterprise image refuses to start without `NEO4J_ACCEPT_LICENSE_AGREEMENT=yes|eval` (entrypoint source).

APOC Core, APOC Extended and the GDS Python client are Apache-2.0. The Python driver is Apache-2.0 AND Python-2.0. GDS is covered in section 7.

My reading, not legal advice and not stated by any Neo4j source I found: GPLv3 copyleft triggers on distributing Neo4j or derivative works, not on network use, so agent code talking over Bolt through the driver should be a separate work. Obligations would arise if we redistribute an image that bakes in Neo4j or GDS, or ship custom server-side Java plugins. Referencing the official image from `docker-compose.yml` avoids redistribution.

## Recommendations for the POC

1. **Pin `neo4j:2026.10.2-community`**, optionally with `@sha256:eedb3acecd599df040cc3eef195f7b2bc723876b12dbef87de470989a3104bf0` (the multi-arch digest as of 24 Nov 2026). Do not use `latest` or `2026`: 2026.11 will switch the Community default store format to block and remove the legacy Browser.
2. **Plugins:** `NEO4J_PLUGINS='["apoc","graph-data-science","genai"]'`. Skip `apoc-extended`, because no build matches 2026.10. `genai` is optional: it is unusable without OpenAI, Azure, Vertex or Bedrock credentials.
3. **Cypher 25 as default, set before the first start on an empty volume.** Community cannot `ALTER DATABASE` afterwards. Use `SEARCH` rather than the deprecated `db.index.*.query*` procedures. Have the tool layer prefix `CYPHER 25` on queries that need it, or assert `SHOW DATABASES YIELD name, defaultLanguage` at startup.
4. **Embeddings as `LIST<FLOAT>`,** computed in Python or by GDS FastRP. Keep Claude calls in LangGraph. Put the write path behind one helper so a later move to `VECTOR` is a one-line change.
5. **Compensate for Community gaps in the agent tool layer:**
   - Only uniqueness constraints exist, so validate with Pydantic and have a curator agent run data-quality queries. Keep each ID property one type.
   - No RBAC: every DB user is an admin, so scope writes in the tools.
   - No CDC: use APOC `afterAsync` triggers or explicit audit nodes.
   - One database: separate domain data from agent memory by labels.
   - No online backup: stop and dump, or use `apoc.export.*`.
6. **GDS:** keep `concurrency` at 4 or below, hold at most 3 trained models (retrain after restart, since nothing persists), re-project graphs after restart, and call `.estimate` before large projections.
7. **Python (3.12 or 3.13):** `neo4j==6.4.1`, `graphdatascience==2.4`. Write against the 2.x snake_case API; do not install `neo4j[pyarrow]`.

**Compose service** (4 GB container; the memory split is my sizing, not doc output: 2G heap, 1G page cache, about 1G left for JVM native memory and Lucene):

```yaml
services:
  neo4j:
    image: neo4j:2026.10.2-community
    ports: ["7474:7474", "7687:7687"]
    environment:            # list vars explicitly; no env_file (every NEO4J_* becomes a config key)
      NEO4J_AUTH: neo4j/${NEO4J_PASSWORD:?set in .env}
      NEO4J_PLUGINS: '["apoc","graph-data-science","genai"]'
      NEO4J_db_query_default__language: CYPHER_25   # only effective when the database is first created
      NEO4J_server_memory_heap_initial__size: 2G
      NEO4J_server_memory_heap_max__size: 2G
      NEO4J_server_memory_pagecache_size: 1G
      NEO4J_dbms_memory_transaction_total_max: 1G
      NEO4J_server_jvm_additional: "-XX:+ExitOnOutOfMemoryError"
      NEO4J_apoc_export_file_enabled: "true"
      NEO4J_apoc_import_file_enabled: "true"
      NEO4J_apoc_import_file_use__neo4j__config: "true"
      NEO4J_apoc_trigger_enabled: "true"
      NEO4J_dbms_usage__report_enabled: "false"
      # do NOT set NEO4J_dbms_security_procedures_unrestricted (it would clobber plugin defaults)
    volumes:
      - neo4j_data:/data
      - neo4j_logs:/logs
      - neo4j_plugins:/plugins
      - ./data/import:/import:ro     # create the host folder first
    mem_limit: 4g
    cpus: 6
    healthcheck:
      # docs pattern (cheap liveness):
      test: ["CMD-SHELL", "wget --no-verbose --tries=1 --spider localhost:7474 || exit 1"]
      # stricter alternative (Bolt + auth; starts a JVM each probe):
      # test: ["CMD-SHELL", "cypher-shell -u neo4j -p \"$${NEO4J_AUTH#neo4j/}\" 'RETURN 1' || exit 1"]
      interval: 10s
      timeout: 10s
      retries: 20
      start_period: 60s
    restart: unless-stopped

  neo4j-init:   # one-shot schema bootstrap
    image: neo4j:2026.10.2-community
    depends_on: { neo4j: { condition: service_healthy } }
    entrypoint: ["cypher-shell", "-a", "bolt://neo4j:7687", "-u", "neo4j", "-p", "${NEO4J_PASSWORD}", "-f", "/init/schema.cypher"]
    volumes: ["./neo4j/init:/init:ro"]
    restart: "no"

volumes: { neo4j_data: {}, neo4j_logs: {}, neo4j_plugins: {} }
```

After the first start, verify with `RETURN apoc.version(), gds.version();`, `SHOW DATABASES YIELD name, defaultLanguage;` and `SHOW VECTOR INDEXES YIELD name, state, indexProvider;`.

**Schema** (Community-safe; set `384` to your embedding model's dimension):

```cypher
CREATE CONSTRAINT customer_id IF NOT EXISTS FOR (c:Customer) REQUIRE c.customerId IS UNIQUE;
CREATE CONSTRAINT product_id  IF NOT EXISTS FOR (p:Product)  REQUIRE p.productId  IS UNIQUE;
CREATE CONSTRAINT order_id    IF NOT EXISTS FOR (o:Order)    REQUIRE o.orderId    IS UNIQUE;
CREATE INDEX order_ts IF NOT EXISTS FOR (o:Order) ON (o.orderedAt);
CREATE FULLTEXT INDEX product_text IF NOT EXISTS
  FOR (p:Product) ON EACH [p.name, p.description]
  OPTIONS { indexConfig: { `fulltext.analyzer`: 'english' } };
CREATE VECTOR INDEX product_text_emb IF NOT EXISTS
  FOR (p:Product) ON p.textEmbedding
  WITH [p.categoryId, p.price]
  OPTIONS { indexConfig: {
    `vector.dimensions`: 384,
    `vector.similarity_function`: 'cosine',
    `vector.quantization.type`: 'none'   // default is 'binary' since 2026.08; 'none' is fine at POC scale
  }};
```

**Filtered vector search and full-text search:**

```cypher
CYPHER 25
MATCH (p:Product)
  SEARCH p IN (
    VECTOR INDEX product_text_emb          // index name must be a literal
    FOR $queryEmbedding
    WHERE p.categoryId = 12 AND p.price < 50.0   // a $param here is plausible but not shown in the docs
    LIMIT 10
  ) SCORE AS score
RETURN p.productId, p.name, score;

CYPHER 25
MATCH (p:Product)
  SEARCH p IN ( FULLTEXT INDEX product_text FOR $q LIMIT 10 ) SCORE AS score
RETURN p.productId, p.name, score;
```

**GDS recommendation flow** (procedure names confirmed for 2026.10; `properties: 'weight'` assumes every `PURCHASED` has a numeric `weight`):

```cypher
// (a) embeddings on the undirected bipartite graph
CALL gds.graph.project('purchases', ['Customer','Product'],
  { PURCHASED: { orientation: 'UNDIRECTED', properties: 'weight' } });
CALL gds.fastRP.mutate('purchases', { embeddingDimension: 128, relationshipWeightProperty: 'weight',
  randomSeed: 42, mutateProperty: 'emb', concurrency: 4 });
CALL gds.graph.nodeProperties.write('purchases', ['emb'], ['Product']);

// (b) product-product similarity: reverse the relationship so products are the source nodes
CALL gds.graph.project('boughtBy', ['Customer','Product'], { PURCHASED: { orientation: 'REVERSE' } });
CALL gds.nodeSimilarity.write('boughtBy', { topK: 10, similarityCutoff: 0.1,
  writeRelationshipType: 'SIMILAR', writeProperty: 'score', concurrency: 4 });
CALL gds.graph.drop('boughtBy');

// next-purchase: gds.beta.pipeline.linkPrediction.create / addNodeProperty / addFeature /
//   configureSplit / addLogisticRegression / train / predict.mutate
```

**Check before building on them:**
- That the GDS and GenAI jars are in the Community image (look for "Installing Plugin … from /var/lib/neo4j/products/…" in the start-up log).
- `SEARCH … WHERE` with parameters and with `LIST<FLOAT>` vectors in Community.
- `NEO4J_apoc_trigger_enabled` enabling triggers, and `apoc.trigger.install` under Cypher 25.
- The `neo4j-init` entrypoint override, and whether HTTP-port health precedes Bolt readiness (if so, use `restart: on-failure`).
- That FastRP output written by GDS is accepted by a vector index as `LIST<FLOAT>`.
- The 2026.11 release date, whether it is the next LTS, and how aligned-to-block migration works in Community.