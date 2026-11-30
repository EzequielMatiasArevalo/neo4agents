"""Entities for the scripted demo and the experiment, picked from the live graph through the gateway by a
harness run (not an agent), so the scenarios follow whatever data version is loaded."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .agents import AgentSystem
from .runs import open_run
from .tools.gateway_tools import invoke

CUSTOMERS = """
MATCH (c:Customer)-[p:PURCHASED]->()
WITH c, count(p) AS n, max(p.date) AS last
WHERE n >= 20 AND last >= date($since)
RETURN c.customer_id AS customer_id ORDER BY customer_id LIMIT 12
"""


@dataclass(frozen=True)
class Fixtures:
    data_version: str
    window: tuple[str, str]  # the last four complete weeks (Monday dates)
    shifted: tuple[str, str]  # the same span one week earlier (the staleness / near-miss trap)
    departments: list[str]  # by units in `window`, best first
    product_types: list[str]
    customers: list[str]  # customers with at least 20 purchases, active in the last month


def last_complete_weeks(max_event_date: str, n: int = 4) -> tuple[str, str]:
    """Weeks start on Monday; the week holding max_event_date + 1 day is the first incomplete one."""
    day = date.fromisoformat(max_event_date[:10]) + timedelta(days=1)
    first_incomplete = day - timedelta(days=day.weekday())
    last = first_incomplete - timedelta(weeks=1)
    return (last - timedelta(weeks=n - 1)).isoformat(), last.isoformat()


def load_fixtures(system: AgentSystem) -> Fixtures:
    gw = system.gateway
    with open_run(gw, role="curator", agent_id=system.settings.agent_id("harness"), model=None,
                  goal="harness: pick demo/experiment fixtures") as h:
        current = invoke(gw, h, "run_template", {"name": "data_version_info"})["result"]["rows"][0]
        window = last_complete_weeks(str(current["max_event_date"]))
        shifted = tuple((date.fromisoformat(d) - timedelta(weeks=1)).isoformat() for d in window)
        week_range = {"from_week": window[0], "to_week": window[1], "limit": 12}
        depts = invoke(gw, h, "run_template", {"name": "top_departments", "params": week_range})["result"]["rows"]
        types = invoke(gw, h, "run_template", {"name": "top_product_types", "params": week_range})["result"]["rows"]
        since = (date.fromisoformat(window[1]) - timedelta(days=21)).isoformat()
        custs = invoke(gw, h, "run_readonly_cypher", {"cypher": CUSTOMERS, "params": {"since": since}})["result"]
        h.answer = f"fixtures for {current['id']}"
    return Fixtures(current["id"], window, shifted, [d["department_no"] for d in depts],  # type: ignore[arg-type]
                    [t["product_type_no"] for t in types], [c["customer_id"] for c in custs["rows"]])
