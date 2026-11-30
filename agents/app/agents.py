"""Supervisor and specialists built with langchain.agents.create_agent (subagents-as-tools pattern).

Every invocation is one gateway Run. Specialists are stateless: a fresh conversation per call, no checkpointer.
The supervisor keeps an append-only thread in a SQLite checkpointer."""

from __future__ import annotations

import sqlite3
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx
from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware, ToolErrorMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import BaseTool, StructuredTool, ToolException
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .clients import Gateway, Ml, ToolFailure
from .config import Settings
from .llm import make_model
from .prompts import system_prompt
from .runs import RunContext, Usage, open_run
from .tools.render import render
from .tools.toolsets import SUBAGENTS, build_tools

SUBAGENT_DESCRIPTIONS = {
    "ask_graph_analyst": "Delegate to the graph analyst: sales trends of departments, product types or index "
                         "groups over week ranges, catalogue and segment questions, graph analytics. It records "
                         "verified Findings and Hypotheses.",
    "ask_recommender": "Delegate to the recommender: next-week article recommendations for one customer_id and "
                       "the choice of recommendation strategy (recorded as a Decision).",
    "ask_forecaster": "Delegate to the forecaster: weekly demand forecasts for product types, departments, index "
                      "groups or the total, compared with recent sales and recorded as a Finding.",
    "ask_critic": "Delegate to the critic: review proposed or disputed knowledge against its evidence, or write "
                  "an explanation that must cite checked evidence ids.",
}


class DelegateArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: str = Field(min_length=10, max_length=4000,
                         description="Complete, self-contained request: objective, exact ids and week ranges, what "
                                     "to record and the output you need. The specialist sees nothing else.")


def on_tool_error(exc: Exception, request: Any) -> str | None:
    """Tool failures go back to the model as an error ToolMessage; anything else propagates."""
    if isinstance(exc, (ToolException, ToolFailure, httpx.HTTPError, ValidationError)):
        return f"ERROR from {request.tool_call['name']}: {exc}"
    return None


def run_agent(agent: Any, inputs: dict[str, Any], config: dict[str, Any], usage: Usage,
              seen: frozenset[str] = frozenset()) -> list[BaseMessage]:
    """Run `agent` and return the messages it added (those not in `seen`). Their usage is counted even when
    the run fails midway, so a failed Run still carries the tokens it spent."""
    messages: list[BaseMessage] = []
    try:
        for state in agent.stream(inputs, config, stream_mode="values"):
            messages = [m for m in state.get("messages", []) if m.id not in seen]
    finally:
        usage.add_messages(messages)
    return messages


def final_text(messages: list[BaseMessage]) -> str:
    for message in reversed(messages):
        if isinstance(message, AIMessage) and message.text.strip():
            return message.text.strip()
    return ""


