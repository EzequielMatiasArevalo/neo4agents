## Corrections

1. **hierarchicalforecast `reconcile()` argument order was wrong.** In 1.5.3 the signature is `reconcile(Y_hat_df, tags, S_df=None, Y_df=None, level=None, intervals_method='normality', ...)`. The report's positional `reconcile(Y_hat_df, Y_df, S_df, tags, ...)` would mis-bind; call it with keywords. Also `TopDown(method='forecast_proportions')` only supports `intervals_method='bootstrap'` for intervals. Source: https://raw.githubusercontent.com/Nixtla/hierarchicalforecast/v1.5.3/hierarchicalforecast/core.py and `.../methods.py`
2. **Leiden `minCommunitySize` is not write-only.** It is a config key in `stream` and `write` modes (absent in `stats`/`mutate`). Source: https://neo4j.com/docs/graph-data-science/current/algorithms/leiden/
3. **Weighted COSINE in Node Similarity is supported** (was UNCONFIRMED): "In addition, Cosine similarity can be used in the weighted case". Removed the "fall back to JACCARD" advice. Source: https://neo4j.com/docs/graph-data-science/current/algorithms/node-similarity/
4. **dunnhumby "The Complete Journey" has no calendar dates.** `transaction_data.csv` carries integer `DAY`, `WEEK_NO`, `TRANS_TIME`. A global ordinal split and weekly series work; calendar/holiday features do not. Source: https://www.kaggle.com/datasets/frtgnn/dunnhumby-the-complete-journey?select=transaction_data.csv
5. **Instacart's Kaggle competition pages now return HTTP 404**, so the original source is not reachable there (in addition to having no calendar dates). Sources: https://www.kaggle.com/c/instacart-market-basket-analysis , https://gist.github.com/jeremystan/c3b39d947d9b88b3ccff3147dbcf6c6b
6. **H&M facts moved from secondary to primary, plus an access condition the report missed.** MAP@12 and the "7-day period immediately after the training data ends" are confirmed. Data requires signing in and accepting the competition rules, and the rules state "DATA ACCESS AND USE: Non-Commercial Purposes & Academic Research". Sources: https://www.kaggle.com/competitions/h-and-m-personalized-fashion-recommendations/overview/evaluation , `.../data` , `.../rules`
7. **H&M winning solution confirmed on the primary write-up, with one fix:** it is "various retrieval strategies + feature engineering + GBDT" using LightGBM and CatBoost *classifiers* on about 100 candidates per user, not a lambdarank ranker. Source: https://www.kaggle.com/competitions/h-and-m-personalized-fashion-recommendations/writeups/senkin13-30crmnsia-1st-place-solution
8. **"Multiple databases" is Enterprise-only** (was "cell values UNCONFIRMED"): the edition table has no CE mark for that row. Source: https://neo4j.com/docs/operations-manual/current/introduction/
9. **Cypher 25 default is a `neo4j.conf` setting, not a server behaviour.** Since 2026.02 the distributed `neo4j.conf` sets `db.query.default_language=CYPHER_25`; if the line is missing the default is Cypher 5. Added the explicit env var `NEO4J_db_query_default__language`. Sources: https://neo4j.com/docs/cypher-manual/current/queries/select-version/ , https://neo4j.com/docs/operations-manual/current/docker/ref-settings/
10. **`ConformalIntervals` length rule made exact.** 2.1.1 raises `ValueError` if any series has fewer than `2*h + 1` points, and only warns (using fewer windows) below `n_windows*h + 1`. Source: https://raw.githubusercontent.com/Nixtla/statsforecast/v2.1.1/python/statsforecast/core.py
11. **`CALL (...) { } IN TRANSACTIONS` cannot run through `driver.execute_query`.** The driver docs say such queries "will not work (use Session.run() for these)". Added to the provenance-stamping snippet. Source: https://neo4j.com/docs/api/python-driver/current/api.html
12. **Arrow is GDS Enterprise only**, and the GDS docs say the Python client "uses Arrow by default if available". The client-on-Community concern is narrowed, though still untested. Source: https://neo4j.com/docs/graph-data-science/current/installation/configure-apache-arrow-server/
13. **Vector quantization edition question resolved as far as docs go:** the vector-index page restricts only native `VECTOR` storage (block format) and puts no edition label on `vector.quantization.*`. Source: https://neo4j.com/docs/cypher-manual/current/indexes/semantic-indexes/vector-indexes/
14. **LightGBM / libgomp.** The 4.7.0 aarch64 wheel's file list contains only `lightgbm/lib/lib_lightgbm.so` (no vendored libgomp), so install `libgomp1` in the image. The LightGBM FAQ also documents an aarch64 `libgomp.so.1: cannot allocate memory in static TLS block` failure, fixed by Python package >= 4.6.0. Sources: wheel listed at https://pypi.org/pypi/lightgbm/4.7.0/json , https://raw.githubusercontent.com/microsoft/LightGBM/v4.7.0/docs/FAQ.rst
15. **TimesFM licence wording narrowed.** Only 3.0 weights are restricted ("non-commercial, non-production use"); "model weights up to version 2.5 remain Apache-2.0". Source: https://raw.githubusercontent.com/google-research/timesfm/master/README.md
16. **Upgraded to confirmed (no content change):**
    - FastAPI `lifespan` pattern: https://fastapi.tiangolo.com/advanced/events/
    - The [R1] sentence "No NBR method consistently outperforms all other methods across different datasets" is a direct quote: https://ar5iv.labs.arxiv.org/html/2109.14233
    - UP-CF@r citation (Faggioli, Polato, Aiolli, UMAP '20): https://cornac.readthedocs.io/en/stable/_modules/cornac/models/upcf/recom_upcf.html
17. **Model-catalog row reworded.** Restart loss applies to all trained models (LP/NC pipelines, GraphSAGE), not "link-prediction pipelines only". Source: https://neo4j.com/docs/graph-data-science/current/model-catalog/store/
18. **Deleted:** the claim that Ta-Feng/dunnhumby have "absolute timestamps" as a group (replaced by per-dataset facts), and the "primary Kaggle post was not retrieved" caveat.

Everything else was re-read on the cited primary source and left as it was. That covers the Docker tag, GDS and client versions, all PyPI versions and `requires_dist`, GDS procedure names and tiers, Community limits, SEARCH syntax, vector index options, TIFU-KNN hyperparameters, paper quotes, and the Chronos, statsforecast, mlforecast, utilsforecast and LightGBM APIs.

## Still unconfirmed

- GDS Python client 2.x on GDS Community (no Arrow server): docs imply Cypher fallback, but the 2.0 note "Arrow endpoint version is now checked when the client is created" was not tested against Community.
- Whether several concurrent GDS calls each get 4 threads, or share the cap of 4.
- Whether the Docker image's bundled `neo4j.conf` contains the `CYPHER_25` line (docs say the distributed conf does; the image was not inspected).
- That `NEO4J_PLUGINS` adds `dbms.security.procedures.unrestricted=gds.*`: inferred from the `config` field in `versions.json`; the entrypoint script was not read.
- Runtime compatibility of pandas 2.3.3 with numpy 2.5.5 (metadata allows it; not executed).
- Whether `python:3.13-slim` already ships `libgomp1`, and whether `lib_lightgbm.so` links OpenMP statically.
- Syntetos-Boylan-Croston cut-offs ADI 1.32 / CV² 0.49: secondary sources only (the Cardiff ORCA page is behind a bot check).
- H&M `t_dat` column name, date span (Sep 2018 to Sep 2020) and file sizes other than `articles.csv` (36.13 MB): the data preview needs login; span and column come from secondary write-ups.
- Original dunnhumby licence terms (only the Kaggle mirror's "Open Database / Database Contents" label was read). The Ta-Feng Kaggle uploader labels it CC0 but states they do not own the copyright.
- Every figure marked ESTIMATE (runtimes, heap sizes) is unmeasured.
- The FastRP customer-to-product cosine search on a bipartite graph is a design assumption, not a documented pattern; validate it on the hold-out.

---

# Recommendation + forecasting methods for the Neo4j multi-agent POC (research as of 2026-11-27, fact-checked)

Source keys in brackets resolve to URLs in the "Sources" section. `UNCONFIRMED` = not verified on a primary source. `ESTIMATE` = sizing arithmetic, not measured.

## 0. Version facts that constrain everything else

| Component | Current version (date) | Notes | Source |
|---|---|---|---|
| Neo4j Docker image | `neo4j:2026.10.2-community` (pushed 2026-11-24, amd64+arm64, ~380 MB compressed) | `latest` and `community` currently resolve to the same digest and will float; no `2026.11` tag exists yet. Pin the patch tag | [N1] |
| GDS plugin | 2026.10.2 (6 Nov 2026); `versions.json` maps Neo4j 2026.10.2 to GDS 2026.10.2 | CalVer since 2026.03; last SemVer was 2.27 | [N2][N3][N6] |
| GDS Community limits | concurrency max 4 (also the default); model catalog max 3 models; "Includes all algorithms"; no model store/publish, no Arrow import/export, no graph backup/restore, no "optimized graph implementation", no defaults/limits config | Limit follows the GDS licence, not the Neo4j edition | [N4][N5] |
| GDS model catalog | In-memory: "When Neo4j is restarted, models are no longer available in the catalog and need to be trained again"; `gds.model.store/load/delete/publish` are Enterprise | Applies to every trained model (LP/NC pipelines, GraphSAGE); in this POC only the LP pipeline | [N29][N12] |
| GDS Arrow server | Enterprise Edition only; the Python client "uses Arrow by default if available" | Community means Cypher transport only | [N39] |
| `graphdatascience` (Python client) | 2.4 (PyPI upload 2026-11-19), Python >=3.11,<3.16, GDS `>= 2.13, < 2.28, < 2026.11`, driver `>=5.26.0,<7.0.0`, `pyarrow>=26.0.1,<27` | **2.0 (18 Sep 2026) removed all untyped 1.x endpoints.** Snake_case typed API only: `gds.page_rank.stream(G, damping_factor=...)`, `gds.graph.project.native/.cypher`, `gds.pipeline.link_prediction.create`; `gds.alpha`/`gds.beta` namespaces are gone on the client | [C1][C2][C3] |
| `neo4j` Python driver | 6.4.1 (2026-10-15), Python >=3.10 | `driver.execute_query(query, parameters_=None, routing_=..., database_=None, ...)`; it cannot run `CALL {} IN TRANSACTIONS` (use `Session.run()`) | [P][C5] |
| Cypher | Since 2026.02 the distributed `neo4j.conf` sets `db.query.default_language=CYPHER_25`; if the setting is missing the default is `CYPHER_5` | Set it explicitly, or prefix `CYPHER 25`. `SEARCH` is Cypher 25 only | [N35][N38][N9] |
| Vector search | `SEARCH x IN (VECTOR INDEX name FOR vec [WHERE ...] LIMIT k) SCORE AS s` (since 2026.01; full-text `SEARCH` since 2026.09); `db.index.vector.queryNodes` **deprecated in 2026.04**; `vector.quantization.type` in `none`/`scalar`/`binary`, default `binary` since 2026.08; dimensions 1 to 4096 | Community can index `LIST<INTEGER|FLOAT>`; native `VECTOR` properties need block format (Enterprise/Aura). No edition label on quantization options | [N33][N34][N40] |
| Constraints | Uniqueness is available in CE; existence, type and key constraints are Enterprise | Use uniqueness + MERGE keys only | [N36][N38] |
| Multiple databases | Enterprise only (CE has `system` + one default database) | No separate eval database in the POC | [N38] |

Consequences:
- Pin Neo4j to `2026.10.2`: client 2.4 declares GDS `< 2026.11`. Its new `result_as_vector` needs GDS 2026.11 and produces `VECTOR` values, which Community cannot store anyway [C1][C2][N40].
- LLM-recalled and older blog examples use the removed 1.x client API. Agents and services should issue plain Cypher `CALL gds.*` through the `neo4j` driver; the server-side procedure names below are current.
- Client 2.x on Community without Arrow is UNCONFIRMED (see list above). This is another reason to prefer plain Cypher.

## (a) Graph recommenders in Neo4j

### Leak-safe projection pattern
Keep raw facts as `(:Customer)-[:PLACED]->(:Order {ts: date})-[:CONTAINS {qty}]->(:Product)`. Derive every in-memory graph through Cypher aggregation projection with a cutoff parameter. `gds.graph.project(...)` as an aggregation function is the production form; the procedure `gds.graph.project.cypher` is deprecated [N13][N14].

```cypher
// G_cp: undirected, recency-weighted bipartite graph (FastRP, PPR, Leiden, LP)
MATCH (c:Customer)-[:PLACED]->(o:Order)-[:CONTAINS]->(p:Product)
WHERE o.ts < $cutoff
WITH c, p, count(o) AS n,
     sum(0.5 ^ (toFloat(duration.inDays(o.ts, $cutoff).days) / $halfLifeDays)) AS w
WITH gds.graph.project($graphName, c, p,
  { sourceNodeLabels: 'Customer', targetNodeLabels: 'Product',
    relationshipType: 'BOUGHT', relationshipProperties: { w: w, n: n } },
  { undirectedRelationshipTypes: ['BOUGHT'] }) AS g
RETURN g.graphName, g.nodeCount, g.relationshipCount, g.projectMillis;
```
- Signature `gds.graph.project(graphName, sourceNode, targetNode, dataConfig, configuration)`, the `dataConfig` keys and `undirectedRelationshipTypes` are per [N14].
- "GDS currently only supports loading numeric properties"; the relationship property default is `Double.NaN` [N15]. Dates must be converted (e.g. epoch days) if used with `gds.graph.filter` (beta) [N37][N13].
- The parallel runtime for Cypher projection is Enterprise-only [N14], so the MATCH is single-threaded in Community. ESTIMATE: seconds for 1-2M rows.

### Method-by-method

| Method | Procedure (tier) | Projection needed | Community notes | Cost at 50k x 20k x 1-2M (ESTIMATE) |
|---|---|---|---|---|
| Cypher co-purchase / item-item CF | none | none | Popular products are supernodes; cap with `LIMIT`, a minimum co-count, and an index on `Order.ts` | ms to 100s of ms per seed; batch all-pairs in Cypher is not advisable |
| Node Similarity (Jaccard/Overlap/Cosine, all three usable weighted) | `gds.nodeSimilarity.{stream,stats,mutate,write}` and `.filtered.*` (production) [N11][N16][N17] | Bipartite, directed from the compared set outward. Item-item: project `Product -> Customer`. "time complexity O(n³) and space complexity O(n²)"; `topK` bounds memory, "running time is unaffected" [N16] | `concurrency: 4`; use `degreeCutoff`, `upperDegreeCutoff`, `topK`, `similarityCutoff` | Item-item (20k): about a minute. User-user (50k): minutes |
| FastRP embeddings | `gds.fastRP.{stream,stats,mutate,write}` (production) [N18][N12] | Undirected bipartite, weight `w` | Set `randomSeed`. Embeddings from different runs are not comparable, so refresh embeddings, kNN and vector index together | Seconds; ~36 MB per 128-dim float array for 70k nodes |
| kNN on embeddings | `gds.knn.*`, `gds.knn.filtered.*` (production) [N11][N19][N20] | Same graph; existing relationships ignored; `nodeLabels` to restrict | "scales quasi-linear"; float lists default to COSINE, normalised to [0,1]; output "always directed"; `randomSeed` requires `concurrency: 1` [N19] | Seconds |
| Personalized PageRank | `gds.pageRank.*` with `sourceNodes` = nodes, node ids, or `[[nodeId, bias], ...]`; `gds.articleRank.*` likewise (production) [N22][N23] | Undirected bipartite, or the item-item SIMILAR graph | One run per user | Fast per call; all 50k users is hours, so run on demand only |
| Link prediction pipeline | `gds.beta.pipeline.linkPrediction.*`; `addMLP`/`configureAutoTuning` are `gds.alpha.*` [N12][N26][N27][N28] | Target rel type "must be undirected"; `sourceNodeLabel`/`targetNodeLabel` restrict pairs | Beta; 3-model cap; models lost on restart; only `predict.stream`/`predict.mutate` (mutate, then `gds.graph.relationship.write` [N31]); internal split is random, not temporal | Training is minutes. Exhaustive predict (`sampleRate: 1`) is 10⁹ pairs: use approximate (`sampleRate < 1`, `topK`) |
| Community detection | `gds.leiden.*` (production, directed graphs unsupported), `gds.louvain.*`, `gds.kmeans.*`, `gds.hdbscan.*` [N11][N24][N25] | Leiden on undirected bipartite gives customer+product co-clusters; K-Means on customer FastRP gives segments | Leiden `minCommunitySize` exists in `stream` and `write` modes only [N24] | Seconds |
| Content-based | `CREATE VECTOR INDEX` + `SEARCH` [N33][N34] | none | Store as `LIST<FLOAT>`; set `vector.quantization.type: 'none'` at 20k items (default is `binary`) | ms; ~30 MB for 20k x 384 float32 |
| Topological LP functions | `gds.linkprediction.adamicAdar`, `.commonNeighbors`, `.preferentialAttachment`, `.resourceAllocation`, `.sameCommunity`, `.totalNeighbors` (production functions) [N11] | none (stored graph) | Cheap pairwise features for a re-ranker | µs to ms per pair |

Memory ESTIMATE for the 4 GB Neo4j container:
- Undirected projection of at most 1.5M distinct pairs is at most 3M adjacency entries with two double properties: well under 150 MB heap.
- FastRP 128-dim working arrays: ~110 MB.
- A 2 GB heap is comfortable; verify with `.estimate` before each run.
- GDS aborts a run only when the estimate is certain not to fit free heap; `sudo: true` bypasses the guard [N10].
- GDS runs on heap. The docs suggest shrinking page cache in favour of heap for purely analytical workloads with native projections, but say Cypher projections need "a higher page cache" and that shrinking is "not recommended" for mixed operational+analytical instances. Start write-back at roughly `250MB * writeConcurrency` page cache [N5].

### Snippets (GDS 2026.10 procedure names)

Item-item CF via Node Similarity:
```cypher
MATCH (c:Customer)-[:PLACED]->(o:Order)-[:CONTAINS]->(p:Product) WHERE o.ts < $cutoff
WITH p, c, count(o) AS n
WITH gds.graph.project($g_pc, p, c,
  {sourceNodeLabels:'Product', targetNodeLabels:'Customer', relationshipType:'BOUGHT_BY',
   relationshipProperties:{n:n}}) AS g
RETURN g.nodeCount, g.relationshipCount;

CALL gds.nodeSimilarity.write.estimate($g_pc,
  {topK:20, degreeCutoff:5, writeRelationshipType:'SIMILAR_CF', writeProperty:'score'})
YIELD requiredMemory, bytesMax;

CALL gds.nodeSimilarity.write($g_pc, {
  similarityMetric:'COSINE', relationshipWeightProperty:'n',
  topK:20, degreeCutoff:5, similarityCutoff:0.05, concurrency:4,
  writeRelationshipType:'SIMILAR_CF', writeProperty:'score'})
YIELD nodesCompared, relationshipsWritten, computeMillis, writeMillis;

// GDS write cannot add provenance, so stamp it afterwards.
// Must run in an implicit (auto-commit) transaction: session.run(), NOT driver.execute_query() [C5][N41]
MATCH (:Product)-[s:SIMILAR_CF]->(:Product) WHERE s.asOf IS NULL
CALL (s) { SET s.asOf = $cutoff, s.modelKey = $modelKey } IN TRANSACTIONS OF 20000 ROWS;
```
Config keys and metrics are per [N16]. `similarityMetric` is `JACCARD` (default), `OVERLAP` or `COSINE`; weighted Cosine is documented as supported, and weights must be >= 0.

FastRP, kNN, embeddings written back, vector index:
```cypher
CALL gds.fastRP.mutate($g_cp, {embeddingDimension:128, iterationWeights:[0.0,1.0,1.0,0.5],
  relationshipWeightProperty:'w', randomSeed:42, mutateProperty:'emb'})
YIELD nodePropertiesWritten, computeMillis;

CALL gds.knn.write($g_cp, {nodeLabels:['Product'], nodeProperties:['emb'], topK:20,
  similarityCutoff:0.5, concurrency:4,
  writeRelationshipType:'SIMILAR_EMB', writeProperty:'score'})
YIELD nodesCompared, relationshipsWritten, didConverge;

CALL gds.graph.nodeProperties.write($g_cp, [{emb:'fastrp'}], ['Customer','Product'])
YIELD propertiesWritten;

CREATE VECTOR INDEX product_fastrp IF NOT EXISTS FOR (p:Product) ON p.fastrp
OPTIONS {indexConfig:{`vector.dimensions`:128, `vector.similarity_function`:'cosine',
                      `vector.quantization.type`:'none'}};

// on-demand user -> product candidates (Cypher 25)
MATCH (c:Customer {customerId:$cid})
MATCH (p:Product)
  SEARCH p IN (VECTOR INDEX product_fastrp FOR c.fastrp LIMIT 50) SCORE AS score
RETURN p.productId AS productId, score;
```
- Sources: [N18][N19][N30][N33][N34]. The docs' own FastRP+kNN purchase example uses an undirected `BUYS` projection with a weight [N21].
- SEARCH pattern limits [N34]: one bound variable, no predicates on other pattern elements, at most one hop, one pattern part. The two-`MATCH` form above matches the docs example.
- A new vector index is `POPULATING` before it is usable; check `SHOW VECTOR INDEXES` [N33].
- Customer-to-product cosine on bipartite FastRP is a design assumption (see unconfirmed list); score it on the hold-out.
- In-memory alternative: `gds.knn.filtered.stream($g_cp, {nodeProperties:['emb'], topK:50, sourceNodeFilter:c, targetNodeFilter:'Product', seedTargetNodes:true})` [N20].

Personalized PageRank:
```cypher
MATCH (c:Customer {customerId:$cid})
CALL gds.pageRank.stream($g_cp, {sourceNodes:[c], dampingFactor:0.85, maxIterations:20,
  relationshipWeightProperty:'w', concurrency:4})
YIELD nodeId, score
WITH gds.util.asNode(nodeId) AS n, score WHERE n:Product
RETURN n.productId AS productId, score ORDER BY score DESC LIMIT 50;
// recency-biased seeds on an item-item graph: sourceNodes: [[id1, 0.6], [id2, 0.3], ...]
```

Segments:
```cypher
CALL gds.leiden.write($g_cp, {relationshipWeightProperty:'w', gamma:1.0, randomSeed:42,
  writeProperty:'communityId', minCommunitySize:20})
YIELD communityCount, modularity, nodePropertiesWritten;

CALL gds.kmeans.write($g_cp, {nodeLabels:['Customer'], nodeProperty:'emb', k:12,
  numberOfRestarts:5, initialSampler:'kmeans++', computeSilhouette:true, randomSeed:42,
  writeProperty:'segmentId'})
YIELD averageSilhouette, communityDistribution;
```
Agents can then write `(:Segment {id, label, summary, asOf})` nodes with LLM-written descriptions.

Link prediction pipeline (optional showcase):
```cypher
CALL gds.beta.pipeline.linkPrediction.create('lp');
CALL gds.beta.pipeline.linkPrediction.addNodeProperty('lp','fastRP',
  {mutateProperty:'lpEmb', embeddingDimension:64, randomSeed:42});
CALL gds.beta.pipeline.linkPrediction.addFeature('lp','hadamard',{nodeProperties:['lpEmb']});
CALL gds.beta.pipeline.linkPrediction.configureSplit('lp',
  {testFraction:0.1, trainFraction:0.3, validationFolds:3, negativeSamplingRatio:1.0});
CALL gds.beta.pipeline.linkPrediction.addLogisticRegression('lp');
CALL gds.beta.pipeline.linkPrediction.train($g_cp, {pipeline:'lp', modelName:$modelName,
  targetRelationshipType:'BOUGHT', sourceNodeLabel:'Customer', targetNodeLabel:'Product',
  metrics:['AUCPR'], randomSeed:42}) YIELD modelInfo;
CALL gds.beta.pipeline.linkPrediction.predict.stream($g_cp, {modelName:$modelName,
  sampleRate:0.5, topK:20, sourceNodeLabel:'Customer', targetNodeLabel:'Product', concurrency:4})
YIELD node1, node2, probability;
CALL gds.model.drop($modelName);   // stay under the 3-model cap
```
- Sources: [N26][N27][N28]. `topK` applies only to approximate search; `topN`/`threshold` only to exhaustive search [N28].
- Its AUCPR comes from a random edge split, so it is not a valid recommender metric. Score its predictions on the temporal hold-out like every other method.

Graph-native TIFU-KNN approximation:
```cypher
// needs materialised (c)-[:BOUGHT_AGG {w, asOf}]->(p) and
// (c)-[:SIMILAR_USER]->(n) from nodeSimilarity/kNN on the Customer -> Product graph
MATCH (c:Customer {customerId:$cid})
CALL (c) {
  MATCH (c)-[b:BOUGHT_AGG]->(p:Product) RETURN p, $alpha * b.w AS s
  UNION ALL
  MATCH (c)-[:SIMILAR_USER]->(:Customer)-[b:BOUGHT_AGG]->(p:Product)
  RETURN p, (1.0 - $alpha) * b.w / $k AS s
}
RETURN p.productId AS productId, sum(s) AS score ORDER BY score DESC LIMIT $topN;
```
This uses cosine neighbours and one decay level where the paper uses Euclidean distance and two-level decay [R2]. Label it as an approximation.

Hybrid scoring:
- The `SEARCH` docs say scores are meaningful within one result set and to "rank each source independently rather than comparing raw score values directly" [N34]. So fuse by rank, not raw score.
- Stage 1, no training: weighted reciprocal-rank fusion, `score(u,i) = Σ_s w_s / (60 + rank_s(u,i))`, over repeat/frequency, SIMILAR_CF, FastRP-kNN, PPR, text-vector and recent-popularity candidates. Tune `w_s` on the validation window.
- Stage 2, learned: a GBDT re-ranker over (user, candidate) rows, with per-source scores plus user/item statistics as features and purchases in the following week as labels.
  - LightGBM `objective='lambdarank'` or `rank_xendcg`, `lambdarank_truncation_level` (default 30) slightly above k, `eval_at=[12,20]` [F18].
  - The H&M 1st-place write-up describes exactly "various retrieval strategies + feature engineering + GBDT": about 100 candidates per user, 6 weeks train / last week valid, negative down-sampling, LightGBM and CatBoost *classifiers* [D4]. A binary-objective LightGBM is therefore an equally valid stage-2 choice.

## (b) Next-basket / next-purchase prediction

### Baselines to implement first
1. **G-TopFreq**: top-k popular items. Use a recent window (e.g. last 4 weeks before the cutoff), not all time.
2. **P-TopFreq**: each user's k most frequent past items. **GP-TopFreq**: P-TopFreq, with remaining slots filled by G-TopFreq [R1].
3. **Recency-weighted repurchase**: `score(u,i) = Σ_orders 0.5^(age/halfLife)`, the `w` above. Optionally add "due-ness" (time since last purchase relative to the user-item mean interval).
4. **TIFU-KNN** (Hu et al., SIGIR 2020) [R2]:
   - User vector = time-decayed average of basket multi-hot vectors: within-group decay `r_b`, across-group decay `r_g`, `m` groups.
   - k nearest users by Euclidean distance; prediction `P = α·u_t + (1−α)·u_n`.
   - Tuned values (paper Table 3): Instacart k=900, m=3, r_b=0.9, r_g=0.7, α=0.9; Dunnhumby k=900, m=3, r_b=0.9, r_g=0.6, α=0.2; TaFeng k=300, m=7, r_b=0.9, r_g=0.7, α=0.7; ValuedShopper k=300, m=7, r_b=1, r_g=0.6, α=0.7.
5. **UP-CF@r** (Faggioli, Polato, Aiolli, UMAP '20, "Recency Aware Collaborative Filtering for Next Basket Recommendation"): optional; Cornac ships an implementation (`cornac.models.upcf`, `recency` parameter) [R8].
6. **Item-item co-purchase CF**: `SIMILAR_CF` aggregated over the user's recent items.

```cypher
// P-TopFreq
MATCH (c:Customer {customerId:$cid})-[:PLACED]->(o:Order)-[:CONTAINS]->(p:Product)
WHERE o.ts < $cutoff
RETURN p.productId AS productId, count(o) AS freq, max(o.ts) AS last
ORDER BY freq DESC, last DESC LIMIT $k;

// G-TopFreq, recent window
MATCH (o:Order)-[:CONTAINS]->(p:Product)
WHERE o.ts >= $cutoff - duration({days:28}) AND o.ts < $cutoff
RETURN p.productId AS productId, count(*) AS n ORDER BY n DESC LIMIT $k;
```

### What the literature says
- **Li, Jullien, Ariannezhad, de Rijke, "A Next Basket Recommendation Reality Check" (arXiv 2109.14233, v2 Mar 2023; ACM TOIS)** [R1]:
  - "In many settings, deep learning-based NBR methods are outperformed by frequency-based baselines"; "repeat item recommendation is much easier"; "No NBR method consistently outperforms all other methods across different datasets."
  - Repeat ratios (Table 1): TaFeng 0.188, Dunnhumby 0.409, Instacart 0.597.
  - Adds RepR/ExplR and repeat/explore recall; uses Recall, NDCG and PHR.
- **Shao et al., "A Systematical Evaluation for Next-Basket Recommendation Algorithms" (arXiv 2209.02892)** [R3]: "the performances of deep neural approaches are inferior to those of conventional ones in most cases"; "TOP should always serve as a baseline when a new model is proposed". Compared TOP, FPMC, DREAM, Beacon, Sets2Sets, UP-CF@r, TIFUKNN, CLEA on TaFeng/Instacart/Dunnhumby.
- **TIFU-KNN reproduction (arXiv 2402.17925)** [R4]: "the reproduced model, TIFU-KNN, outperforms the baseline model, Personal Top Frequency, on various datasets and metrics."
- **Dacrema, Cremonesi, Jannach (RecSys 2019)** [R5]: of 18 neural top-n methods only 7 were reproducible, and 6 of those "can often be outperformed with comparably simple heuristic methods".
- No 2025-2026 study overturning this was found. Treat any model that does not beat GP-TopFreq and TIFU-KNN on the temporal hold-out as not worth shipping.

Method consequence of the domain:
- Grocery has a high repeat ratio. Frequency/recency dominates, so do **not** filter already-bought items, and report repeat vs explore recall separately.
- Fashion (H&M) has low repeat and fast trends: the winners "mainly generate recent popular items because fashion changing fast", and "image and text features didn't help but should be useful for cold start" [D4]. The competition metric is MAP@12 over "the 7-day period immediately after the training data ends" [D3].

### Offline evaluation protocol
- **Global temporal split** with two cutoffs: `T_val` and `T_test`, e.g. the last two weeks (H&M-style 7-day target [D3]; the winners used last week as validation [D4]). Fit and tune on `< T_val`, select on `[T_val, T_test)`, report once on `>= T_test`.
- Published NBR papers mostly split across users. [R1]: "72% users for training, 8% users for validation, and 20% users for the test set". [R2]: "randomly partitioned into 5 folds across users", predicting the last basket. Their numbers are not comparable to a temporal split.
- Why temporal: Ji et al. show that without a global timeline "all models indeed recommend future items" and that relative performance orders "become unpredictable with different amount of leaked future data" [R6]. Meng et al.: "the selection of splitting strategy can have a strong impact on the ranking of recommender systems" [R9].
- **Ground truth**: per user active in the test window, either the first basket after the cutoff (next-basket) or the union of purchases in the window (next-period; the H&M definition). Report the number of evaluated users and cold-start users separately. H&M excludes customers with no purchase in the test period [D3].
- **Metrics at k ∈ {10, 20}** (12 if H&M), over the full catalogue. Rendle: sampled metrics "do not persist relative statements, e.g., 'algorithm A is better than B', not even in expectation" [R7].
  - Recall@k = hits / |truth|
  - HitRate@k (PHR) = share of users with at least one hit
  - MAP@k = mean of Σ_j P@j·rel_j / min(|truth|, k) (identical to Kaggle's H&M formula [D3])
  - NDCG@k, binary gains, IDCG over min(|truth|, k)
  - Catalogue coverage@k = distinct recommended items / catalogue size
  - Repeat/explore split per [R1]; bootstrap confidence intervals over users
- Hidasi & Czapp (arXiv 2307.14951) document flaws spreading through "later works copying flawed evaluation setups from their predecessors" [R10].

```python
import numpy as np
def metrics_at_k(recs: dict, truth: dict, k: int, n_items: int) -> dict:
    r = h = ap = nd = 0.0; seen = set()
    for u, t in truth.items():                 # t: non-empty set of item ids
        top = recs.get(u, [])[:k]; seen.update(top)
        hits = [1 if i in t else 0 for i in top]; nh = sum(hits)
        r += nh / len(t); h += nh > 0
        ap += sum(sum(hits[:j+1]) / (j+1) for j, x in enumerate(hits) if x) / min(len(t), k)
        dcg = sum(x / np.log2(j + 2) for j, x in enumerate(hits))
        nd += dcg / sum(1 / np.log2(j + 2) for j in range(min(len(t), k)))
    n = len(truth)
    return dict(recall=r/n, hit_rate=h/n, map=ap/n, ndcg=nd/n, coverage=len(seen)/n_items)
```

### Leakage pitfalls specific to a shared, agent-maintained graph
1. **Test-period edges physically in the graph.** Any ad-hoc agent Cypher or traversal tool sees them. Load only `< T_test` into Neo4j during evaluation and keep the hold-out as Parquet inside the ML service. Community has no additional databases [N38], so there is no separate eval database.
2. **Derived artefacts computed on full data.** `SIMILAR_*` rels, FastRP embeddings, vector indexes, `communityId`/`segmentId`, popularity counters, `BOUGHT_AGG`, forecasts. Every derived element must carry `asOf` and `modelKey`, and the evaluator must refuse artefacts with `asOf > cutoff`.
3. **Agent-written knowledge.** Insights, segment summaries and "what worked" notes written after seeing test results contaminate later runs. Stamp with `runId`/`asOf` and reset between evaluations.
4. **Node-level leakage.** Products or customers first seen after the cutoff existing as nodes; attributes that encode the future (best-seller flags, lifetime totals).
5. **GDS LP pipeline's internal random split** is not temporal (see above).
6. **Tuning on the test window**, including RRF weights, half-life and `topK`.
7. **Inconsistent "exclude already purchased" filters** between methods; filters that do not apply the cutoff.
8. **Time fields differ per dataset; check before choosing.**
   - **Instacart**: no calendar dates, only `order_dow`, `order_hour_of_day` and `days_since_prior` "capped at 30" (3.4M orders, 206k users) [D1]. A global temporal split and calendar-week forecasting are impossible. The Kaggle competition URL returns 404 [D8].
   - **dunnhumby The Complete Journey**: integer `DAY` and `WEEK_NO` (plus `TRANS_TIME`), 2,500 households over two years, `transaction_data.csv` 141.74 MB [D5]. A global ordinal split and weekly series are possible; calendar/holiday features are not.
   - **H&M**: 7-day test window after the training period; data use is "Non-Commercial Purposes & Academic Research" and requires accepting the competition rules while signed in [D3]. `t_dat` and the Sep 2018 to Sep 2020 span are from secondary sources (UNCONFIRMED on primary).
   - **Online Retail II (UCI)**: `InvoiceDate` with date and time, 01/12/2009 to 09/12/2011, 1,067,371 rows, CC BY 4.0; "Many customers of the company are wholesalers" [D6].
   - **Ta-Feng**: transaction dates Nov 2000 to Feb 2001 (4 months, too short for yearly seasonality), 63.64 MB on Kaggle, labelled CC0 by an uploader who disclaims ownership [D7].
9. **Forecast evaluation.** Use rolling-origin CV only; no features using future prices or promotions; no MAPE on series with zeros.

## (c) Demand forecasting module

### Library landscape (PyPI JSON re-queried 2026-11-27 [P])

| Library | Version (upload) | Python | linux/arm64 | Verdict for a small CPU container |
|---|---|---|---|---|
| **statsforecast** | **2.1.1** (2026-07-16) | >=3.10 | manylinux aarch64 wheels cp310-cp314, 0.5 MB | **Pick.** Deps: cloudpickle, `coreforecast>=0.0.17`, numpy, `pandas<3.0.0`, scipy, `statsmodels>=0.14.5`, tqdm, `fugue>=0.9.4`, utilsforecast, threadpoolctl; no numba in `requires_dist` or in the 2.1.1 sources; 2.1.0 notes say "Deprecate Numba" [F1][F25] |
| hierarchicalforecast | 1.5.3 (2026-09-24) | >=3.10,<4 | aarch64 wheels cp310-cp314 | Add for reconciliation. Pulls matplotlib, scikit-learn, `qpsolvers[clarabel]` |
| utilsforecast | 0.2.17 (2026-10-05) | >=3.10 | pure | Metrics and `fill_gaps` |
| mlforecast | 1.1.0 (2026-07-10) | >=3.10 | pure; needs `pandas<3.0`, optuna, scikit-learn | Optional second model (global LightGBM) |
| lightgbm | 4.7.0 (2026-07-18) | >=3.10 | `manylinux2014_aarch64` wheel, 3.3 MB | For the ranker and mlforecast. Wheel ships only `lib_lightgbm.so` (no vendored libgomp): install `libgomp1`. Aarch64 static-TLS load error is fixed in >= 4.6.0 [F23] |
| neuralforecast | 3.4.0 (2026-11-24) | >=3.11 | pure, but requires `torch>=2.9.1`, `pytorch-lightning>=2.6.6`, `ray[train,tune]>=2.58.0` | Too heavy |
| darts | 0.48.1 (2026-10-16) | >=3.11 | pure; base deps include shap, pyod, xarray, statsmodels, numba | Wrapper with a larger footprint; skip |
| prophet | 1.5.0 (2026-10-05) | >=3.10 | aarch64 wheel, 11.9 MB | Per-series Stan fits; statsforecast README claims "500x faster than Prophet" (vendor claim) [F5]; not built for intermittent series |
| chronos-forecasting | 2.3.2 (2026-09-08) | >=3.10 | pure; needs `torch>=2.2,<3`, `transformers>=4.41,<6`, `accelerate` | Optional zero-shot profile |
| timesfm | 3.0.2 (2026-09-09) | >=3.10 | pure (+torch/MLX) | TimesFM 3.0 (Aug 2026) weights are under `timesfm-non-commercial-license-v1.0`, "restricted to non-commercial, non-production use"; weights up to 2.5 (200M) remain Apache-2.0 but 2.5 is listed as archived [F17]. Not recommended |

Foundation-model facts:
- **Chronos-2** (`amazon/chronos-2`, 120M parameters, Apache-2.0): max context 8192, max prediction length 1024, past and known-future covariates, "over 300 time series forecasts per second on a single A10G GPU and supporting both GPU and CPU inference"; no CPU throughput published [F14][F16]. The GitHub README also lists `autogluon/chronos-2-small` (28M) [F14].
- **Chronos-Bolt** tiny 9M / mini 21M / small 48M / base 205M (Apache-2.0): direct quantile forecasts, `device_map="cpu"` supported, "up to 250 times faster and 20 times more memory-efficient than the original Chronos models of the same size", max context 2048, max prediction length 64 [F15][F16].
- Evidence on intermittent demand is not favourable to foundation models:
  - arXiv 2610.00589 (30 Sep 2026): "On intermittent demand TimesFM-3 shows no advantage over simple benchmarks built from the history" [F19].
  - A NeurIPS 2026 workshop paper: 6 of 10 TSFM vs Croston-SBA comparisons favour the TSFM when replanning is free; with a fixed plan-change cost "all ten significantly favour Croston-SBA" [F20].
- M5 (Walmart, "around 42,000 hierarchical daily time series") was topped by "pure ML approaches"; "The LightGBM model, as well as deep neural networks, featured prominently" [F21]. That motivates the mlforecast option, not deep nets.

### Why statsforecast is the pick
- **Fast on CPU arm64, small install.** Compiled wheels; vendor claim "Fit 10 benchmark models on 1,000,000 series in under 5 min" [F5].
- **Intermittent family**: `ADIDA`, `CrostonClassic`, `CrostonOptimized`, `CrostonSBA`, `IMAPA`, `TSB(alpha_d, alpha_p)`. The README table marks them point-forecast only (no native probabilistic forecast) [F5][F25].
- **Prediction intervals**:
  - Native for `AutoARIMA`, `AutoETS`, `AutoCES`, `AutoTheta`, `MSTL`, `MFLES`, `TBATS`, `Holt`, `HoltWinters`, `Naive`, `SeasonalNaive`, `HistoricAverage`, `RandomWalkWithDrift` [F5].
  - Conformal for the rest: `from statsforecast.utils import ConformalIntervals`; `ConformalIntervals(n_windows=2, h=1, method='conformal_distribution')`, passed per model or as `forecast(..., prediction_intervals=..., level=[...])`.
  - Length rules: `n_windows >= 2`; `ValueError` if any series has fewer than `2*h + 1` points; warning (fewer windows used) below `n_windows*h + 1` [F25].
  - 2.1.0 added the `ConformalSeasonalPool` model, the `conformal_error` method and `simulate` for sample paths [F1].
- **API** (2.1.1 source [F25]):
  - `StatsForecast(models, freq, n_jobs=1, fallback_model=None, verbose=False)`
  - `forecast(h, df, X_df=None, level=None, fitted=False, prediction_intervals=None, id_col='unique_id', time_col='ds', target_col='y')`
  - `cross_validation(h, df, n_windows=1, step_size=1, test_size=None, input_size=None, level=None, fitted=False, refit=True, prediction_intervals=None, ...)`
- **Hierarchy** via hierarchicalforecast 1.5.3 [F24]:
  - `aggregate(df, spec)` returns `(Y_df, S_df, tags)`.
  - `HierarchicalReconciliation(reconcilers=[...]).reconcile(Y_hat_df, tags, S_df=None, Y_df=None, level=None, intervals_method='normality', ...)`. **Use keyword arguments.**
  - Reconcilers: `BottomUp()`, `TopDown(method='forecast_proportions'|'average_proportions'|'proportion_averages')`, `MinTrace(method='ols'|'wls_struct'|'wls_var'|'mint_shrink'|'mint_cov'|'emint')`.
  - `intervals_method` in `normality`, `bootstrap`, `permbu`, `conformal`; the last three need `Y_df`. `TopDown('forecast_proportions')` intervals work only with `bootstrap`.
- **Metrics** in `utilsforecast.losses`: `mase`, `rmsse`, `wape`, `scaled_crps`, `scaled_quantile_loss`, `coverage`, `winkler_score`, `spis`, `tweedie_deviance` and others [F27].

```python
from statsforecast import StatsForecast
from statsforecast.models import (AutoETS, AutoTheta, SeasonalNaive, HistoricAverage,
                                  CrostonSBA, TSB, ADIDA, IMAPA)
from statsforecast.utils import ConformalIntervals
from utilsforecast.preprocessing import fill_gaps   # fill_gaps(df, freq, start='per_serie', end='global')

H, LEVELS = 4, [80, 95]
y = fill_gaps(weekly_sales, freq="W-MON").fillna({"y": 0})    # columns: unique_id, ds, y
# y_smooth / y_sparse = y split by demand class (ADI / CV²); sparse series need >= 2*H+1 rows

smooth = StatsForecast(models=[AutoETS(season_length=1), AutoTheta(season_length=1),
                               SeasonalNaive(season_length=52)],
                       freq="W-MON", n_jobs=4, fallback_model=HistoricAverage())
sparse = StatsForecast(models=[CrostonSBA(), TSB(alpha_d=0.2, alpha_p=0.2), ADIDA(), IMAPA()],
                       freq="W-MON", n_jobs=4)

fc_smooth = smooth.forecast(df=y_smooth, h=H, level=LEVELS)
fc_sparse = sparse.forecast(df=y_sparse, h=H, level=LEVELS,
                            prediction_intervals=ConformalIntervals(h=H, n_windows=4))
cv = smooth.cross_validation(df=y_smooth, h=H, n_windows=4, step_size=H, level=[80])

# reconciliation (hierarchicalforecast 1.5.3): keywords, not positions
from hierarchicalforecast.utils import aggregate
from hierarchicalforecast.core import HierarchicalReconciliation
from hierarchicalforecast.methods import BottomUp, MinTrace
Y_df, S_df, tags = aggregate(df, spec)
rec = HierarchicalReconciliation(reconcilers=[BottomUp(), MinTrace(method="ols")])
Y_rec = rec.reconcile(Y_hat_df=Y_hat_df, tags=tags, S_df=S_df, Y_df=Y_fitted_df, level=[80, 90])
```

Design rules (recommendations, not sourced facts):
- **Weekly grain**, built from the graph with `date.truncate('week', o.ts)` (or `WEEK_NO` on dunnhumby). Start each series at its first sale; zero-fill after that.
- **Route by demand class**, Syntetos-Boylan-Croston: ADI 1.32, CV² 0.49 [F22, secondary only, UNCONFIRMED on the paper]. Smooth/erratic go to AutoETS/AutoTheta; intermittent/lumpy go to CrostonSBA/TSB/IMAPA with conformal intervals; history shorter than about `n_windows*h + 8` weeks goes to category-share top-down.
- **Pick the winner per class by rolling-origin CV** on `rmsse`/`mase` and `scaled_crps`/`coverage`. Clip lower bounds at 0.
- `season_length=52` needs at least two full years. With ~2 years of data use non-seasonal ETS/Theta and keep SeasonalNaive(52) only as a benchmark. [F19] independently reports classical failures "with only two seasonal cycles".
- **Hierarchy**: total -> department -> category -> product.
  - Forecast categories and above with native intervals.
  - Forecast products directly only for the top ~2-3k sellers; use `BottomUp` or `TopDown(method='forecast_proportions')` (bootstrap intervals only) for the rest.
  - Avoid `MinTrace('mint_shrink')` at 20k bottom series: an n x n covariance at 20k is about 3.2 GB (ESTIMATE). `MinTrace(method='ols')` or BottomUp are safe.
- **Optional upgrade**: mlforecast global LightGBM.
  - `objective='tweedie'`; `tweedie_variance_power` default 1.5, constraint `1.0 <= p < 2.0` [F18].
  - Conformal intervals: `from mlforecast.utils import PredictionIntervals`; `fit(df, prediction_intervals=PredictionIntervals(n_windows=4, h=4))`, then `predict(h, level=[80,95])` [F26].
  - Lag features via `mlforecast.lag_transforms` (`RollingMean`, `ExpandingStd`, `ExponentiallyWeightedMean`, `Combine`, `Offset`) [F26].

## (d) Serving ML to agents and writing predictions into the graph

### Service shape
One FastAPI container (`ml`) owns Python ML and hold-out data; Neo4j owns GDS. Agents call both through LangGraph tools.

| Endpoint | Purpose | Graph side effect |
|---|---|---|
| `GET /health`, `GET /models` | Liveness; registry read | none |
| `POST /recs/next-basket` `{customer_id, k, as_of?, strategy, persist}` | One user, on demand; strategy in `gp_topfreq`, `recency`, `tifuknn`, `hybrid_rrf`, `ranker` | optional `(:RecSet)` |
| `POST /recs/batch` | All active customers; returns `job_id` | `(:Job)`, `(:RecSet)-[:ITEM]->(:Product)` |
| `POST /forecast/demand` `{level, ids, horizon_weeks, levels, as_of?, persist}` | Read-through: return a fresh `:Forecast` from the graph if present, else compute | `(:Forecast)` |
| `POST /forecast/refresh` | Fit all levels, reconcile, write | `(:Forecast)`, `(:ModelVersion)` |
| `POST /embeddings/products/refresh` | Text embeddings into `p.textEmbedding` plus vector index | property + index |
| `POST /graph/refresh` `{cutoff}` | Runs the GDS Cypher pipeline (projection, similarity, FastRP, kNN, Leiden) | `SIMILAR_*`, `fastrp`, `communityId` with `asOf` |
| `POST /eval/run` `{cutoff, ks, methods}` | Temporal hold-out evaluation | `(:EvalRun)-[:EVALUATED]->(:ModelVersion)` |

Rules:
- Every write is idempotent (`MERGE` on a deterministic key).
- Every artefact carries `modelKey`, `asOf` (data cutoff), `createdAt`, and `horizon`/`freq` where relevant.
- Long jobs return immediately and record status on a `(:Job {id, status, startedAt, finishedAt, error})` node that any agent can poll: the graph is the blackboard.
- Every tool takes an optional `as_of`, so evaluation runs are reproducible.
- Use `driver.execute_query` for ordinary reads/writes and `session.run` for any `CALL {} IN TRANSACTIONS` batch [C5].

### Graph schema for predictions (Community-safe)
```cypher
CREATE CONSTRAINT model_key    IF NOT EXISTS FOR (m:ModelVersion) REQUIRE m.key IS UNIQUE;
CREATE CONSTRAINT forecast_key IF NOT EXISTS FOR (f:Forecast)     REQUIRE f.key IS UNIQUE;
CREATE CONSTRAINT recset_key   IF NOT EXISTS FOR (r:RecSet)       REQUIRE r.key IS UNIQUE;
CREATE CONSTRAINT evalrun_key  IF NOT EXISTS FOR (e:EvalRun)      REQUIRE e.key IS UNIQUE;
CREATE INDEX order_ts          IF NOT EXISTS FOR (o:Order)        ON (o.ts);
CREATE INDEX forecast_asof     IF NOT EXISTS FOR (f:Forecast)     ON (f.asOf);
```
- `(:ModelVersion {key, name, family, library, libraryVersion, params (JSON string), trainCutoff, trainedAt, dataFingerprint})`
- `(:Forecast {key, level, targetId, asOf, freq, horizon, ds:[date], yhat:[float], lo80:[..], hi80:[..], lo95:[..], hi95:[..], intervalMethod, createdAt, validUntil})-[:FOR]->(:Product|:Category)`, plus `-[:GENERATED_BY]->(:ModelVersion)`. Arrays keep one node per (target, asOf, model) rather than one per step.
- `(:RecSet {key, asOf, k, strategy, createdAt})-[:FOR]->(:Customer)`, `-[:GENERATED_BY]->(:ModelVersion)`, `-[:ITEM {rank, score, sources:[...], reason}]->(:Product)`. Deleting a RecSet removes a whole run.
- `(:EvalRun {key, cutoff, k, recall, ndcg, map, hitRate, coverage, nUsers, createdAt})-[:EVALUATED]->(:ModelVersion)`. Agents read this to choose a strategy per segment.

```cypher
// batch upsert of forecasts ($rows chunked 5-10k from the service)
MERGE (m:ModelVersion {key:$model.key})
  ON CREATE SET m += $model.props, m.createdAt = datetime()
WITH m
UNWIND $rows AS row
MATCH (p:Product {productId: row.targetId})
MERGE (f:Forecast {key: row.key})   // level|targetId|asOf|freq|modelKey
SET f.level='product', f.targetId=row.targetId, f.asOf=date($asOf), f.freq='W-MON', f.horizon=$h,
    f.ds=[d IN row.ds | date(d)], f.yhat=row.yhat, f.lo80=row.lo80, f.hi80=row.hi80,
    f.lo95=row.lo95, f.hi95=row.hi95, f.intervalMethod=row.intervalMethod,
    f.createdAt=datetime(), f.validUntil=date($asOf)+duration({weeks:1})
MERGE (f)-[:FOR]->(p)
MERGE (f)-[:GENERATED_BY]->(m);

// agent-side reuse: latest fresh forecast with provenance
MATCH (p:Product {productId:$pid})<-[:FOR]-(f:Forecast)-[:GENERATED_BY]->(m:ModelVersion)
WHERE f.validUntil >= date()
RETURN f {.asOf, .horizon, .ds, .yhat, .lo80, .hi80}, m {.key, .name, .libraryVersion}
ORDER BY f.asOf DESC, f.createdAt DESC LIMIT 1;
```

```python
# ml service skeleton (fastapi 0.165.0, neo4j 6.4.1)
from contextlib import asynccontextmanager
from datetime import date
from typing import Literal
from fastapi import FastAPI
from neo4j import GraphDatabase
from pydantic import BaseModel

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    yield
    app.state.driver.close()

app = FastAPI(lifespan=lifespan)

class ForecastReq(BaseModel):
    level: Literal["product", "category", "department", "total"]
    ids: list[str]; horizon_weeks: int = 4; levels: list[int] = [80, 95]
    as_of: date | None = None; persist: bool = True

@app.post("/forecast/demand")
def forecast_demand(req: ForecastReq):   # sync def: FastAPI runs it in a threadpool
    cached = read_fresh_forecasts(app.state.driver, req)      # graph first
    missing = [i for i in req.ids if i not in cached]
    fresh = fit_and_forecast(missing, req) if missing else {}
    if fresh and req.persist:
        write_forecasts(app.state.driver, fresh, req)          # UNWIND $rows, chunks of 5000
    return {"as_of": str(req.as_of or date.today()), "forecasts": {**cached, **fresh}}

# LangGraph side
from langchain_core.tools import tool
import httpx

@tool
def forecast_demand_tool(level: str, ids: list[str], horizon_weeks: int = 4) -> dict:
    """Weekly demand forecast with 80/95% intervals for products or categories.
    Reuses a fresh :Forecast from the knowledge graph when one exists."""
    return httpx.post(f"{ML_URL}/forecast/demand", timeout=120,
                      json={"level": level, "ids": ids, "horizon_weeks": horizon_weeks}).json()
```
- The `@asynccontextmanager async def lifespan(app: FastAPI)` plus `FastAPI(lifespan=lifespan)` pattern is the documented one; `on_event` is the deprecated alternative [E3].
- `tool` is exported from `langchain_core.tools` [E5].
- Agent-side package versions per PyPI [P]: langchain-core 1.8.5 (2026-11-25), langgraph 1.2.24 (2026-11-20), langchain-anthropic 1.7.13 (2026-11-25), anthropic 2.14.0 (2026-11-24), httpx 0.29.0 (2026-11-26).

Text embeddings for the content index:
- "Anthropic does not offer its own embedding model"; the docs point to "Voyage AI by MongoDB". `voyage-4-large`, `voyage-4`, `voyage-4-lite`: 32,000-token context, 1024 dims by default (256/512/2048 selectable). Keys are created in MongoDB Atlas ("AI Model APIs", exported as `VOYAGE_API_KEY`) [E1].
- The same page lists `voyage-4-nano` as an open-weight Apache-2.0 model on Hugging Face (2048 dims default), "Not available through the Atlas Embedding and Reranking API" [E1].
- For a keyless local POC, embed in the ML service with `fastembed` 0.9.1 (ONNX; `onnxruntime` 1.32.0 has cp311-cp314 aarch64 wheels, 23 MB [P]) and one of [E2]:
  - `BAAI/bge-small-en-v1.5`: 384 dims, 0.067 GB, MIT.
  - `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`: 384 dims, 0.22 GB, Apache-2.0.
- Store as `LIST<FLOAT>` in `p.textEmbedding` [N33].

## Sources

Neo4j / GDS
- [N1] https://hub.docker.com/v2/repositories/library/neo4j/tags?page_size=100&name=2026.1 (also `.../tags/latest`, `.../tags/community`, `.../tags/2026.10.2-community`)
- [N2] https://neo4j.com/docs/graph-data-science/current/installation/supported-neo4j-versions/
- [N3] https://github.com/neo4j/graph-data-science/releases
- [N4] https://neo4j.com/docs/graph-data-science/current/introduction/
- [N5] https://neo4j.com/docs/graph-data-science/current/installation/System-requirements/
- [N6] https://graphdatascience.ninja/versions.json
- [N7] https://neo4j.com/docs/graph-data-science/current/installation/installation-docker/
- [N8] https://neo4j.com/docs/operations-manual/current/docker/plugins/
- [N9] https://neo4j.com/docs/operations-manual/current/docker/ref-settings/
- [N10] https://neo4j.com/docs/graph-data-science/current/common-usage/memory-estimation/
- [N11] https://neo4j.com/docs/graph-data-science/current/operations-reference/algorithm-references/
- [N12] https://neo4j.com/docs/graph-data-science/current/operations-reference/machine-learning-references/
- [N13] https://neo4j.com/docs/graph-data-science/current/operations-reference/graph-operation-references/
- [N14] https://neo4j.com/docs/graph-data-science/current/management-ops/graph-creation/graph-project-cypher-projection/
- [N15] https://neo4j.com/docs/graph-data-science/current/management-ops/graph-creation/graph-project/
- [N16] https://neo4j.com/docs/graph-data-science/current/algorithms/node-similarity/
- [N17] https://neo4j.com/docs/graph-data-science/current/algorithms/filtered-node-similarity/ (not re-read; procedure names confirmed via [N11])
- [N18] https://neo4j.com/docs/graph-data-science/current/machine-learning/node-embeddings/fastrp/
- [N19] https://neo4j.com/docs/graph-data-science/current/algorithms/knn/
- [N20] https://neo4j.com/docs/graph-data-science/current/algorithms/filtered-knn/
- [N21] https://neo4j.com/docs/graph-data-science/2026.10/getting-started/fastrp-knn-example/
- [N22] https://neo4j.com/docs/graph-data-science/current/algorithms/page-rank/
- [N23] https://neo4j.com/docs/graph-data-science/current/algorithms/article-rank/
- [N24] https://neo4j.com/docs/graph-data-science/current/algorithms/leiden/
- [N25] https://neo4j.com/docs/graph-data-science/current/algorithms/kmeans/
- [N26] https://neo4j.com/docs/graph-data-science/current/machine-learning/linkprediction-pipelines/config/
- [N27] https://neo4j.com/docs/graph-data-science/current/machine-learning/linkprediction-pipelines/training/
- [N28] https://neo4j.com/docs/graph-data-science/current/machine-learning/linkprediction-pipelines/predict/
- [N29] https://neo4j.com/docs/graph-data-science/current/model-catalog/store/
- [N30] https://neo4j.com/docs/graph-data-science/current/management-ops/graph-write-to-neo4j/write-back-to-nodes/
- [N31] https://neo4j.com/docs/graph-data-science/current/management-ops/graph-write-to-neo4j/write-back-relationships/
- [N33] https://neo4j.com/docs/cypher-manual/current/indexes/semantic-indexes/vector-indexes/
- [N34] https://neo4j.com/docs/cypher-manual/current/clauses/search/
- [N35] https://neo4j.com/docs/cypher-manual/current/queries/select-version/
- [N36] https://neo4j.com/docs/cypher-manual/current/constraints/managing-constraints/
- [N37] https://neo4j.com/docs/graph-data-science/current/management-ops/graph-creation/graph-filter/
- [N38] https://neo4j.com/docs/operations-manual/current/introduction/
- [N39] https://neo4j.com/docs/graph-data-science/current/installation/configure-apache-arrow-server/
- [N40] https://neo4j.com/docs/cypher-manual/current/values-and-types/vector/
- [N41] https://neo4j.com/docs/cypher-manual/current/subqueries/subqueries-in-transactions/

Python clients
- [C1] https://neo4j.com/docs/graph-data-science-client/current/installation/
- [C2] https://github.com/neo4j/graph-data-science-client/releases
- [C3] https://neo4j.com/docs/graph-data-science-client/current/migration-from-1x/
- [C5] https://neo4j.com/docs/api/python-driver/current/api.html
- [P] `https://pypi.org/pypi/<package>/json`, re-queried 2026-11-27 for every package version, upload date, `requires_python`, `requires_dist` and wheel list quoted here; Python image tags from https://hub.docker.com/v2/repositories/library/python/tags?page_size=20&name=3.13-slim

Recommender research and datasets
- [R1] https://ar5iv.labs.arxiv.org/html/2109.14233 (abstract: https://arxiv.org/abs/2109.14233)
- [R2] https://ar5iv.labs.arxiv.org/html/2006.00556
- [R3] https://ar5iv.labs.arxiv.org/html/2209.02892
- [R4] https://arxiv.org/abs/2402.17925
- [R5] https://arxiv.org/abs/1907.06902
- [R6] https://arxiv.org/abs/2010.11060
- [R7] https://arxiv.org/abs/1912.02263
- [R8] https://cornac.readthedocs.io/en/stable/_modules/cornac/models/upcf/recom_upcf.html
- [R9] https://arxiv.org/abs/2007.13237
- [R10] https://arxiv.org/abs/2307.14951
- [D1] https://gist.github.com/jeremystan/c3b39d947d9b88b3ccff3147dbcf6c6b
- [D3] https://www.kaggle.com/competitions/h-and-m-personalized-fashion-recommendations/overview/evaluation , `.../data` , `.../rules`
- [D4] https://www.kaggle.com/competitions/h-and-m-personalized-fashion-recommendations/writeups/senkin13-30crmnsia-1st-place-solution
- [D5] https://www.kaggle.com/datasets/frtgnn/dunnhumby-the-complete-journey?select=transaction_data.csv
- [D6] https://archive.ics.uci.edu/dataset/502/online+retail+ii
- [D7] https://www.kaggle.com/datasets/chiranjivdas09/ta-feng-grocery-dataset
- [D8] https://www.kaggle.com/c/instacart-market-basket-analysis (HTTP 404 on 2026-11-27)

Forecasting
- [F1] https://github.com/Nixtla/statsforecast/releases
- [F5] https://raw.githubusercontent.com/Nixtla/statsforecast/v2.1.1/README.md
- [F14] https://raw.githubusercontent.com/amazon-science/chronos-forecasting/main/README.md
- [F15] https://huggingface.co/amazon/chronos-bolt-small
- [F16] https://huggingface.co/amazon/chronos-2
- [F17] https://raw.githubusercontent.com/google-research/timesfm/master/README.md
- [F18] https://lightgbm.readthedocs.io/en/stable/Parameters.html
- [F19] https://arxiv.org/abs/2610.00589
- [F20] https://neurips.cc/virtual/2026/175006
- [F21] https://en.wikipedia.org/wiki/Makridakis_Competitions
- [F22] https://orca.cardiff.ac.uk/id/eprint/65453/ (blocked; thresholds from search results only)
- [F23] https://raw.githubusercontent.com/microsoft/LightGBM/v4.7.0/docs/FAQ.rst
- [F24] https://raw.githubusercontent.com/Nixtla/hierarchicalforecast/v1.5.3/hierarchicalforecast/core.py (also `methods.py`, `utils.py`)
- [F25] https://raw.githubusercontent.com/Nixtla/statsforecast/v2.1.1/python/statsforecast/core.py (also `utils.py`, `models.py`)
- [F26] https://raw.githubusercontent.com/Nixtla/mlforecast/v1.1.0/mlforecast/forecast.py (also `conformal_prediction.py`, `lag_transforms.py`)
- [F27] https://raw.githubusercontent.com/Nixtla/utilsforecast/v0.2.17/utilsforecast/losses.py (also `preprocessing.py`)
- [E1] https://platform.claude.com/docs/en/build-with-claude/embeddings
- [E2] https://qdrant.github.io/fastembed/examples/Supported_Models/
- [E3] https://fastapi.tiangolo.com/advanced/events/
- [E5] https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/core/langchain_core/tools/__init__.py

## Recommendations for the POC

**1. Images and memory (Docker limit 8 GB / 12 CPU)**
```yaml
services:
  neo4j:
    image: neo4j:2026.10.2-community          # [N1]; do not use :latest (client 2.4 needs GDS < 2026.11 [C1])
    environment:
      NEO4J_PLUGINS: '["graph-data-science"]' # downloads the GDS jar mapped to this Neo4j version (2026.10.2) [N6][N7][N8]
      NEO4J_db_query_default__language: CYPHER_25   # do not rely on the bundled neo4j.conf [N35][N9]
      NEO4J_server_memory_heap_initial__size: 2g    # [N9]
      NEO4J_server_memory_heap_max__size: 2g
      NEO4J_server_memory_pagecache_size: 1g
    mem_limit: 4g
    volumes: ["neo4j_data:/data", "neo4j_plugins:/plugins"]   # caches the GDS jar for offline restarts [N8]
  ml:
    build: ./ml                                # FROM python:3.13-slim (arm64 available [P])
    mem_limit: 2500m
```
- `NEO4J_PLUGINS` is documented as a development convenience, "not recommended for production environments" [N8]. For a reproducible POC, bake `https://graphdatascience.ninja/neo4j-graph-data-science-2026.10.2.jar` [N6] into `/plugins` and set `NEO4J_dbms_security_procedures_unrestricted=gds.*` yourself [N9].
- GDS uses at most 4 of the 12 cores per call [N4][N5].
- Still prefix Cypher-25-only statements (`SEARCH`) with `CYPHER 25` in agent tool templates as a belt-and-braces measure.

**2. ML service `requirements.txt` (Python 3.13)**
```
fastapi==0.165.0
uvicorn==0.54.0
pydantic==2.14.4
neo4j==6.4.1
pandas==2.3.3            # statsforecast 2.1.1 (pandas<3.0.0) and mlforecast 1.1.0 (pandas<3.0); latest pandas is 3.1.1
statsforecast==2.1.1
hierarchicalforecast==1.5.3
utilsforecast==0.2.17
lightgbm==4.7.0          # re-ranker (lambdarank or binary) and optional tweedie forecaster
scikit-learn==1.9.1
scipy==1.18.1
fastembed==0.9.1         # local product-text embeddings via onnxruntime 1.32.0
# optional: mlforecast==1.1.0, graphdatascience==2.4 (needs pyarrow>=26.0.1,<27),
#           chronos-forecasting==2.3.2 (+ torch 2.15.0) behind a compose profile
```
- Versions are from [P]. pandas 2.3.3 (2025-09-29) is the last 2.x and has cp313/cp314 aarch64 wheels.
- Generate a lock with `uv pip compile` and run a smoke test; pin `numpy<2.4` if pandas 2.3.3 fails against numpy 2.5.5.
- Dockerfile: `RUN apt-get update && apt-get install -y --no-install-recommends libgomp1` (see correction 14).

**3. Graph access.** Use plain Cypher `CALL gds.*` through the `neo4j` driver in both the ML service and agent tools: `execute_query` for normal calls, `session.run` for `CALL {} IN TRANSACTIONS`. If the Python client is used, pin `graphdatascience==2.4`, use only the 2.x snake_case API [C3], and test it against Community first. Put the correct procedure names from section (a) into the agents' system prompts and tool descriptions.

**4. Recommendation stack, in build order**
1. Baselines: G-TopFreq (recent window), P-TopFreq, GP-TopFreq, recency-weighted repurchase. Cypher only.
2. TIFU-KNN: exact in the ML service with `scipy.sparse`, or the graph-native approximation in (a).
3. Graph candidates: Node Similarity item-item (`SIMILAR_CF`, weighted COSINE), FastRP 128-dim + kNN (`SIMILAR_EMB`) with embeddings written to `fastrp` and vector-indexed (`vector.quantization.type: 'none'`), on-demand personalized PageRank, text-embedding vector index for cold-start products.
4. Hybrid: weighted RRF (k0=60), weights tuned on the validation window; then a LightGBM re-ranker (`lambdarank`, or binary classifier as in the H&M winning solution [D4]) over the union of candidates.
5. Segments: Leiden co-clusters on the bipartite graph plus K-Means on customer FastRP. Agents label segments and store `(:Segment)` summaries.
6. Optional showcase: the GDS link-prediction pipeline (beta, 3-model cap, retrain after restart). Demonstrate it, but evaluate it externally and do not depend on it.

**5. Evaluation**
- Global temporal split with validation and test windows.
- Recall@k, NDCG@k, MAP@k, HitRate@k, coverage@k and repeat/explore recall over the full catalogue.
- Results written to `(:EvalRun)` nodes.
- Acceptance rule: a method ships only if it beats GP-TopFreq and TIFU-KNN on the test window.
- Enforce `asOf <= cutoff` on every derived artefact, and keep the hold-out outside Neo4j during evaluation runs (Community has a single user database [N38]).

**6. Forecasting**
- statsforecast 2.1.1, weekly grain, routed by ADI/CV².
- AutoETS/AutoTheta with native intervals for categories and smooth products; CrostonSBA/TSB/ADIDA/IMAPA with `ConformalIntervals(h=4, n_windows=4)` for intermittent products. That needs at least 9 points per series, and 17 for all four windows.
- `fallback_model=HistoricAverage()`; winner per class by `cross_validation` on RMSSE/MASE plus scaled CRPS and coverage.
- Hierarchy via hierarchicalforecast 1.5.3 with keyword arguments: `reconcile(Y_hat_df=..., tags=..., S_df=..., Y_df=..., level=[80,90])`. Use BottomUp or `MinTrace('ols')` when normality intervals are needed; `TopDown('forecast_proportions')` only with bootstrap intervals or point forecasts.
- Write `(:Forecast)` nodes with arrays, `modelKey`, `asOf`, `horizon`, `validUntil`.
- Keep Chronos-Bolt-small (48M, Apache-2.0, max horizon 64) on CPU as an optional comparison only. Do not use TimesFM 3.0 weights (non-commercial, non-production licence).

**7. Dataset constraint from this topic.** The dataset needs a global timeline for the temporal split and weekly forecasting.

| Dataset | Time field | Access / licence | Fit |
|---|---|---|---|
| H&M (Kaggle competition) | Calendar dates (secondary); 7-day test window (primary) | Must sign in and accept rules; "Non-Commercial Purposes & Academic Research" [D3] | Fashion: trend-heavy, low repeat, graph/content methods have room |
| dunnhumby Complete Journey | Integer `DAY`, `WEEK_NO` (no calendar) [D5] | Kaggle mirror labelled Open Database; 141.74 MB transactions | Grocery: repeat-heavy, small (2,500 households), weekly forecasting works without calendar features |
| Online Retail II (UCI) | `InvoiceDate` date+time, Dec 2009 to Dec 2011 [D6] | CC BY 4.0, no login, 1.07M rows | Two years of real dates; many wholesale customers, gift-ware |
| Ta-Feng | Dates, Nov 2000 to Feb 2001 [D7] | Kaggle upload labelled CC0, uploader not the owner | Only 4 months: too short for forecasting |
| Instacart | None (relative days capped at 30) [D1] | Kaggle competition page 404 [D8] | Excluded |

**8. Open questions for the user**
- Grocery (repeat-heavy: dunnhumby) or fashion (trend-heavy: H&M) domain? H&M requires accepting the competition rules on the Kaggle account behind the API key and limits use to non-commercial/academic purposes. Online Retail II is the unrestricted fallback.
- Is a second API key for embeddings (Voyage via MongoDB Atlas) acceptable, or local ONNX embeddings only?
- Forecast grain: is product-level demand needed for all ~20k products, or categories plus top sellers?
- Should the hold-out period be kept entirely out of Neo4j during evaluation? Recommended yes: Community has no second database.