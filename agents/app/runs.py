"""Run lifecycle: every agent invocation is one gateway Run (runs/start ... runs/end) carrying its token
usage, linked to its parent run, with a client-side trace of the tool calls it made."""

from __future__ import annotations

import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage

from .clients import Caller, Gateway


@dataclass
class Usage:
    """Token usage summed from the model responses' usage_metadata.

    tokens_in is LangChain's input_tokens, which for Anthropic already includes cache reads and cache writes;
    cache_read and cache_write are the parts of it served from / written to the prompt cache."""

    tokens_in: int = 0
    tokens_out: int = 0
    cache_read: int = 0
    cache_write: int = 0
    model_calls: int = 0

    def add_message(self, message: BaseMessage) -> None:
        meta = getattr(message, "usage_metadata", None) if isinstance(message, AIMessage) else None
        if not meta:
            return
        details = meta.get("input_token_details") or {}
        self.tokens_in += int(meta.get("input_tokens") or 0)
        self.tokens_out += int(meta.get("output_tokens") or 0)
        self.cache_read += int(details.get("cache_read") or 0)
        # langchain-anthropic zeroes cache_creation when the API splits the write by TTL, so add the split too.
        self.cache_write += sum(int(details.get(k) or 0) for k in
                                ("cache_creation", "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens"))
        self.model_calls += 1

    def add_messages(self, messages: Iterable[BaseMessage]) -> None:
        for message in messages:
            self.add_message(message)

    def merge(self, other: Usage) -> None:
        for key, value in asdict(other).items():
            setattr(self, key, getattr(self, key) + value)

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass
class Step:
    """One tool call as seen by the agent (gateway calls also leave a ToolCall node in the graph)."""

    depth: int
    role: str
    tool: str
    ok: bool
    ms: int
    service: str
    cache_hit: bool = False
    tool_call_id: str | None = None
    note: str = ""

    def line(self) -> str:
        status = "ok " if self.ok else "ERR"
        cache = " cache-hit" if self.cache_hit else ""
        note = f"  {self.note}" if self.note else ""
        return f"{'  ' * self.depth}{self.role:<11} {self.tool:<24} {status} {self.ms:>6} ms{cache}{note}"


@dataclass
class RunContext:
    role: str
    agent_id: str
    run_id: str
    goal: str
    model: str | None
    thread_id: str | None = None
    arm: str | None = None
    experiment: str | None = None
    depth: int = 0
    trace: list[Step] = field(default_factory=list)  # shared by the whole run tree
    usage: Usage = field(default_factory=Usage)
    produced: list[str] = field(default_factory=list)  # knowledge ids this run created or reinforced
    used: list[str] = field(default_factory=list)  # knowledge ids this run marked as used
    children: list[RunContext] = field(default_factory=list)
    answer: str | None = None  # final text, stored (shortened) as the Run summary
    status: str = "completed"  # run status reported at the end unless an exception escapes

    @property
    def caller(self) -> Caller:
        return Caller(self.role, self.agent_id, self.run_id)

    @property
    def kb_enabled(self) -> bool:
        """Arm A of the experiment runs without the shared knowledge base and the template cache."""
        return self.arm != "A"

    def tree_usage(self) -> Usage:
        total = Usage()
        total.merge(self.usage)
        for child in self.children:
            total.merge(child.tree_usage())
        return total

    def record(self, tool: str, ok: bool, started: float, service: str, *, cache_hit: bool = False,
               tool_call_id: str | None = None, note: str = "") -> None:
        self.trace.append(Step(self.depth, self.role, tool, ok, int((time.perf_counter() - started) * 1000),
                               service, cache_hit, tool_call_id, note))

    def summary(self) -> dict[str, Any]:
        return {"role": self.role, "run_id": self.run_id, "produced": self.produced, "used": self.used,
                "usage": self.usage.as_dict()}


@contextmanager
def open_run(gateway: Gateway, *, role: str, agent_id: str, goal: str, model: str | None,
             parent: RunContext | None = None, thread_id: str | None = None, arm: str | None = None,
             experiment: str | None = None) -> Iterator[RunContext]:
    """Start a run, yield its context, and end it with the usage collected meanwhile (failed on error)."""
    if parent is not None:
        thread_id = thread_id or parent.thread_id
        arm = arm or parent.arm
        experiment = experiment or parent.experiment
    run_id = gateway.start_run(goal=goal, role=role, agent_id=agent_id, model=model, thread_id=thread_id,
                               parent_run_id=parent.run_id if parent else None, arm=arm, experiment=experiment)
    ctx = RunContext(role=role, agent_id=agent_id, run_id=run_id, goal=goal, model=model, thread_id=thread_id,
                     arm=arm, experiment=experiment, depth=parent.depth + 1 if parent else 0,
                     trace=parent.trace if parent else [])
    if parent is not None:
        parent.children.append(ctx)
    summary = None
    try:
        yield ctx
    except BaseException as exc:
        ctx.status, summary = "failed", f"{type(exc).__name__}: {exc}"[:500]
        raise
    finally:
        gateway.end_run(run_id, status=ctx.status, tokens_in=ctx.usage.tokens_in, tokens_out=ctx.usage.tokens_out,
                        cache_read_tokens=ctx.usage.cache_read,
                        summary=summary or ctx.answer)
