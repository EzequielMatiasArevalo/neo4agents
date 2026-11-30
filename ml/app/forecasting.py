"""Weekly demand forecasting with statsforecast (POST /forecast/*, GET /series).

Series come from WeeklySales in the graph (bounded by the current max_event_date). Each series is
routed by demand class (Syntetos-Boylan-Croston: ADI 1.32), the winning model per (level, class)
is chosen by rolling-origin cross-validation (mean MASE, then WAPE), and the winner forecasts
with 80/95 % intervals (native for smooth models, conformal for intermittent ones), clipped at 0.
"""

from __future__ import annotations

import json
import logging
import time
import warnings
from dataclasses import dataclass
from datetime import date, timedelta
from functools import partial
from typing import Any

import numpy as np
import pandas as pd
import statsforecast
from statsforecast import StatsForecast
from statsforecast.models import ADIDA, TSB, AutoETS, AutoTheta, CrostonSBA, HistoricAverage, SeasonalNaive
from statsforecast.utils import ConformalIntervals
from utilsforecast.preprocessing import fill_gaps

from .config import Settings
from .db import ApiError, Graph

log = logging.getLogger(__name__)

LEVELS = ("product_type", "department", "index_group", "total")
FREQ = "W-MON"
INTERVALS = [80, 95]
CV_WINDOWS, CV_H = 4, 4           # rolling origin: 4 windows of 4 weeks, step 4
MIN_CV_POINTS = CV_WINDOWS * CV_H + 12
ADI_CUTOFF = 1.32
MAX_HORIZON = 12
CONFORMAL_MODELS = {"CrostonSBA", "TSB", "ADIDA"}  # point-only models: conformal intervals

# Fixed target patterns per level (never built from request text).
TARGETS = {
    "product_type": "MATCH (t:ProductType {product_type_no: row.target_id})",
    "department": "MATCH (t:Department {department_no: row.target_id})",
    "index_group": "MATCH (t:IndexGroup {index_group_no: row.target_id})",
    "total": "MATCH (t:Total {id: row.target_id})",
}

SERIES = """
MATCH (w:WeeklySales {level: $level})
WHERE w.week_start + duration({days: 6}) <= $as_of AND ($ids IS NULL OR w.target_id IN $ids)
RETURN w.target_id AS unique_id, w.week_start AS ds, w.units AS y, w.revenue AS revenue
ORDER BY unique_id, ds"""

WRITE_MODEL = """
MERGE (m:ModelVersion {key: $key})
SET m:Derived, m += $props, m.trained_at = datetime()"""

WRITE_FORECASTS = """
UNWIND $rows AS row
{target}
MATCH (m:ModelVersion {{key: row.model_key}})
MERGE (f:Forecast {{key: row.key}})
SET f:Derived:Evidence, f += row.props, f.created_at = datetime()
WITH f, t, m
OPTIONAL MATCH (f)-[old:GENERATED_BY|FORECASTS]->()
DELETE old
WITH DISTINCT f, t, m
MERGE (f)-[:FORECASTS]->(t)
MERGE (f)-[:GENERATED_BY]->(m)
RETURN count(f) AS n"""

READ_FORECASTS = """
MATCH (f:Forecast {level: $level, as_of: $as_of})
WHERE f.target_id IN $ids AND f.horizon >= $horizon
WITH f ORDER BY f.target_id, f.created_at DESC
WITH f.target_id AS target_id, collect(f)[0] AS f
RETURN f {.*} AS forecast"""


def candidates(route: str) -> list[Any]:
    """Models compared per class; the benchmarks double as fallbacks."""
    benchmarks = [SeasonalNaive(season_length=52), HistoricAverage()]
    if route == "smooth":
        return [AutoETS(season_length=1), AutoTheta(season_length=1), *benchmarks]
    if route == "intermittent":
        return [CrostonSBA(), TSB(alpha_d=0.2, alpha_p=0.2), ADIDA(), *benchmarks]
    return [HistoricAverage()]


def interval_method(route: str, model_name: str) -> str:
    return "conformal_distribution" if route == "intermittent" and model_name in CONFORMAL_MODELS else "native"


def _clipped(frame: pd.DataFrame, column: str) -> list[float]:
    """Forecast column as a list; lower bounds (and point forecasts) are clipped at 0."""
    return [round(max(float(v), 0.0), 4) for v in frame[column]]


