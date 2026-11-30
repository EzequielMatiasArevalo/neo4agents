# System diagrams

Mermaid source; renders on GitHub and in most Markdown viewers.

## 1. Components and who may touch what

```mermaid
flowchart LR
  user([User / CLI / HTTP])

  subgraph agents["agents container (no DB credentials)"]
    sup[Supervisor]
    ana[Graph analyst]
    rec[Recommender]
    fc[Forecaster]
    cri[Critic / explainer]
    cur[Curator<br/>background]
    sup -- "delegates (subagents as tools)" --> ana & rec & fc & cri
  end

  subgraph gw["gateway (guarded read/write path)"]
    tools["Whitelisted typed tools<br/>role check, validation, quotas,<br/>dedup, provenance, audit"]
    ro["Read-only Cypher guard<br/>deny-list + EXPLAIN + read tx"]
  end

  subgraph ml["ml service"]
    gds["GDS pipeline<br/>similarity, FastRP, kNN, segments"]
    recs["Recommenders + evaluation"]
    fcst["Forecasting (statsforecast)"]
    emb["Text embeddings (fastembed)"]
  end

  etl["etl (deterministic, one-shot)"]
  raw[("H&M CSVs")]
  hold[("Hold-out parquet<br/>val / test weeks")]
  claude{{Claude API}}
  mcp["neo4j-mcp (optional,<br/>read-only, for humans)"]

  subgraph neo["Neo4j Community + APOC + GDS"]
    dom[("Domain layer<br/>customers, articles,<br/>purchases, taxonomy, weekly sales")]
    der[("Derived layer<br/>similarities, embeddings, segments,<br/>forecasts, rec sets, eval runs")]
    kno[("Knowledge layer<br/>findings, insights, hypotheses,<br/>decisions, procedures")]
    ops[("Ops layer<br/>runs, tool calls, tasks, claims, cache")]
    meta[("Meta layer<br/>schema registry, templates, policies")]
  end

  user --> sup
  agents <-- "LLM calls" --> claude
  agents -- "HTTP tools" --> gw
  agents -- "HTTP tools" --> ml
  cur -- "curation tools" --> gw

  raw --> etl
  etl -- "write" --> dom
  etl --> hold
  hold -- "scoring only" --> recs

  ml -- "read" --> dom
  ml -- "write" --> der
  gw -- "read" --> dom & der
  gw -- "read / write" --> kno & ops
  gw -- "read / seed" --> meta
  mcp -. "read" .-> neo
```

## 2. One question, end to end

```mermaid
sequenceDiagram
  autonumber
  actor U as User
  participant S as Supervisor
  participant R as Recommender
  participant C as Critic
  participant G as Gateway
  participant M as ML service
  participant N as Neo4j

  U->>S: "What should customer X buy next week, and why?"
  S->>G: runs/start, search_knowledge(goal)
  G->>N: vector + full-text SEARCH over active Knowledge
  G-->>S: prior insights and procedures (ids, confidence, age)
  S->>R: delegate (objective, output format, boundaries)
  R->>G: customer_profile, search_knowledge
  R->>M: GET /recs/strategies (latest EvalRun per strategy)
  R->>M: POST /recs (strategy chosen from evidence)
  M->>N: Cypher over PURCHASED, SIMILAR_CF, vector index
  M-->>R: ranked articles with source signals
  R->>G: record_decision (strategy, BASED_ON evidence ids)
  G->>N: validate, dedup, write Decision + provenance + ToolCall
  R-->>S: recommendations + knowledge ids
  S->>C: verify and explain (clean context)
  C->>G: get_knowledge, run_template (re-check evidence)
  C->>G: review_knowledge (approve / dispute)
  C-->>S: explanation citing evidence ids
  S->>G: runs/end (tokens, tool calls)
  S-->>U: answer with reasons, confidence and sources
```

## 3. Knowledge lifecycle and background maintenance

```mermaid
stateDiagram-v2
  [*] --> proposed: record_* (validated, deduplicated)
  [*] --> active: record_finding (gateway re-runs its template and checks the number)
  proposed --> active: computed evidence, critic review, or human
  proposed --> quarantined: instruction-like text or bad run
  active --> disputed: CONTRADICTS reported
  disputed --> active: critic re-verifies
  disputed --> retracted: found wrong
  active --> superseded: new data version changes the value
  active --> expired: TTL reached without re-confirmation
  active --> quarantined: quarantine_run
  superseded --> [*]
  retracted --> [*]
  expired --> [*]
  note right of active
    Only active items are returned by search_knowledge.
    Nothing is deleted: every state stays queryable.
  end note
```

```mermaid
flowchart TB
  newdata["New week ingested<br/>(new DatasetVersion)"] --> cur["Curator pass"]
  cur --> rv["reverify_findings<br/>re-run each Finding's query template"]
  rv -- "within tolerance" --> ok["refresh last_confirmed_at<br/>and data_version"]
  rv -- "value changed" --> sup["supersede with new observed value"]
  cur --> exp["expire_stale (TTL)"]
  cur --> tasks["reopen_stale_tasks (expired leases)"]
  cur --> audit["audit_invariants<br/>(provenance, registry, evidence chains)"]
  cur --> gc["gc_ops (old tool calls, expired cache)"]

  any["Any agent"] -- "enqueue_task (idempotent dedup_key)" --> bb[("Task blackboard")]
  bb -- "claim_task (unique Claim key = atomic)" --> worker["Worker agent"]
  worker -- "complete_task (result node id)" --> bb
```
