"""Deterministic scripted chat model for LLM_MODE=mock (and auto without an API key).

It plays each role with a fixed policy for a few canonical intents (recommend for a customer, analyse a
department trend, forecast a product type, review proposed knowledge, curator pass) and drives REAL tool calls,
so the full path agents -> gateway/ml -> Neo4j runs without Claude. Arguments are built from earlier tool
results, never invented. Token usage is an estimate (characters / 4) so experiments still compare prompt
sizes; it reports no prompt-cache reads because there is no prompt cache."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool

HEX64 = re.compile(r"\b[0-9a-f]{64}\b")
DEPT = re.compile(r"department\s+(?:no\.?\s*)?(\d{3,5})", re.I)
PTYPE = re.compile(r"product type\s+(?:no\.?\s*)?(\d{2,4})", re.I)
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
WINDOW = re.compile(r"(\d{4}-\d{2}-\d{2})\s*(?:to|until|through|-|\.\.)\s*(\d{4}-\d{2}-\d{2})")


# --- episode: what the model can see -------------------------------------------------------------------

@dataclass
class Obs:
    tool: str
    args: dict[str, Any]
    ok: bool
    data: Any

    @property
    def result(self) -> Any:
        if isinstance(self.data, dict) and "result" in self.data and "tool_call_id" in self.data:
            return self.data["result"]
        return self.data


@dataclass
class Episode:
    """The current turn: the last human message and the tool calls/results after it."""

    task: str
    tools: set[str]
    obs: list[Obs] = field(default_factory=list)

    @classmethod
    def from_messages(cls, messages: Sequence[BaseMessage], tools: set[str]) -> Episode:
        start = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0)
        task = str(messages[start].content) if messages else ""
        calls: dict[str, tuple[str, dict[str, Any]]] = {}
        ep = cls(task=task, tools=tools)
        for m in messages[start + 1:]:
            if isinstance(m, AIMessage):
                for tc in m.tool_calls:
                    calls[tc["id"]] = (tc["name"], tc["args"])
            elif isinstance(m, ToolMessage) and m.tool_call_id in calls:
                name, args = calls[m.tool_call_id]
                text = str(m.content)
                try:
                    data: Any = json.loads(text)
                except ValueError:
                    data = text
                ep.obs.append(Obs(name, args, m.status != "error", data))
        return ep

    def can(self, tool: str) -> bool:
        return tool in self.tools

    def find(self, tool: str, match: Callable[[dict[str, Any]], bool] | None = None) -> Obs | None:
        for o in reversed(self.obs):
            if o.tool == tool and (match is None or match(o.args)):
                return o
        return None


@dataclass
class Call:
    tool: str
    args: dict[str, Any]


@dataclass
class Final:
    text: str


class _Next(Exception):
    def __init__(self, action: Call | Final) -> None:
        self.action = action


def need(ep: Episode, tool: str, args: dict[str, Any],
         match: Callable[[dict[str, Any]], bool] | None = None) -> Any:
    """Result of `tool` (matching `match`) in this turn, or stop here and request the call."""
    obs = ep.find(tool, match)
    if obs is None:
        if not ep.can(tool):
            raise _Next(Final(f"I cannot do this without the {tool} tool."))
        raise _Next(Call(tool, args))
    if not obs.ok:
        raise _Next(Final(f"{tool} failed: {str(obs.data)[:300]}"))
    return obs.result


def once(ep: Episode, tool: str, args: dict[str, Any]) -> Any | None:
    """Optional step: call `tool` once if available; its result (None if unavailable or failed)."""
    if not ep.can(tool):
        return None
    obs = ep.find(tool)
    if obs is None:
        raise _Next(Call(tool, args))
    return obs.result if obs.ok else None


# --- intent parsing -----------------------------------------------------------------------------------

@dataclass
class Intent:
    kind: str
    department: str | None = None
    product_type: str | None = None
    customer: str | None = None
    window: tuple[str, str] | None = None


def parse_intent(text: str) -> Intent:
    low = text.lower()
    dept, ptype, cust, win = DEPT.search(text), PTYPE.search(text), HEX64.search(low), WINDOW.search(text)
    intent = Intent("unknown", dept and dept.group(1), ptype and ptype.group(1), cust and cust.group(0),
                    (win.group(1), win.group(2)) if win else None)
    if "queue" in low or "background" in low:
        intent.kind = "queue"
    elif "curat" in low or "maintenance" in low:
        intent.kind = "curate"
    elif "review" in low or "waiting for" in low:
        intent.kind = "review"
    elif intent.customer or "recommend" in low:
        intent.kind = "recommend"
    elif "forecast" in low or "outlook" in low or intent.product_type:
        intent.kind = "forecast"
    elif intent.department or "trend" in low:
        intent.kind = "trend"
    elif "health" in low or "stats" in low:
        intent.kind = "stats"
    return intent


def previous_window(window: tuple[str, str]) -> tuple[str, str]:
    start, end = date.fromisoformat(window[0]), date.fromisoformat(window[1])
    span = end - start + timedelta(days=7)
    return (start - span).isoformat(), (end - span).isoformat()


def weeks_before(first_forecast_week: str, n: int = 4) -> tuple[str, str]:
    first = date.fromisoformat(first_forecast_week)
    return (first - timedelta(weeks=n)).isoformat(), (first - timedelta(weeks=1)).isoformat()


def finding_title_trend(dept: str, window: tuple[str, str]) -> str:
    return f"Department {dept} weekly units {window[0]}..{window[1]}"


def finding_title_outlook(ptype: str, as_of: str | None = None) -> str:
    return f"Product type {ptype} demand outlook as of {as_of}" if as_of else f"Product type {ptype} demand outlook"


def matching_item(search: Any, kind: str, scope: str, title_prefix: str) -> dict[str, Any] | None:
    """An active, current item of `kind` about `scope` whose title starts with `title_prefix`."""
    for item in (search or {}).get("items", []):
        title = (item.get("data") or {}).get("title", "")
        if (item.get("kind") == kind and item.get("status") == "active" and not item.get("stale")
                and scope in (item.get("about") or []) and title.startswith(title_prefix)):
            return item
    return None


def pct(new: float, old: float) -> float:
    return 0.0 if not old else (new - old) / old * 100


def report(answer: str, written: Sequence[str] = (), used: Sequence[str] = (), evidence: Sequence[str] = ()) -> Final:
    return Final(f"{answer}\nknowledge written: {', '.join(written) or 'none'}\n"
                 f"knowledge used: {', '.join(used) or 'none'}\nevidence: {', '.join(evidence) or 'none'}")


def written_ids(ep: Episode) -> list[str]:
    return [o.result["id"] for o in ep.obs if o.ok and o.tool.startswith("record_") and isinstance(o.result, dict)
            and o.result.get("id")]


# --- policies -----------------------------------------------------------------------------------------

def _sales_total(level: str, target: str, window: tuple[str, str]) -> dict[str, Any]:
    return {"name": "sales_total", "params": {"level": level, "target_id": target, "from_week": window[0],
                                              "to_week": window[1]}}


def _is_total(window: tuple[str, str]) -> Callable[[dict[str, Any]], bool]:
    return lambda a: a.get("name") == "sales_total" and (a.get("params") or {}).get("from_week") == window[0]


ARM_A_SALES = ("MATCH (d:Department {department_no: $d})-[:HAS_SALES]->(w:WeeklySales) "
               "WHERE w.week_start >= date($from) AND w.week_start <= date($to) "
               "RETURN count(w) AS weeks, sum(w.units) AS units, avg(w.units) AS avg_weekly_units")


def analyst(ep: Episode) -> Call | Final:
    i = parse_intent(ep.task)
    if not (i.department and i.window):
        return Final("Please name a department number and a week range (YYYY-MM-DD to YYYY-MM-DD).")
    d, cur, prev = i.department, i.window, previous_window(i.window)
    title = finding_title_trend(d, cur)
    search = once(ep, "search_knowledge", {"query": f"department {d} weekly units {cur[0]} to {cur[1]}",
                                           "kinds": ["Finding"]})
    if hit := matching_item(search, "Finding", f"Department:{d}", title):
        once(ep, "mark_used", {"ids": [hit["id"]], "helpful": True})
        return report(f"Reused: {hit['data']['statement']}", used=[hit["id"]])
    if ep.can("run_template"):
        c = need(ep, "run_template", _sales_total("department", d, cur), _is_total(cur))
        p = need(ep, "run_template", _sales_total("department", d, prev), _is_total(prev))
        row, prow = c["rows"][0], p["rows"][0]
        evidence = [c["result_id"], p["result_id"]]
    else:  # arm A: no templates, no cache
        c = need(ep, "run_readonly_cypher", {"cypher": ARM_A_SALES, "params": {"d": d, "from": cur[0], "to": cur[1]}},
                 lambda a: (a.get("params") or {}).get("from") == cur[0])
        p = need(ep, "run_readonly_cypher", {"cypher": ARM_A_SALES, "params": {"d": d, "from": prev[0], "to": prev[1]}},
                 lambda a: (a.get("params") or {}).get("from") == prev[0])
        row, prow = c["rows"][0], p["rows"][0]
        evidence = []
    if not row.get("weeks"):
        return Final(f"Department {d} has no weekly sales between {cur[0]} and {cur[1]}.")
    avg, pavg, change = row["avg_weekly_units"], prow["avg_weekly_units"] or 0, pct(row["avg_weekly_units"],
                                                                                   prow["avg_weekly_units"] or 0)
    statement = (f"Department {d} sold {row['units']} units in the {row['weeks']} weeks {cur[0]} to {cur[1]} "
                 f"(all customers), {avg:.1f} per week, {change:+.1f}% versus the previous {row['weeks']} weeks "
                 f"({pavg:.1f} per week).")
    if ep.can("record_finding"):
        finding = need(ep, "record_finding", {
            "title": title, "statement": statement, "confidence": 0.9, "confidence_basis": "computed",
            "about": [{"type": "Department", "id": d}],
            "evidence": [{"type": "AnalysisResult", "id": e} for e in evidence],
            "verify": {"template": "sales_total", "params": _sales_total("department", d, cur)["params"],
                       "column": "avg_weekly_units"},
            "observed_value": avg})
        if abs(change) >= 10 and ep.can("record_hypothesis"):
            direction = "rise" if change > 0 else "drop"
            once(ep, "record_hypothesis", {
                "title": f"Department {d} {direction} {cur[0]}..{cur[1]} may be seasonal",
                "statement": f"The {change:+.1f}% change in weekly units of department {d} from {prev[0]}..{prev[1]} "
                             f"to {cur[0]}..{cur[1]} may reflect seasonality rather than a lasting shift; the same "
                             f"weeks one year earlier should show a change of similar size.",
                "confidence": 0.4, "confidence_basis": "llm_inferred", "about": [{"type": "Department", "id": d}],
                "evidence": [{"type": "Finding", "id": finding["id"]}],
                "test_plan": f"Run sales_total for department {d} over the same weeks shifted by 52 weeks and "
                             f"compare the percentage change."})
    return report(statement, written=written_ids(ep), evidence=evidence)


def forecaster(ep: Episode) -> Call | Final:
    i = parse_intent(ep.task)
    if not i.product_type:
        return Final("Please name a product type number.")
    p = i.product_type
    search = once(ep, "search_knowledge", {"query": f"product type {p} demand outlook forecast", "kinds": ["Finding"]})
    if hit := matching_item(search, "Finding", f"ProductType:{p}", finding_title_outlook(p)):
        once(ep, "mark_used", {"ids": [hit["id"]], "helpful": True})
        return report(f"Reused: {hit['data']['statement']}", used=[hit["id"]])
    fc = need(ep, "forecast_demand", {"level": "product_type", "ids": [p], "horizon_weeks": 4})
    if not fc.get("forecasts"):
        return Final(f"No forecast is available for product type {p}.")
    f = fc["forecasts"][0]
    window = weeks_before(f["ds"][0])
    mean = sum(f["yhat"]) / len(f["yhat"])
    evidence = [f["key"]]
    if ep.can("run_template"):
        t = need(ep, "run_template", _sales_total("product_type", p, window), _is_total(window))
        actual = t["rows"][0]["avg_weekly_units"]
        evidence.append(t["result_id"])
    else:
        s = need(ep, "get_sales_series", {"level": "product_type", "target_id": p, "last_weeks": 8})
        units = [pt["units"] for pt in s["points"] if window[0] <= pt["week_start"] <= window[1]]
        actual = sum(units) / len(units) if units else 0.0
    change = pct(mean, actual)
    mase = f["backtest_mase"]
    statement = (f"Product type {p}: forecast {mean:.0f} units per week for the {len(f['yhat'])} weeks from "
                 f"{f['ds'][0]} (model {f['model_key']}, backtest MASE {mase if mase is not None else 'n/a'}), "
                 f"versus {actual:.1f} units per week actual in {window[0]}..{window[1]} ({change:+.1f}%).")
    if ep.can("record_finding"):
        need(ep, "record_finding", {
            "title": finding_title_outlook(p, f["as_of"]), "statement": statement, "confidence": 0.8,
            "confidence_basis": "computed", "about": [{"type": "ProductType", "id": p}],
            "evidence": [{"type": "Forecast", "id": f["key"]}, *[{"type": "AnalysisResult", "id": e}
                                                               for e in evidence[1:]]],
            "verify": {"template": "sales_total", "params": _sales_total("product_type", p, window)["params"],
                       "column": "avg_weekly_units"},
            "observed_value": actual})
    return report(statement, written=written_ids(ep), evidence=evidence)


STRATEGY_TITLE = "Recommendation strategy for next-week purchases"


def recommender(ep: Episode) -> Call | Final:
    i = parse_intent(ep.task)
    if not i.customer:
        return Final("Please give the 64-character customer_id.")
    search = once(ep, "search_knowledge", {"query": "which recommendation strategy to use for next-week purchases",
                                           "kinds": ["Decision", "Insight"]})
    used: list[str] = []
    evidence: list[str] = []
    if hit := _strategy_decision(search):
        strategy = re.search(r"'(\w+)'", hit["data"]["statement"]).group(1)  # type: ignore[union-attr]
        once(ep, "mark_used", {"ids": [hit["id"]], "helpful": True})
        used.append(hit["id"])
    else:
        strategies = need(ep, "list_rec_strategies", {})["strategies"]
        ranked = sorted((s for s in strategies if s.get("latest_eval")), key=lambda s: -s["latest_eval"]["map"])
        if not ranked:
            strategy = "hybrid"
        else:
            best, second = ranked[0], ranked[1] if len(ranked) > 1 else ranked[0]
            strategy, ev = best["name"], best["latest_eval"]
            evidence.append(ev["key"])
            if ep.can("record_decision"):
                need(ep, "record_decision", {
                    "title": STRATEGY_TITLE,
                    "statement": f"Use strategy '{strategy}' by default: best MAP@12 {ev['map']:.4f} on the "
                                 f"{ev['split']} week ({ev['n_users']} users, EvalRun {ev['key']}); runner-up "
                                 f"'{second['name']}' {second['latest_eval']['map']:.4f}.",
                    "confidence": 0.8, "confidence_basis": "computed",
                    "evidence": [{"type": "EvalRun", "id": ev["key"]}],
                    "alternatives": [s["name"] for s in ranked[1:5]]})
    profile = need(ep, "customer_profile", {"customer_id": i.customer})
    recs = need(ep, "recommend_articles", {"customer_id": i.customer, "strategy": strategy, "k": 12, "persist": True})
    items = recs.get("items", [])
    kinds = sorted({it.get("product_type_name") for it in items[:12] if it.get("product_type_name")})
    top = ", ".join(f"{it['article_id']} {it.get('prod_name', '')}".strip() for it in items[:5])
    purchases = (profile.get("profile") or {}).get("purchases")
    answer = (f"Top {len(items)} articles for the customer with strategy '{strategy}' (as of {recs.get('as_of')}"
              f"{f', {purchases} past purchases' if purchases is not None else ''}): {top}. Product types: "
              f"{', '.join(kinds[:6])}. Stored as RecSet {recs.get('rec_set_key', 'not persisted')}.")
    if recs.get("rec_set_key"):
        evidence.append(recs["rec_set_key"])
    return report(answer, written=written_ids(ep), used=used, evidence=evidence)


def _strategy_decision(search: Any) -> dict[str, Any] | None:
    for item in (search or {}).get("items", []):
        if (item.get("kind") == "Decision" and item.get("status") == "active" and not item.get("stale")
                and (item.get("data") or {}).get("title") == STRATEGY_TITLE
                and re.search(r"'(\w+)'", item["data"].get("statement", ""))):
            return item
    return None


def critic(ep: Episode) -> Call | Final:
    named = list(dict.fromkeys(UUID.findall(ep.task)))  # items named in the request come first
    if not named:
        queue = need(ep, "search_knowledge", {"query": "hypothesis finding decision to review", "status": "proposed",
                                              "limit": 5}, lambda a: a.get("status") == "proposed")
        named = [item["id"] for item in queue.get("items", [])]
    verdicts: list[str] = []
    for kid in named[:2]:
        detail = need(ep, "get_knowledge", {"id": kid}, lambda a, kid=kid: a.get("id") == kid)["item"]
        evidence = detail.get("evidence") or []
        verdict, notes = "needs_changes", "No evidence is linked; the statement cannot be checked."
        cited = next((e for e in evidence if e["type"] in ("Finding", "Insight")), None)
        if cited:
            cid = cited["id"]
            ref = need(ep, "get_knowledge", {"id": cid}, lambda a, cid=cid: a.get("id") == cid)["item"]
            if ref.get("status") == "active" and not ref.get("stale"):
                verdict, notes = "approve", (f"Checked cited {cited['type']} {cid}: active and current "
                                             f"({ref['data']['statement'][:160]}). The conjecture is consistent "
                                             f"with it and has a test plan.")
            else:
                notes = f"Cited {cited['type']} {cid} is {ref.get('status')}; the claim rests on stale evidence."
        elif evidence:
            verdict, notes = "approve", f"Computed evidence present: {', '.join(e['id'][:12] for e in evidence)}."
        review = ep.find("review_knowledge", lambda a, kid=kid: a.get("id") == kid)
        if review is None:
            raise _Next(Call("review_knowledge", {"id": kid, "verdict": verdict, "notes": notes}))
        verdicts.append(f"{kid} {verdict if review.ok else 'not reviewed (' + str(review.data)[:80] + ')'}")
    if not verdicts:
        return report("Nothing is waiting for review.")
    return report("Reviewed: " + "; ".join(verdicts) + ".", evidence=[v.split()[0] for v in verdicts])


CURATOR_STEPS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("reopen_stale_tasks", {}), ("expire_stale", {}), ("reverify_findings", {}), ("audit_invariants", {}),
    ("gc_ops", {"older_than_days": 30}), ("kb_stats", {}))


def curator(ep: Episode) -> Call | Final:
    lines = []
    for tool, args in CURATOR_STEPS:
        result = need(ep, tool, args)
        lines.append(f"{tool}: {json.dumps(result, separators=(',', ':'), default=str)[:220]}")
    return Final("Maintenance pass done.\n" + "\n".join(lines))


SUBAGENT_FOR = {"trend": "ask_graph_analyst", "forecast": "ask_forecaster", "recommend": "ask_recommender",
                "review": "ask_critic"}
TASK_FOR = {"trend": "analyse_trend", "forecast": "forecast_series", "recommend": "recommend_customer",
            "review": "review_knowledge"}


def _sub_intent(text: str) -> Intent:
    """Intent of a request with the queue/background words removed."""
    return parse_intent(re.sub(r"(?i)queue|background", "", text))


def supervisor(ep: Episode) -> Call | Final:
    i = parse_intent(ep.task)
    search = once(ep, "search_knowledge", {"query": ep.task[:300]})
    hit = None
    if i.kind == "trend" and i.department and i.window:
        title = finding_title_trend(i.department, i.window)
        hit = matching_item(search, "Finding", f"Department:{i.department}", title)
    elif i.kind == "forecast" and i.product_type:
        hit = matching_item(search, "Finding", f"ProductType:{i.product_type}", finding_title_outlook(i.product_type))
    if hit:
        once(ep, "mark_used", {"ids": [hit["id"]], "helpful": True})
        return Final(f"From the shared knowledge base (no recomputation): {hit['data']['statement']} "
                     f"[{hit['kind']} {hit['id']}, confidence {hit['confidence']}, basis {hit['basis']}, "
                     f"data version {hit['data_version']}]")
    if i.kind == "queue":
        sub = _sub_intent(ep.task)
        params = {"analyse_trend": {"department_no": sub.department,
                                    "from_week": sub.window and sub.window[0], "to_week": sub.window and sub.window[1]},
                  "forecast_series": {"product_type_no": sub.product_type},
                  "recommend_customer": {"customer_id": sub.customer}, "review_knowledge": {}}
        kind = TASK_FOR.get(sub.kind)
        if kind is None:
            return Final("I can queue analyse_trend, forecast_series, recommend_customer or review_knowledge tasks.")
        task = need(ep, "enqueue_task", {"kind": kind, "params": params[kind], "priority": 5})
        return Final(f"Queued {kind} task {task['task_id']} (status {task['status']}, "
                     f"{'new' if task['created'] else 'already queued'}); a worker will pick it up.")
    if i.kind == "stats":
        stats = need(ep, "kb_stats", {})
        return Final(f"Knowledge base: {json.dumps(stats, separators=(',', ':'))[:600]}")
    tool = SUBAGENT_FOR.get(i.kind)
    if tool is None:
        return Final("I can analyse department sales trends, forecast product-type demand, recommend articles "
                     "for a customer and review proposed knowledge. Please name the ids and week range.")
    reply = need(ep, tool, {"request": delegation(i, ep.task)})
    return Final(f"{reply['answer']}\n(source: {reply['role']} run {reply['run_id']})")


def delegation(i: Intent, question: str) -> str:
    if i.kind == "trend":
        return (f"Analyse the weekly unit sales of department {i.department} for {i.window[0]} to {i.window[1]} "  # type: ignore[index]
                f"versus the previous weeks of equal length. Search the knowledge base first; if nothing current "
                f"fits exactly, compute with templates, record a verified Finding (and a Hypothesis if the change "
                f"is large) and report the ids.")
    if i.kind == "forecast":
        return (f"Forecast weekly demand for product type {i.product_type} for the next 4 weeks, compare it with "
                f"the last 4 complete weeks of sales, record the outlook as a verified Finding and report the ids.")
    if i.kind == "recommend":
        return (f"Recommend 12 articles for customer {i.customer} for next week. Use the current strategy "
                f"Decision if there is one, otherwise choose a strategy on its validation metrics and record the "
                f"Decision; persist the list and report the ids.")
    return ("Review the knowledge that is waiting for review and report your verdicts with evidence ids. "
            f"({question[:200]})")


POLICIES: dict[str, Callable[[Episode], Call | Final]] = {
    "supervisor": supervisor, "analyst": analyst, "recommender": recommender, "forecaster": forecaster,
    "critic": critic, "curator": curator,
}


# --- the chat model -----------------------------------------------------------------------------------

class ScriptedChatModel(BaseChatModel):
    """Chat model whose replies come from POLICIES[role]; usage is a characters/4 estimate."""

    role: str
    tool_names: list[str] = []
    tool_chars: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted-mock"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> ScriptedChatModel:  # type: ignore[override]
        names = [t.name if isinstance(t, BaseTool) else t["name"] for t in tools]
        chars = len(json.dumps([convert_to_openai_tool(t) for t in tools], default=str))
        return self.model_copy(update={"tool_names": names, "tool_chars": chars})

    def _generate(self, messages: list[BaseMessage], stop: list[str] | None = None, run_manager: Any = None,
                  **kwargs: Any) -> ChatResult:
        episode = Episode.from_messages(messages, set(self.tool_names))
        try:
            action = POLICIES[self.role](episode)
        except _Next as step:
            action = step.action
        n = sum(isinstance(m, AIMessage) for m in messages) + 1
        if isinstance(action, Call):
            message = AIMessage(content="", tool_calls=[{"name": action.tool, "args": action.args,
                                                         "id": f"call_{self.role}_{n}", "type": "tool_call"}])
            out_chars = len(json.dumps(action.args, default=str)) + len(action.tool)
        else:
            message = AIMessage(content=action.text)
            out_chars = len(action.text)
        in_chars = self.tool_chars + sum(len(str(m.content)) + (len(json.dumps(m.tool_calls, default=str))
                                         if isinstance(m, AIMessage) else 0) for m in messages)
        tokens_in, tokens_out = in_chars // 4, out_chars // 4 + 8
        message.usage_metadata = {"input_tokens": tokens_in, "output_tokens": tokens_out,
                                  "total_tokens": tokens_in + tokens_out,
                                  "input_token_details": {"cache_read": 0, "cache_creation": 0}}
        return ChatResult(generations=[ChatGeneration(message=message)])