def with_intervals(model_name: str, route: str, horizon: int) -> Any:
    """A fresh instance of the winner; intermittent models get conformal intervals."""
    model = next(m for m in candidates(route) if str(m) == model_name)
    if interval_method(route, model_name) == "conformal_distribution":
        conformal = ConformalIntervals(h=horizon, n_windows=2)
        return {"CrostonSBA": lambda: CrostonSBA(prediction_intervals=conformal),
                "TSB": lambda: TSB(alpha_d=0.2, alpha_p=0.2, prediction_intervals=conformal),
                "ADIDA": lambda: ADIDA(prediction_intervals=conformal)}[model_name]()
    return model


@dataclass(frozen=True)
class Winner:
    route: str
    model: str
    mase: float | None
    wape: float | None
    per_series: dict[str, tuple[float, float]]  # unique_id -> (mase, wape) of the winner
    table: dict[str, dict[str, float]]          # model -> {mase, wape}
    model_key: str | None = None                # set when the winner was selected earlier and stored


def load_series(graph: Graph, level: str, as_of: date, ids: list[str] | None = None) -> pd.DataFrame:
    if level not in LEVELS:
        raise ApiError(422, f"level must be one of {list(LEVELS)}")
    rows = graph.query(SERIES, level=level, as_of=as_of, ids=ids)
    df = pd.DataFrame(rows, columns=["unique_id", "ds", "y", "revenue"])
    if df.empty:
        return df
    df["ds"] = pd.to_datetime(df["ds"])
    df["y"] = df["y"].astype(float)
    # Every series starts at its first sale and is zero-filled up to the last complete week before as_of,
    # so forecasts start in the same week whatever subset of series is loaded.
    df = fill_gaps(df[["unique_id", "ds", "y"]], freq=FREQ, start="per_serie", end=last_complete_week(as_of))
    return df.fillna({"y": 0.0})


def last_complete_week(as_of: date) -> date:
    """Monday of the last week (Mon..Sun) that ends on or before as_of."""
    end = as_of - timedelta(days=6)
    return end - timedelta(days=end.weekday())


def demand_class(y: np.ndarray) -> str:
    if len(y) < MIN_CV_POINTS or not (y > 0).any():
        return "short"
    adi = len(y) / int((y > 0).sum())
    return "intermittent" if adi >= ADI_CUTOFF else "smooth"


def route_series(df: pd.DataFrame) -> dict[str, str]:
    return {uid: demand_class(g["y"].to_numpy()) for uid, g in df.groupby("unique_id")}


def _scale(df: pd.DataFrame, before: pd.Series) -> dict[str, float]:
    """MASE scale per series: mean absolute one-step naive error of the history before the backtest."""
    scales = {}
    for uid, g in df.groupby("unique_id"):
        hist = g.loc[g["ds"] < before[uid], "y"].to_numpy()
        diff = np.abs(np.diff(hist)).mean() if len(hist) > 1 else np.nan
        scales[uid] = float(diff) if diff and np.isfinite(diff) else 1.0
    return scales


def select(df: pd.DataFrame, route: str) -> Winner:
    """Rolling-origin cross-validation of the class candidates; lowest mean MASE wins."""
    if route == "short":
        return Winner(route, "HistoricAverage", None, None, {}, {})
    models = candidates(route)
    sf = StatsForecast(models=models, freq=FREQ, n_jobs=1, fallback_model=HistoricAverage())
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        cv = sf.cross_validation(df=df, h=CV_H, n_windows=CV_WINDOWS, step_size=CV_H)
    scales = _scale(df, cv.groupby("unique_id")["cutoff"].min())
    table: dict[str, dict[str, float]] = {}
    per_model_series: dict[str, dict[str, tuple[float, float]]] = {}
    for model in (str(m) for m in models):
        if cv[model].isna().any():  # e.g. SeasonalNaive(52) on series shorter than a year: disqualified
            table[model] = {"mase": float("inf"), "wape": float("inf")}
            continue
        err = (cv["y"] - cv[model].clip(lower=0)).abs()
        by = pd.DataFrame({"uid": cv["unique_id"], "err": err, "y": cv["y"].abs()}).groupby("uid")
        mae, ysum, esum = by["err"].mean(), by["y"].sum(), by["err"].sum()
        mase = {uid: float(mae[uid] / scales[uid]) for uid in mae.index}
        wape = {uid: float(esum[uid] / ysum[uid]) if ysum[uid] > 0 else float("nan") for uid in mae.index}
        per_model_series[model] = {uid: (mase[uid], wape[uid]) for uid in mase}
        table[model] = {"mase": float(np.mean(list(mase.values()))), "wape": float(err.sum() / cv["y"].abs().sum())}
    best = min(table, key=lambda m: (table[m]["mase"], table[m]["wape"]))
    return Winner(route, best, table[best]["mase"], table[best]["wape"], per_model_series[best], table)


