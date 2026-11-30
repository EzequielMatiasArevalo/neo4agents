"""Starter set of read-only query templates over the Domain and Derived layers. They are seeded into
the Meta layer as `QueryTemplate` nodes; `run_template` executes the stored copy. Templates over the
Derived layer return no rows (not an error) until `ml` has written those elements."""

from __future__ import annotations

from typing import Any

from .db import DB
from .errors import ToolError

DAY_S = 86_400
DERIVED_TTL_S = 600

_DATE = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$", "description": "ISO date YYYY-MM-DD"}
_WEEK = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$", "description": "Monday of a week, YYYY-MM-DD"}
_NUM_ID = {"type": "string", "pattern": r"^-?\d{1,8}$"}
_ARTICLE = {"type": "string", "pattern": r"^\d{10}$", "description": "10-digit article_id with leading zero"}
_LEVEL = {"type": "string", "enum": ["product_type", "department", "index_group", "total"]}
_TARGET = {"type": "string", "pattern": r"^(-?\d{1,8}|all)$",
           "description": "product_type_no, department_no or index_group_no; 'all' for level total"}


def _limit(default: int, maximum: int = 50) -> dict[str, Any]:
    return {"type": "integer", "minimum": 1, "maximum": maximum, "default": default}


def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def _nullable(spec: dict[str, Any]) -> dict[str, Any]:
    return {**spec, "type": [spec["type"], "null"], "default": None}


