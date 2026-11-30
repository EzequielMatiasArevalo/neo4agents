"""Weekly series, stored forecasts, read-through and hold-out comparison."""

from __future__ import annotations

from datetime import date, timedelta

from app import forecasting


class _StoppedSeries:
    """A graph stub returning one series whose last sale is months before as_of."""

    def query(self, cypher, **params):
        return [{"unique_id": "x", "ds": date(2020, 1, 6) + timedelta(weeks=i), "y": 5, "revenue": 1.0}
                for i in range(26)]


def test_series_are_zero_filled_to_the_last_complete_week():
    as_of = date(2020, 9, 7)
    df = forecasting.load_series(_StoppedSeries(), "department", as_of, ["x"])
    assert df["ds"].max().date() == forecasting.last_complete_week(as_of) == date(2020, 8, 31)
    assert df["y"].iloc[-1] == 0.0
    assert forecasting.last_complete_week(date(2020, 9, 13)) == date(2020, 9, 7)


def test_series_bounded_by_as_of(api, as_of):
    body = api.get("/series", params={"level": "total", "target_id": "all"}).json()
    weeks = [date.fromisoformat(p["week_start"]) for p in body["points"]]
    assert len(weeks) > 100 and weeks == sorted(weeks)
    assert max(weeks) + timedelta(days=6) <= as_of


def test_series_errors(api):
    assert api.get("/series", params={"level": "planet", "target_id": "x"}).status_code == 422
    assert api.get("/series", params={"level": "total", "target_id": "nope"}).status_code == 404


def test_every_series_has_a_current_forecast(graph, as_of):
    rows = graph.query(
        "MATCH (w:WeeklySales) WITH DISTINCT w.level AS level, w.target_id AS tid "
        "OPTIONAL MATCH (f:Forecast:Derived:Evidence {level: level, target_id: tid, as_of: $as_of})"
        "-[:GENERATED_BY]->(m:ModelVersion) "
        "RETURN count(*) AS series, count(f) AS forecasts, count(m) AS with_model", as_of=as_of)[0]
    assert rows["series"] == rows["forecasts"] == rows["with_model"]


def test_forecast_shape_and_intervals(graph, as_of):
    rows = graph.query(
        "MATCH (f:Forecast {as_of: $as_of})-[:FORECASTS]->(t) RETURN f {.*} AS f, labels(t) AS labels LIMIT 200",
        as_of=as_of)
    assert rows
    for r in rows:
        f = r["f"]
        h = f["horizon"]
        assert all(len(f[k]) == h for k in ("ds", "yhat", "lo80", "hi80", "lo95", "hi95"))
        assert f["ds"][0] > as_of - timedelta(days=7) and f["freq"] == "W-MON"
        for i in range(h):
            assert 0 <= f["lo95"][i] <= f["lo80"][i] <= f["hi80"][i] <= f["hi95"][i]
        assert f["interval_method"] in {"native", "conformal_distribution"}


def test_model_versions_carry_backtest_metrics(graph, as_of):
    rows = graph.query("MATCH (m:ModelVersion:Derived {library: 'statsforecast', train_cutoff: $as_of}) "
                       "WHERE m.family <> 'short' RETURN m.backtest_mase AS mase, m.backtest_wape AS wape",
                       as_of=as_of)
    assert rows and all(r["mase"] > 0 and r["wape"] > 0 for r in rows)


def test_demand_read_through_and_refresh(api):
    stored = api.post("/forecast/demand", json={"level": "index_group", "ids": ["1", "2"], "horizon_weeks": 4}).json()
    assert stored["computed"] == [] and [f["target_id"] for f in stored["forecasts"]] == ["1", "2"]
    shorter = api.post("/forecast/demand", json={"level": "index_group", "ids": ["1"], "horizon_weeks": 2}).json()
    assert shorter["computed"] == [] and len(shorter["forecasts"][0]["yhat"]) == 2
    fresh = api.post("/forecast/demand", json={"level": "index_group", "ids": ["1"], "horizon_weeks": 4,
                                               "refresh": True}).json()
    assert fresh["computed"] == ["1"] and fresh["forecasts"][0]["yhat"] == stored["forecasts"][0]["yhat"]


def test_demand_unknown_id(api):
    response = api.post("/forecast/demand", json={"level": "department", "ids": ["no-such-dept"]})
    assert response.status_code == 404 and response.json()["ok"] is False


def test_forecast_eval_against_holdout(api):
    body = api.post("/forecast/eval", json={"level": "product_type"}).json()
    # Before `make ingest-val` both hold-out weeks are out-of-sample; afterwards only 2020-09-14 is.
    expected = ["2020-09-07", "2020-09-14"] if body["as_of"] < "2020-09-13" else ["2020-09-14"]
    assert body["holdout_weeks"] == expected
    overall = body["overall"]
    assert overall["series"] > 100 and 0 < overall["wape"] < 1
    assert 0 <= overall["coverage80"] <= overall["coverage95"] <= 1
