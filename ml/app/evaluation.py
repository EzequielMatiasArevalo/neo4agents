"""Offline evaluation against the hold-out parquet (POST /eval/run) and hybrid weight tuning.

Leak guards: the split must not be inside the graph, and no current derived artefact may have
as_of after the split's cutoff. Hybrid weights are tuned on `val` only, never on `test`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from datetime import date, timedelta
from typing import Any

import pandas as pd

from .config import SPLITS, Settings
from .db import ApiError, DataVersion, Graph
from .recs import (BASE, DEFAULT_WEIGHTS, HYBRID_CANDIDATES, STRATEGIES, Ranked, check_derived,
                   fuse, hybrid_model, recommend, run_base, save_hybrid_model)

log = logging.getLogger(__name__)

LEAK_ALARM_MAP = 0.04  # ARCHITECTURE.md s3: above this, suspect leakage
TUNE_GRID = (0.0, 0.25, 0.5, 1.0, 2.0, 4.0)
TUNE_PASSES = 3

WRITE_EVAL = """
MERGE (e:EvalRun {key: $key})
SET e:Derived:Evidence, e += $props, e.created_at = datetime()"""


# --- metrics ------------------------------------------------------------------------------------

def average_precision(top: list[str], truth: set[str], k: int) -> float:
    hits, total = 0, 0.0
    for i, article_id in enumerate(top[:k], start=1):
        if article_id in truth:
            hits += 1
            total += hits / i
    return total / min(len(truth), k)


def metrics_at_k(recs: dict[str, list[str]], truth: dict[str, set[str]], k: int, n_items: int) -> dict[str, float]:
    """Kaggle MAP@k plus recall, NDCG (binary gains), hit rate and catalogue coverage."""
    ap = rec = nd = hit = 0.0
    seen: set[str] = set()
    for cid, items in truth.items():
        top = recs.get(cid, [])[:k]
        seen.update(top)
        flags = [a in items for a in top]
        n_hits = sum(flags)
        ap += average_precision(top, items, k)
        rec += n_hits / len(items)
        hit += n_hits > 0
        dcg = sum(1 / math.log2(i + 2) for i, f in enumerate(flags) if f)
        nd += dcg / sum(1 / math.log2(i + 2) for i in range(min(len(items), k)))
    n = max(len(truth), 1)
    return {"map": ap / n, "recall": rec / n, "ndcg": nd / n, "hit_rate": hit / n,
            "coverage": len(seen) / n_items}


# --- leak guards ---------------------------------------------------------------------------------

def guard(graph: Graph, split: str) -> tuple[DataVersion, date]:
    """Refuse a split that is already in the graph or derived artefacts newer than its cutoff."""
    start, _ = SPLITS[split]
    cutoff = start - timedelta(days=1)
    version = graph.data_version()
    if version.max_event_date >= start:
        raise ApiError(409, f"split {split!r} starts {start} but the graph already holds purchases "
                            f"through {version.max_event_date} ({version.id}); scoring it would leak")
    inside = graph.query("MATCH ()-[r:PURCHASED]->() WHERE r.date >= $start RETURN count(r) AS n", start=start)
    if inside[0]["n"]:
        raise ApiError(409, f"{inside[0]['n']} purchases dated on/after {start} are in the graph")
    check_derived(graph, cutoff)
    late = graph.query(
        "MATCH ()-[s:SIMILAR_CF|SIMILAR_EMB]->() WHERE s.as_of > $cutoff RETURN count(s) AS n", cutoff=cutoff)
    late += graph.query("MATCH (s:Segment) WHERE s.as_of > $cutoff RETURN count(s) AS n", cutoff=cutoff)
    late += graph.query(
        "MATCH (n:Customer|Article) WHERE n.fastrp_run_id IS NOT NULL WITH DISTINCT n.fastrp_run_id AS rid "
        "MATCH (r:AnalyticsRun {id: rid}) WHERE r.as_of > $cutoff RETURN count(r) AS n", cutoff=cutoff)
    if any(row["n"] for row in late):
        raise ApiError(409, f"derived artefacts with as_of after the cutoff {cutoff} exist")
    return version, cutoff


def load_truth(settings: Settings, split: str) -> dict[str, set[str]]:
    start, end = SPLITS[split]
    df = pd.read_parquet(settings.holdout_dir / f"{split}.parquet", columns=["t_dat", "customer_id", "article_id"])
    df = df[(df["t_dat"] >= start) & (df["t_dat"] <= end)]
    return {cid: set(group) for cid, group in df.groupby("customer_id")["article_id"]}


def _order(customer_id: str) -> str:
    return hashlib.sha256(customer_id.encode()).hexdigest()


# --- hybrid tuning -------------------------------------------------------------------------------

def _mean_map(candidates: dict[str, Ranked], weights: dict[str, float], truth: dict[str, set[str]],
              users: list[str], k: int) -> float:
    fused = fuse(candidates, weights, users, k)
    return sum(average_precision([a for a, _, _ in fused[u]], truth[u], k) for u in users) / max(len(users), 1)


def tune_weights(candidates: dict[str, Ranked], truth: dict[str, set[str]], users: list[str],
                 k: int) -> tuple[dict[str, float], float]:
    """Coordinate ascent over a small weight grid, maximising MAP@k on the tuning users."""
    weights = dict(DEFAULT_WEIGHTS)
    best = _mean_map(candidates, weights, truth, users, k)
    for _ in range(TUNE_PASSES):
        improved = False
        for name in BASE:
            for value in TUNE_GRID:
                trial = {**weights, name: value}
                if value == weights[name] or not any(trial.values()):
                    continue
                score = _mean_map(candidates, trial, truth, users, k)
                if score > best + 1e-9:
                    best, weights, improved = score, trial, True
        if not improved:
            break
    return weights, best


# --- the endpoint --------------------------------------------------------------------------------

def run_eval(graph: Graph, settings: Settings, split: str, strategies: list[str] | None, k: int,
             max_users: int | None, tune: bool | None) -> dict[str, Any]:
    if split not in SPLITS:
        raise ApiError(422, f"split must be one of {list(SPLITS)}")
    strategies = strategies or list(STRATEGIES)
    unknown = set(strategies) - set(STRATEGIES)
    if unknown:
        raise ApiError(422, f"unknown strategies {sorted(unknown)}; allowed: {list(STRATEGIES)}")
    tune = (split == "val") if tune is None else tune
    if tune and split != "val":
        raise ApiError(422, "hybrid weights are tuned on the validation week only, never on test")

    version, cutoff = guard(graph, split)
    as_of = version.max_event_date
    truth = load_truth(settings, split)
    users = sorted(truth, key=_order)[:max_users] if max_users else sorted(truth, key=_order)
    truth = {u: truth[u] for u in users}
    n_items = graph.query("MATCH (a:Article) RETURN count(a) AS n")[0]["n"]
    known = {r["customer_id"] for r in graph.query(
        "UNWIND $ids AS id MATCH (c:Customer {customer_id: id}) "
        "WHERE EXISTS { (c)-[r:PURCHASED]->() WHERE r.date <= $as_of } RETURN id AS customer_id",
        ids=users, as_of=as_of)}

    common = {"split": split, "cutoff": cutoff, "as_of": as_of, "k": k, "n_users": len(users),
              "data_version": version.id}
    results, warnings, hybrid_info = [], [], None
    for strategy in strategies:
        started = time.monotonic()
        model_key = None
        if strategy == "hybrid":
            candidates = {name: run_base(graph, name, users, as_of, HYBRID_CANDIDATES) for name in BASE}
            hybrid_info = _hybrid(graph, candidates, truth, users, k, as_of, cutoff, split, tune)
            model_key = hybrid_info["model_key"]
            fused = fuse(candidates, hybrid_info["weights"], users, k)
        else:
            fused, _ = recommend(graph, users, strategy, k, as_of)
        recs = {u: [a for a, _, _ in fused.get(u, [])] for u in users}
        scores = metrics_at_k(recs, truth, k, n_items)
        if scores["map"] > LEAK_ALARM_MAP:
            warnings.append(f"{strategy}: MAP@{k} {scores['map']:.4f} > {LEAK_ALARM_MAP}; suspect leakage")
        key = f"{split}|{strategy}|k{k}|{version.id}|n{len(users)}|{model_key or '-'}"
        graph.query(WRITE_EVAL, key=key, props={**common, **scores, "strategy": strategy,
                                                "model_key": model_key})
        results.append({"strategy": strategy, **{m: round(v, 6) for m, v in scores.items()},
                        "eval_run_key": key, "seconds": round(time.monotonic() - started, 1)})
        log.info("eval %s %s: %s", split, strategy, results[-1])
    return {**common, "cutoff": cutoff.isoformat(), "as_of": as_of.isoformat(),
            "gap_days": (cutoff - as_of).days, "users_with_history": len(known),
            "results": results, "hybrid": hybrid_info, "warnings": warnings}


def _hybrid(graph: Graph, candidates: dict[str, Ranked], truth: dict[str, set[str]], users: list[str],
            k: int, as_of: date, cutoff: date, split: str, tune: bool) -> dict[str, Any]:
    if not tune:  # only weights whose tuning labels end before this split (never the split's own labels)
        model_key, weights = hybrid_model(graph, cutoff)
        return {"model_key": model_key, "weights": weights, "tuned": False}
    # Tune on one half of the validation users and report the other half as an honest check.
    tune_users = [u for u in users if int(_order(u), 16) % 2 == 0]
    check_users = [u for u in users if int(_order(u), 16) % 2 == 1]
    weights, map_tune = tune_weights(candidates, truth, tune_users, k)
    params = {
        "k0": 60, "candidates_per_strategy": HYBRID_CANDIDATES, "tuned_on": split, "metric": f"map@{k}",
        "label_window": [d.isoformat() for d in SPLITS[split]], "grid": list(TUNE_GRID),
        "tune_users": len(tune_users), "check_users": len(check_users),
        "map_tune_half": round(map_tune, 6),
        "map_check_half": round(_mean_map(candidates, weights, truth, check_users, k), 6),
        "map_check_half_equal_weights": round(_mean_map(candidates, DEFAULT_WEIGHTS, truth, check_users, k), 6),
    }
    model_key = save_hybrid_model(graph, weights, as_of, SPLITS[split][1], params)
    log.info("hybrid tuned: %s", json.dumps({"weights": weights, **params}))
    return {"model_key": model_key, "weights": weights, "tuned": True, **params}