def _num(x: float | None) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), 6)


def fit_and_store(graph: Graph, level: str, df: pd.DataFrame, horizon: int, as_of: date,
                  winners: dict[str, Winner] | None = None) -> dict[str, Any]:
    """Select (unless winners are given), forecast and write ModelVersion + Forecast nodes."""
    routes = route_series(df)
    winners = dict(winners or {})
    summary: dict[str, Any] = {"level": level, "series": len(routes), "groups": {}}
    for route in sorted(set(routes.values())):
        group = df[df["unique_id"].map(routes) == route]
        started = time.monotonic()
        if route not in winners:
            winners[route] = select(group, route)
        win = winners[route]
        sf = StatsForecast(models=[with_intervals(win.model, route, horizon)], freq=FREQ, n_jobs=1,
                           fallback_model=HistoricAverage())
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fc = sf.forecast(df=group, h=horizon, level=INTERVALS)
        model_key = win.model_key or _write_model(graph, level, win, horizon, as_of,
                                                  n_series=group["unique_id"].nunique())
        written = _write_forecasts(graph, level, fc, win, model_key, horizon, as_of)
        summary["groups"][route] = {"model": win.model, "model_key": model_key, "series": written,
                                    "backtest_mase": _num(win.mase), "backtest_wape": _num(win.wape),
                                    "cv_table": {m: {k: _num(v) for k, v in t.items()} for m, t in win.table.items()},
                                    "seconds": round(time.monotonic() - started, 1)}
    return summary


def _write_model(graph: Graph, level: str, win: Winner, horizon: int, as_of: date, n_series: int) -> str:
    key = f"fc-{level}-{win.route}-{win.model}-{as_of.isoformat()}-h{horizon}"
    interval = interval_method(win.route, win.model)
    params = {"level": level, "demand_class": win.route, "candidates": [str(m) for m in candidates(win.route)],
              "selection": "rolling-origin CV, lowest mean MASE then WAPE",
              "cv": {"n_windows": CV_WINDOWS, "h": CV_H, "step_size": CV_H},
              "cv_table": {m: {k: _num(v) for k, v in t.items()} for m, t in win.table.items()},
              "horizon": horizon, "freq": FREQ, "levels": INTERVALS, "interval_method": interval,
              "n_series": n_series, "adi_cutoff": ADI_CUTOFF}
    graph.query(WRITE_MODEL, key=key, props={
        "name": win.model, "family": win.route, "library": "statsforecast",
        "library_version": statsforecast.__version__, "params_json": json.dumps(params, sort_keys=True, default=str),
        "train_cutoff": as_of, "backtest_mase": _num(win.mase), "backtest_wape": _num(win.wape)})
    return key


def _write_forecasts(graph: Graph, level: str, fc: pd.DataFrame, win: Winner, model_key: str,
                     horizon: int, as_of: date) -> int:
    name = next(c for c in fc.columns if c not in {"unique_id", "ds"} and "-lo-" not in c and "-hi-" not in c)
    interval = interval_method(win.route, name)
    rows = []
    for uid, g in fc.groupby("unique_id"):
        g = g.sort_values("ds")
        col = partial(_clipped, g)
        mase, wape = win.per_series.get(uid, (None, None))
        key = f"{level}:{uid}:{as_of.isoformat()}:h{horizon}"
        rows.append({"target_id": uid, "model_key": model_key, "key": key,
                     "props": {"level": level, "target_id": uid, "as_of": as_of, "freq": FREQ, "horizon": horizon,
                               "ds": [d.date() for d in g["ds"]], "yhat": col(name),
                               "lo80": col(f"{name}-lo-80"), "hi80": col(f"{name}-hi-80"),
                               "lo95": col(f"{name}-lo-95"), "hi95": col(f"{name}-hi-95"),
                               "model_key": model_key, "interval_method": interval,
                               "backtest_mase": _num(mase), "backtest_wape": _num(wape),
                               "valid_until": as_of + timedelta(days=7)}})
    written = 0
    for start in range(0, len(rows), 1000):
        written += graph.query(WRITE_FORECASTS.format(target=TARGETS[level]), rows=rows[start:start + 1000])[0]["n"]
    return written