@dataclass
class AskResult:
    answer: str
    run_id: str
    thread_id: str
    arm: str | None
    usage: dict[str, int]
    latency_ms: int
    steps: list[dict[str, Any]]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class AgentSystem:
    def __init__(self, settings: Settings, checkpointer: BaseCheckpointSaver | None = None) -> None:
        self.settings = settings
        self.gateway = Gateway(settings.gateway_url, settings.http_timeout_s)
        self.ml = Ml(settings.ml_url, settings.ml_timeout_s)
        self.checkpointer = checkpointer
        self._models: dict[str, BaseChatModel] = {}

    @classmethod
    def open(cls, settings: Settings) -> AgentSystem:
        """System with the SQLite checkpointer for supervisor threads (the file lives on a volume)."""
        path = Path(settings.checkpoint_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        saver = SqliteSaver(sqlite3.connect(str(path), check_same_thread=False))
        saver.setup()
        return cls(settings, saver)

    def close(self) -> None:
        self.gateway.close()
        self.ml.close()
        if isinstance(self.checkpointer, SqliteSaver):
            self.checkpointer.conn.close()

    # --- construction -------------------------------------------------------------------------------

    def model(self, role: str) -> BaseChatModel:
        if role not in self._models:
            self._models[role] = make_model(role, self.settings)
        return self._models[role]

    def model_label(self, role: str) -> str:
        name = self.settings.models[role]
        return name if self.settings.llm_mode == "anthropic" else f"mock({name})"

    def middleware(self, role: str) -> list[Any]:
        limits = self.settings.limits
        supervisor = role == "supervisor"
        stack: list[Any] = [
            ToolErrorMiddleware(on_tool_error),
            ToolCallLimitMiddleware(run_limit=limits.supervisor_tool_calls if supervisor else limits.tool_calls,
                                    exit_behavior="continue"),
            ModelCallLimitMiddleware(run_limit=limits.supervisor_model_calls if supervisor else limits.model_calls,
                                     exit_behavior="end"),
        ]
        if self.settings.llm_mode == "anthropic":
            from langchain_anthropic.middleware import AnthropicPromptCachingMiddleware

            # Marks the system prompt and the last tool definition: tools + system form the cached prefix.
            stack.append(AnthropicPromptCachingMiddleware(ttl="5m", unsupported_model_behavior="ignore"))
        return stack

    def tools(self, role: str, ctx: RunContext) -> list[BaseTool]:
        return list(build_tools(role, ctx, self.gateway, self.ml,
                                subagent=lambda name: self.subagent_tool(ctx, name)))

    def build(self, role: str, ctx: RunContext) -> Any:
        return create_agent(
            self.model(role), self.tools(role, ctx), system_prompt=system_prompt(role),
            middleware=self.middleware(role), name=role,
            # Specialists are stateless (False: never inherit the supervisor's checkpointer).
            checkpointer=self.checkpointer if role == "supervisor" else False,
        )

    # --- specialists ---------------------------------------------------------------------------------

    def execute(self, role: str, request: str, ctx: RunContext) -> str:
        """Run specialist `role` on `request` inside the already open run `ctx`."""
        agent = self.build(role, ctx)
        messages = run_agent(agent, {"messages": [HumanMessage(request)]},
                             {"recursion_limit": self.settings.limits.recursion}, ctx.usage)
        ctx.answer = final_text(messages)
        return ctx.answer

    def specialist(self, role: str, request: str, *, parent: RunContext | None = None, thread_id: str | None = None,
                   arm: str | None = None, experiment: str | None = None) -> RunContext:
        with open_run(self.gateway, role=role, agent_id=self.settings.agent_id(role), goal=request,
                      model=self.model_label(role), parent=parent, thread_id=thread_id, arm=arm,
                      experiment=experiment) as ctx:
            self.execute(role, request, ctx)
        return ctx

    def subagent_tool(self, parent: RunContext, name: str) -> BaseTool:
        role = SUBAGENTS[name]

        def run(request: str) -> str:
            started = time.perf_counter()
            try:
                child = self.specialist(role, request, parent=parent)
            except Exception as exc:  # the child run is already ended as failed; tell the supervisor why
                parent.record(name, False, started, "agent", note=type(exc).__name__)
                raise ToolException(f"the {role} run failed: {type(exc).__name__}: {exc}") from exc
            parent.record(name, True, started, "agent", note=f"run {child.run_id[:8]}")
            return render({"role": role, "run_id": child.run_id, "answer": child.answer,
                           "knowledge_written": child.produced, "knowledge_used": child.used})

        return StructuredTool.from_function(func=run, name=name, description=SUBAGENT_DESCRIPTIONS[name],
                                            args_schema=DelegateArgs)

    # --- supervisor ----------------------------------------------------------------------------------

    def ask(self, question: str, *, thread_id: str | None = None, arm: str | None = None,
            experiment: str | None = None) -> AskResult:
        thread_id = thread_id or f"thread-{uuid.uuid4().hex[:12]}"
        started = time.perf_counter()
        with open_run(self.gateway, role="supervisor", agent_id=self.settings.agent_id("supervisor"), goal=question,
                      model=self.model_label("supervisor"), thread_id=thread_id, arm=arm,
                      experiment=experiment) as ctx:
            agent = self.build("supervisor", ctx)
            # An arm-A supervisor has another tool list, so it gets its own thread (append-only history).
            config = {"configurable": {"thread_id": f"A:{thread_id}" if arm == "A" else thread_id},
                      "recursion_limit": self.settings.limits.supervisor_recursion}
            before: frozenset[str] = frozenset()
            if self.checkpointer is not None:
                before = frozenset(m.id for m in agent.get_state(config).values.get("messages", []))
            new = run_agent(agent, {"messages": [HumanMessage(question)]}, config, ctx.usage, before)
            ctx.answer = final_text(new)
        return AskResult(answer=ctx.answer or "", run_id=ctx.run_id, thread_id=thread_id, arm=arm,
                         usage=ctx.tree_usage().as_dict(), latency_ms=int((time.perf_counter() - started) * 1000),
                         steps=[asdict(s) for s in ctx.trace])

    def curate(self, *, experiment: str | None = None) -> RunContext:
        return self.specialist("curator", "Run one maintenance pass over the shared knowledge base.",
                               thread_id=f"curate-{uuid.uuid4().hex[:8]}", experiment=experiment)
