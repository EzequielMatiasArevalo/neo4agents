"""Per-role tool sets (contract section 6). The order is fixed so each agent's tool list, and with it the
cached prompt prefix, is byte-stable. The gateway enforces roles again on every call."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from langchain_core.tools import BaseTool

from ..clients import Gateway, Ml
from ..runs import RunContext
from .gateway_tools import gateway_tool
from .ml_tools import ml_tool

_READ = ("search_knowledge", "get_knowledge", "list_templates", "run_template")
_REPORT = ("mark_used", "flag_for_human")

GATEWAY_TOOLS: dict[str, tuple[str, ...]] = {
    # Plans, routes and answers; no Cypher, no Domain/Derived reads.
    "supervisor": ("get_schema_digest", "search_knowledge", "get_knowledge", "list_tasks", "kb_stats",
                   "record_decision", "enqueue_task", *_REPORT),
    "analyst": ("get_schema_digest", *_READ, "run_readonly_cypher", "search_articles", "record_finding",
                "record_hypothesis", "link_evidence", "propose_schema_change", "enqueue_task", *_REPORT),
    "recommender": ("search_knowledge", "get_knowledge", "list_templates", "run_template", "customer_profile",
                    "search_articles", "record_decision", "record_hypothesis", "link_evidence", *_REPORT),
    "forecaster": (*_READ, "record_finding", "link_evidence", *_REPORT),
    "critic": ("get_schema_digest", *_READ, "run_readonly_cypher", "review_knowledge", "report_contradiction",
               "record_insight", "link_evidence", *_REPORT),
    "curator": ("get_schema_digest", *_READ, "run_readonly_cypher", "kb_stats", "list_tasks", "supersede",
                "retract", "expire_stale", "quarantine_run", "reverify_findings", "gc_ops", "audit_invariants",
                "reopen_stale_tasks", "record_insight", "record_procedure", "link_evidence", *_REPORT),
}

ML_TOOLS: dict[str, tuple[str, ...]] = {
    "supervisor": (),
    "analyst": ("refresh_graph_analytics",),
    "recommender": ("list_rec_strategies", "recommend_articles"),
    "forecaster": ("get_sales_series", "forecast_demand"),
    "critic": ("get_sales_series", "list_rec_strategies"),
    "curator": (),
}

# Subagent tool name -> specialist role (supervisor only).
SUBAGENTS: dict[str, str] = {"ask_graph_analyst": "analyst", "ask_recommender": "recommender",
                             "ask_forecaster": "forecaster", "ask_critic": "critic"}

# Arm A of the experiment: no shared knowledge (read or write) and no cached analytics templates.
KB_TOOLS = frozenset({"search_knowledge", "get_knowledge", "list_templates", "run_template", "record_finding",
                      "record_insight", "record_hypothesis", "record_decision", "record_procedure",
                      "link_evidence", "mark_used", "review_knowledge", "report_contradiction", "supersede",
                      "retract", "reverify_findings"})


def tool_names(role: str, kb_enabled: bool = True) -> list[str]:
    names = [*GATEWAY_TOOLS[role], *ML_TOOLS[role]]
    if role == "supervisor":
        names += list(SUBAGENTS)
    return [n for n in names if kb_enabled or n not in KB_TOOLS]


def build_tools(role: str, ctx: RunContext, gateway: Gateway, ml: Ml,
                subagent: Callable[[str], BaseTool] | None = None) -> Sequence[BaseTool]:
    catalog = gateway.catalog()
    tools: list[BaseTool] = []
    for name in tool_names(role, ctx.kb_enabled):
        if name in SUBAGENTS:
            if subagent is None:
                raise ValueError("the supervisor needs the subagent tool factory")
            tools.append(subagent(name))
        elif name in GATEWAY_TOOLS[role]:
            tools.append(gateway_tool(gateway, ctx, catalog[name]))
        else:
            tools.append(ml_tool(ml, ctx, name))
    return tools