# --- endpoint helpers ---------------------------------------------------------------------------

def refresh(graph: Graph, levels: list[str] | None, horizon: int) -> dict[str, Any]:
    _check_horizon(horizon)
    as_of = graph.data_version().max_event_date
    out = []
    for level in levels or list(LEVELS):
        started = time.monotonic()
        df = load_series(graph, level, as_of)
        if df.empty:
            raise ApiError(404, f"no weekly series for level {level!r}")
        summary = fit_and_store(graph, level, df, horizon, as_of)
        summary["seconds"] = round(time.monotonic() - started, 1)
        out.append(summary)
        log.info("forecast refresh %s: %s", level, summary)
    return {"as_of": as_of.isoformat(), "horizon_weeks": horizon, "levels": out}


def _stored_winners(graph: Graph, level: str, as_of: date) -> dict[str, Winner]:
    """Winners already selected for this level at this as_of (reused by read-through forecasts)."""
    rows = graph.query(
        "MATCH (m:ModelVersion {library: 'statsforecast', train_cutoff: $as_of}) "
        "WHERE m.key STARTS WITH $prefix RETURN m.family AS route, m.name AS model, m.backtest_mase AS mase, "
        "m.backtest_wape AS wape, m.key AS key ORDER BY m.trained_at",
        as_of=as_of, prefix=f"fc-{level}-")
    return {r["route"]: Winner(r["route"], r["model"], r["mase"], r["wape"], {}, {}, r["key"]) for r in rows}


def _shape(f: dict[str, Any], horizon: int) -> dict[str, Any]:
    cut = {k: f[k][:horizon] for k in ("ds", "yhat", "lo80", "hi80", "lo95", "hi95")}
    return {"backtest_mase": None, "backtest_wape": None,  # absent when computed with a reused winner
            **{k: v for k, v in f.items() if k not in cut}, **cut,
            "ds": [d.isoformat() for d in cut["ds"]], "as_of": f["as_of"].isoformat(),
            "valid_until": f["valid_until"].isoformat(), "created_at": str(f["created_at"])}


def demand(graph: Graph, level: str, ids: list[str], horizon: int, refresh_: bool) -> dict[str, Any]:
    """Read-through: current forecasts from the graph; missing ones are computed and stored."""
    _check_horizon(horizon)
    as_of = graph.data_version().max_event_date
    if level not in LEVELS:
        raise ApiError(422, f"level must be one of {list(LEVELS)}")
    found = {} if refresh_ else {
        r["forecast"]["target_id"]: r["forecast"]
        for r in graph.query(READ_FORECASTS, level=level, as_of=as_of, ids=ids, horizon=horizon)}
    missing = [i for i in ids if i not in found]
    computed: list[str] = []
    if missing:
        df = load_series(graph, level, as_of, missing)
        unknown = sorted(set(missing) - set(df["unique_id"].unique() if not df.empty else []))
        if unknown:
            raise ApiError(404, f"no weekly sales for {level} ids {unknown}")
        fit_and_store(graph, level, df, horizon, as_of, _stored_winners(graph, level, as_of))
        computed = missing
        found.update({r["forecast"]["target_id"]: r["forecast"]
                      for r in graph.query(READ_FORECASTS, level=level, as_of=as_of, ids=missing, horizon=horizon)})
    return {"level": level, "as_of": as_of.isoformat(), "horizon_weeks": horizon, "computed": computed,
            "forecasts": [_shape(found[i], horizon) for i in ids]}


def series(graph: Graph, level: str, target_id: str) -> dict[str, Any]:
    as_of = graph.data_version().max_event_date
    if level not in LEVELS:
        raise ApiError(422, f"level must be one of {list(LEVELS)}")
    rows = graph.query(SERIES, level=level, as_of=as_of, ids=[target_id])
    if not rows:
        raise ApiError(404, f"no weekly sales for {level} {target_id!r}")
    return {"level": level, "target_id": target_id, "as_of": as_of.isoformat(), "freq": FREQ,
            "points": [{"week_start": r["ds"].isoformat(), "units": r["y"], "revenue": r["revenue"]} for r in rows]}