TEMPLATES: list[dict[str, Any]] = [
    {
        "name": "data_version_info",
        "description": "Dataset versions loaded into the graph (current first): id, last event date, load time.",
        "params_schema": _schema({}, []),
        "example": {},
        "layers": ["Domain"],
        "cypher": """
MATCH (d:DatasetVersion)
RETURN d.id AS id, d.is_current AS is_current, d.max_event_date AS max_event_date,
       d.loaded_at AS loaded_at, d.sample_hex_max AS sample_hex_max
ORDER BY d.is_current DESC, d.loaded_at DESC LIMIT 10""",
    },
    {
        "name": "top_product_types",
        "description": "Best-selling product types by units over a week range (all customers, WeeklySales).",
        "params_schema": _schema({"from_week": _WEEK, "to_week": _WEEK, "limit": _limit(10)},
                                 ["from_week", "to_week"]),
        "example": {"from_week": "2020-08-03", "to_week": "2020-08-31", "limit": 5},
        "layers": ["Domain"],
        "cypher": """
MATCH (w:WeeklySales {level: 'product_type'})
WHERE w.week_start >= date($from_week) AND w.week_start <= date($to_week)
WITH w.target_id AS product_type_no, sum(w.units) AS units, sum(w.revenue) AS revenue
MATCH (p:ProductType {product_type_no: product_type_no})
RETURN product_type_no, p.name AS name, units, round(revenue, 4) AS revenue
ORDER BY units DESC, product_type_no LIMIT $limit""",
    },
    {
        "name": "top_departments",
        "description": "Best-selling departments by units over a week range (all customers), optionally within "
                       "one index group (e.g. '1' Ladieswear).",
        "params_schema": _schema({"from_week": _WEEK, "to_week": _WEEK, "index_group_no": _nullable(_NUM_ID),
                                  "limit": _limit(10)}, ["from_week", "to_week"]),
        "example": {"from_week": "2020-08-03", "to_week": "2020-08-31", "index_group_no": "1", "limit": 5},
        "layers": ["Domain"],
        "cypher": """
MATCH (w:WeeklySales {level: 'department'})
WHERE w.week_start >= date($from_week) AND w.week_start <= date($to_week)
WITH w.target_id AS department_no, sum(w.units) AS units, sum(w.revenue) AS revenue
MATCH (d:Department {department_no: department_no})
OPTIONAL MATCH (d)-[:IN_INDEX]->(:Index)-[:IN_INDEX_GROUP]->(g:IndexGroup)
WITH d, department_no, units, revenue, collect(DISTINCT g.index_group_no) AS groups,
     collect(DISTINCT g.name) AS index_groups
WHERE $index_group_no IS NULL OR $index_group_no IN groups
RETURN department_no, d.name AS name, index_groups, units, round(revenue, 4) AS revenue
ORDER BY units DESC, department_no LIMIT $limit""",
    },
    {
        "name": "top_articles",
        "description": "Best-selling articles among sampled customers over a date range, optionally filtered by "
                       "product type and/or department.",
        "params_schema": _schema({"from_date": _DATE, "to_date": _DATE, "product_type_no": _nullable(_NUM_ID),
                                  "department_no": _nullable(_NUM_ID), "limit": _limit(10)},
                                 ["from_date", "to_date"]),
        "example": {"from_date": "2020-08-01", "to_date": "2020-09-07", "product_type_no": "272", "limit": 5},
        "layers": ["Domain"],
        "cypher": """
MATCH (c:Customer)-[p:PURCHASED]->(a:Article)
WHERE p.date >= date($from_date) AND p.date <= date($to_date)
  AND ($product_type_no IS NULL OR EXISTS { (a)-[:OF_TYPE]->(:ProductType {product_type_no: $product_type_no}) })
  AND ($department_no IS NULL OR EXISTS { (a)-[:IN_DEPARTMENT]->(:Department {department_no: $department_no}) })
WITH a, count(*) AS units, count(DISTINCT c) AS buyers, sum(p.price) AS revenue
RETURN a.article_id AS article_id, a.prod_name AS prod_name, a.product_type_name AS product_type_name,
       a.department_name AS department_name, units, buyers, round(revenue, 4) AS revenue
ORDER BY units DESC, article_id LIMIT $limit""",
    },
    {
        "name": "sales_trend",
        "description": "Weekly units and revenue of one series (product type, department, index group or total), "
                       "oldest first, at most 120 weeks.",
        "params_schema": _schema({"level": _LEVEL, "target_id": _TARGET, "from_week": _nullable(_WEEK),
                                  "to_week": _nullable(_WEEK)}, ["level", "target_id"]),
        "example": {"level": "product_type", "target_id": "272", "from_week": "2020-06-01"},
        "layers": ["Domain"],
        "cypher": """
MATCH (w:WeeklySales {level: $level, target_id: $target_id})
WHERE ($from_week IS NULL OR w.week_start >= date($from_week))
  AND ($to_week IS NULL OR w.week_start <= date($to_week))
RETURN w.week_start AS week_start, w.units AS units, round(w.revenue, 4) AS revenue
ORDER BY week_start LIMIT 120""",
    },
    {
        "name": "sales_total",
        "description": "One row: total and average weekly units/revenue of one series over a week range. "
                       "Good verify_template for sales Findings.",
        "params_schema": _schema({"level": _LEVEL, "target_id": _TARGET, "from_week": _WEEK, "to_week": _WEEK},
                                 ["level", "target_id", "from_week", "to_week"]),
        "example": {"level": "total", "target_id": "all", "from_week": "2020-08-03", "to_week": "2020-08-31"},
        "layers": ["Domain"],
        "cypher": """
MATCH (w:WeeklySales {level: $level, target_id: $target_id})
WHERE w.week_start >= date($from_week) AND w.week_start <= date($to_week)
WITH count(w) AS weeks, sum(w.units) AS units, sum(w.revenue) AS revenue
RETURN weeks, units, round(revenue, 4) AS revenue,
       CASE WHEN weeks = 0 THEN null ELSE round(toFloat(units) / weeks, 2) END AS avg_weekly_units""",
    },
    {
        "name": "article_details",
        "description": "Catalogue attributes of one article plus its unit sales among sampled customers.",
        "params_schema": _schema({"article_id": _ARTICLE}, ["article_id"]),
        "example": {"article_id": "0706016001"},
        "layers": ["Domain"],
        "cypher": """
MATCH (a:Article {article_id: $article_id})
OPTIONAL MATCH (a)<-[p:PURCHASED]-(:Customer)
RETURN a.article_id AS article_id, a.prod_name AS prod_name, a.product_type_name AS product_type_name,
       a.product_group_name AS product_group_name, a.colour_group_name AS colour, a.department_name AS department,
       a.index_name AS index_name, a.garment_group_name AS garment_group, a.detail_desc AS detail_desc,
       count(p) AS sample_units, max(p.date) AS last_sold""",
    },
    {
        "name": "customer_purchase_summary",
        "description": "Purchase summary of one customer: counts, first/last date, spend, online share, top "
                       "product types. For reasoning only; never record knowledge about individual customers.",
        "params_schema": _schema({"customer_id": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}, ["customer_id"]),
        "example": {"customer_id": "7f0ac4394297dc4a885d3b9277ba526cbbfbf7fb7cae465b256ed8e55b864f03"},
        "layers": ["Domain"],
        "cypher": """
MATCH (c:Customer {customer_id: $customer_id})
OPTIONAL MATCH (c)-[p:PURCHASED]->(:Article)
WITH c, count(p) AS purchases, min(p.date) AS first_purchase, max(p.date) AS last_purchase,
     sum(p.price) AS spend, sum(CASE WHEN p.channel = 2 THEN 1 ELSE 0 END) AS online
OPTIONAL MATCH (c)-[:PURCHASED]->(:Article)-[:OF_TYPE]->(t:ProductType)
WITH c, purchases, first_purchase, last_purchase, spend, online, t.name AS type_name, count(t) AS n
ORDER BY n DESC, type_name
WITH c, purchases, first_purchase, last_purchase, spend, online,
     collect(CASE WHEN type_name IS NULL THEN null ELSE type_name + ' (' + toString(n) + ')' END)[..5]
       AS top_product_types
RETURN c.customer_id AS customer_id, c.age AS age, c.club_member_status AS club_member_status, purchases,
       first_purchase, last_purchase, round(spend, 4) AS spend,
       CASE WHEN purchases = 0 THEN null ELSE round(toFloat(online) / purchases, 3) END AS online_share,
       top_product_types""",
    },
    {
        "name": "co_purchased_with",
        "description": "Articles most often bought by the sampled customers who bought a given article "
                       "(computed on the fly from purchases; no ml run needed).",
        "params_schema": _schema({"article_id": _ARTICLE, "limit": _limit(10)}, ["article_id"]),
        "example": {"article_id": "0706016001", "limit": 5},
        "layers": ["Domain"],
        "cypher": """
MATCH (a:Article {article_id: $article_id})<-[:PURCHASED]-(c:Customer)
WITH a, collect(DISTINCT c) AS buyers
WITH a, buyers, size(buyers) AS n_buyers
UNWIND buyers AS c
MATCH (c)-[:PURCHASED]->(b:Article)
WHERE b <> a
WITH b, n_buyers, count(DISTINCT c) AS shared_buyers
RETURN b.article_id AS article_id, b.prod_name AS prod_name, b.product_type_name AS product_type_name,
       shared_buyers, n_buyers
ORDER BY shared_buyers DESC, article_id LIMIT $limit""",
    },
    {
        "name": "similar_articles",
        "description": "Nearest articles from the ml similarity graph: method 'cf' (co-purchase, SIMILAR_CF) or "
                       "'emb' (FastRP embeddings, SIMILAR_EMB). Empty until ml /graph/refresh has run.",
        "params_schema": _schema({"article_id": _ARTICLE, "method": {"type": "string", "enum": ["cf", "emb"],
                                                                     "default": "cf"}, "limit": _limit(10)},
                                 ["article_id"]),
        "example": {"article_id": "0706016001", "method": "cf", "limit": 5},
        "layers": ["Domain", "Derived"],
        "cypher": """
MATCH (a:Article {article_id: $article_id})
CALL (a) {
  MATCH (a)-[s:SIMILAR_CF]-(b:Article) WHERE $method = 'cf'
  RETURN b, s.score AS score, s.run_id AS run_id
  UNION
  MATCH (a)-[s:SIMILAR_EMB]-(b:Article) WHERE $method = 'emb'
  RETURN b, s.score AS score, s.run_id AS run_id
}
WITH b, max(score) AS score, collect(DISTINCT run_id)[0] AS run_id
RETURN b.article_id AS article_id, b.prod_name AS prod_name, b.product_type_name AS product_type_name,
       round(score, 4) AS score, run_id
ORDER BY score DESC, article_id LIMIT $limit""",
    },
    {
        "name": "segment_sizes",
        "description": "Customer segments from the latest ml segmentation: id, name, method, size, as_of.",
        "params_schema": _schema({}, []),
        "example": {},
        "layers": ["Derived"],
        "cypher": """
MATCH (s:Segment)
RETURN s.id AS id, s.name AS name, s.method AS method, s.size AS size, s.as_of AS as_of,
       s.run_id AS run_id, left(s.summary, 200) AS summary
ORDER BY size DESC, id LIMIT 50""",
    },
    {
        "name": "segment_top_product_types",
        "description": "Product types bought most by the customers of one segment over a date range.",
        "params_schema": _schema({"segment_id": {"type": "string", "minLength": 1, "maxLength": 80},
                                  "from_date": _DATE, "to_date": _DATE, "limit": _limit(10)},
                                 ["segment_id", "from_date", "to_date"]),
        "example": {"segment_id": "none", "from_date": "2020-08-01", "to_date": "2020-09-07"},
        "layers": ["Domain", "Derived"],
        "cypher": """
MATCH (s:Segment {id: $segment_id})<-[:IN_SEGMENT]-(c:Customer)-[p:PURCHASED]->(:Article)-[:OF_TYPE]->(t:ProductType)
WHERE p.date >= date($from_date) AND p.date <= date($to_date)
RETURN t.product_type_no AS product_type_no, t.name AS name, count(*) AS units, count(DISTINCT c) AS buyers
ORDER BY units DESC, product_type_no LIMIT $limit""",
    },
    {
        "name": "latest_eval_metrics",
        "description": "Latest evaluation per recommendation strategy for a split and cutoff k: MAP, recall, "
                       "NDCG, hit rate, coverage. Empty until ml /eval/run has run.",
        "params_schema": _schema({"split": {"type": "string", "enum": ["val", "test"], "default": "val"},
                                  "k": {"type": "integer", "minimum": 1, "maximum": 100, "default": 12}}, []),
        "example": {"split": "val", "k": 12},
        "layers": ["Derived"],
        "cypher": """
MATCH (e:EvalRun)
WHERE e.split = $split AND e.k = $k
WITH e ORDER BY e.created_at DESC
WITH e.strategy AS strategy, collect(e)[0] AS e
RETURN strategy, e.key AS eval_key, round(e.map, 6) AS map, round(e.recall, 6) AS recall,
       round(e.ndcg, 6) AS ndcg, round(e.hit_rate, 6) AS hit_rate, round(e.coverage, 6) AS coverage,
       e.n_users AS n_users, e.data_version AS data_version, e.cutoff AS cutoff, e.created_at AS created_at
ORDER BY map DESC, strategy""",
    },
    {
        "name": "latest_forecast",
        "description": "Most recent stored demand forecast of one series: per step date, point forecast, 80/95% "
                       "intervals, model and backtest error. Empty until ml has forecast the series.",
        "params_schema": _schema({"level": _LEVEL, "target_id": _TARGET}, ["level", "target_id"]),
        "example": {"level": "total", "target_id": "all"},
        "layers": ["Derived"],
        "cypher": """
MATCH (f:Forecast {level: $level, target_id: $target_id})
WITH max(f.as_of) AS as_of
MATCH (f:Forecast {level: $level, target_id: $target_id})
WHERE f.as_of = as_of
RETURN f.key AS forecast_key, f.as_of AS as_of, f.ds AS ds, f.yhat AS yhat, f.lo80 AS lo80, f.hi80 AS hi80,
       f.lo95 AS lo95, f.hi95 AS hi95, f.model_key AS model_key, f.backtest_mase AS backtest_mase,
       f.backtest_wape AS backtest_wape, f.valid_until AS valid_until
ORDER BY forecast_key LIMIT 60""",
    },
    {
        "name": "analytics_runs",
        "description": "Latest ml analytics run per algorithm (or for one algorithm): status, as_of, "
                       "data version, compute time, summary.",
        "params_schema": _schema({"algo": _nullable({"type": "string", "pattern": r"^[a-z0-9_.\-]{1,40}$"})}, []),
        "example": {},
        "layers": ["Derived"],
        "cypher": """
MATCH (r:AnalyticsRun)
WHERE $algo IS NULL OR r.algo = $algo
WITH r ORDER BY r.started_at DESC
WITH r.algo AS algo, collect(r)[0] AS r
RETURN algo, r.id AS run_id, r.status AS status, r.is_current AS is_current, r.as_of AS as_of,
       r.data_version AS data_version, r.compute_ms AS compute_ms, left(r.summary, 200) AS summary
ORDER BY algo""",
    },
]

for _t in TEMPLATES:
    _t.setdefault("version", 1)
    _t["cypher"] = _t["cypher"].strip()
    _t["cache_ttl_s"] = DERIVED_TTL_S if "Derived" in _t["layers"] else 7 * DAY_S


def apply_defaults(schema: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """Fill declared defaults, so every template parameter is bound (missing ones become null)."""
    out = dict(params)
    for name, spec in schema.get("properties", {}).items():
        out.setdefault(name, spec.get("default"))
    return out


def check_template(db: DB, template: dict[str, Any]) -> None:
    """A template is accepted only if EXPLAIN classifies it as read-only."""
    params = apply_defaults(template["params_schema"], template["example"])
    rows = db.read_tx(lambda tx: tx.run("CYPHER 25 EXPLAIN " + template["cypher"], params).consume().query_type,
                      metadata={"tool": "startup"})
    if rows != "r":
        raise ToolError(500, f"template {template['name']} is not read-only (query_type={rows})")