def evaluate(graph: Graph, settings: Settings, level: str) -> dict[str, Any]:
    """Stored current forecasts of a level versus weekly_sales_holdout.parquet."""
    if level not in LEVELS:
        raise ApiError(422, f"level must be one of {list(LEVELS)}")
    as_of = graph.data_version().max_event_date
    rows = graph.query(
        "MATCH (f:Forecast {level: $level, as_of: $as_of}) WITH f ORDER BY f.horizon DESC, f.created_at DESC "
        "WITH f.target_id AS target_id, collect(f)[0] AS f "
        "MATCH (f)-[:GENERATED_BY]->(m:ModelVersion) "
        "RETURN target_id, f.ds AS ds, f.yhat AS yhat, f.lo80 AS lo80, f.hi80 AS hi80, f.lo95 AS lo95, "
        "f.hi95 AS hi95, m.name AS model", level=level, as_of=as_of)
    if not rows:
        raise ApiError(404, f"no stored forecasts for {level} at as_of {as_of}: run /forecast/refresh")
    fc = pd.DataFrame([{"target_id": r["target_id"], "ds": d, "step": i + 1, "yhat": r["yhat"][i],
                        "lo80": r["lo80"][i], "hi80": r["hi80"][i], "lo95": r["lo95"][i], "hi95": r["hi95"][i],
                        "model": r["model"]}
                       for r in rows for i, d in enumerate(r["ds"])])
    actual = pd.read_parquet(settings.holdout_dir / "weekly_sales_holdout.parquet")
    actual = actual[actual["level"] == level][["target_id", "week_start", "units"]]
    actual["week_start"] = pd.to_datetime(actual["week_start"]).dt.date
    # Hold-out weeks that are already complete in the graph (after an ingest) are history, not hold-out:
    # score only the weeks that are still out-of-sample, and refuse when none remain.
    actual = actual[actual["week_start"] > as_of - timedelta(days=6)]
    if actual.empty:
        raise ApiError(409, "every hold-out week is already in the graph's history; nothing is out-of-sample")
    joined = fc.merge(actual, left_on=["target_id", "ds"], right_on=["target_id", "week_start"], how="left")
    joined["units"] = joined["units"].fillna(0.0)  # a missing hold-out row means no sales that week
    joined = joined[joined["ds"].isin(set(actual["week_start"]))]
    if joined.empty:
        raise ApiError(409, "no forecast week overlaps the hold-out weeks")
    history = load_series(graph, level, as_of, sorted(joined["target_id"].unique()))
    scale = {uid: float(np.abs(np.diff(g["y"].to_numpy())).mean() or 1.0) for uid, g in history.groupby("unique_id")}
    joined["abs_err"] = (joined["units"] - joined["yhat"]).abs()
    joined["scaled"] = joined.apply(lambda r: r["abs_err"] / scale.get(r["target_id"], 1.0), axis=1)

    def _metrics(g: pd.DataFrame) -> dict[str, Any]:
        return {"points": len(g), "series": g["target_id"].nunique(),
                "wape": _num(g["abs_err"].sum() / max(g["units"].sum(), 1e-9)),
                "mase": _num(g.groupby("target_id")["scaled"].mean().mean()),
                "bias": _num((g["yhat"].sum() - g["units"].sum()) / max(g["units"].sum(), 1e-9)),
                "coverage80": _num(((g["units"] >= g["lo80"]) & (g["units"] <= g["hi80"])).mean()),
                "coverage95": _num(((g["units"] >= g["lo95"]) & (g["units"] <= g["hi95"])).mean())}

    return {"level": level, "as_of": as_of.isoformat(),
            "holdout_weeks": sorted(d.isoformat() for d in joined["ds"].unique()),
            "overall": _metrics(joined),
            "by_step": {int(s): _metrics(g) for s, g in joined.groupby("step")},
            "by_model": {m: _metrics(g) for m, g in joined.groupby("model")}}


def _check_horizon(horizon: int) -> None:
    if not 1 <= horizon <= MAX_HORIZON:
        raise ApiError(422, f"horizon_weeks must be between 1 and {MAX_HORIZON}")
