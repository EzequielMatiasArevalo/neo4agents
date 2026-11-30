"""The real Claude path without a Claude key: ChatAnthropic talks to a local fake Messages endpoint that
records every request and answers with scripted tool_use / end_turn responses. The agents run their real
loop (real gateway tools, real runs), so this checks what is sent to Anthropic and how the answers and usage
flow back. It does not check how Anthropic's servers treat the requests."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from langchain_anthropic.chat_models import convert_to_anthropic_tool

from app.agents import AgentSystem
from app.config import ROLES, load_settings
from app.llm import FALLBACK_BETA
from app.prompts import system_prompt
from app.runs import RunContext
from app.tools.toolsets import tool_names

from .conftest import PREFIX, Reader

FAKE_KEY = "test-key-not-a-real-credential"


class FakeAnthropic:
    """Stateless script: a conversation that has no tool_result yet gets a tool call, otherwise a final text."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.fail_models: set[str] = set()  # these models get a 400 once the conversation has a tool_result
        self.lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - http.server API
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with fake.lock:
                    fake.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                          "body": body})
                    n = len(fake.requests)
                status, response = fake.respond(body, n)
                payload = json.dumps(response).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def respond(self, body: dict[str, Any], n: int) -> tuple[int, dict[str, Any]]:
        tools = [t["name"] for t in body.get("tools", [])]
        has_result = any(isinstance(m["content"], list) and any(b.get("type") == "tool_result" for b in m["content"])
                         for m in body["messages"] if m["role"] == "user")
        if has_result and body["model"] in self.fail_models:
            return 400, {"type": "error", "error": {"type": "invalid_request_error", "message": "simulated 400"}}
        write = 1000 if n == 1 else 0
        # The real API also reports the cache write split by TTL (cache_creation).
        usage = {"input_tokens": 200, "output_tokens": 50, "cache_read_input_tokens": 0 if n == 1 else 1000,
                 "cache_creation_input_tokens": write,
                 "cache_creation": {"ephemeral_5m_input_tokens": write, "ephemeral_1h_input_tokens": 0}}
        base = {"id": f"msg_{n}", "type": "message", "role": "assistant", "model": body["model"],
                "stop_sequence": None, "usage": usage}
        if has_result:
            return 200, {**base, "stop_reason": "end_turn", "content": [
                {"type": "thinking", "thinking": "", "signature": f"sig-final-{n}"},
                {"type": "text", "text": f"final answer {n}\nknowledge written: none"}]}
        if "ask_forecaster" in tools:
            call = {"name": "ask_forecaster", "input": {"request": "Forecast weekly demand for product type 272."}}
        else:
            call = {"name": "search_knowledge", "input": {"query": "demand outlook product type 272"}}
        return 200, {**base, "stop_reason": "tool_use", "content": [
            {"type": "thinking", "thinking": "", "signature": f"sig-{n}"},
            {"type": "tool_use", "id": f"toolu_{n}", **call}]}


@pytest.fixture(scope="module")
def fake() -> Iterator[FakeAnthropic]:
    server = FakeAnthropic()
    yield server
    server.server.shutdown()


@pytest.fixture(scope="module")
def claude(fake: FakeAnthropic, tmp_path_factory: pytest.TempPathFactory) -> Iterator[AgentSystem]:
    mp = pytest.MonkeyPatch()
    mp.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    settings = load_settings(llm_mode="anthropic", anthropic_base_url=fake.url, agent_prefix=f"{PREFIX}-wire",
                             checkpoint_path=str(tmp_path_factory.mktemp("cpw") / "cp.sqlite"))
    system = AgentSystem.open(settings)
    yield system
    system.close()
    mp.undo()


def role_of(request: dict[str, Any]) -> str:
    system_text = "".join(b["text"] for b in request["body"]["system"])
    return next(r for r in ROLES if system_text == system_prompt(r))


def test_supervisor_and_specialist_requests_follow_the_claude_rules(claude: AgentSystem, fake: FakeAnthropic,
                                                                   reader: Reader) -> None:
    fake.requests.clear()
    result = claude.ask("What is the demand outlook for product type 272?")
    assert result.answer.startswith("final answer")
    by_role: dict[str, list[dict[str, Any]]] = {}
    for req in fake.requests:
        by_role.setdefault(role_of(req), []).append(req)
    assert [len(by_role[r]) for r in ("supervisor", "forecaster")] == [2, 2]

    for role, requests in by_role.items():
        for req in requests:
            body, headers = req["body"], req["headers"]
            assert body["model"] == claude.settings.models[role]
            assert body["max_tokens"] == 16000
            assert body["thinking"] == {"type": "adaptive"}
            assert body["output_config"] == {"effort": claude.settings.efforts[role]}
            for forbidden in ("temperature", "top_p", "top_k", "tool_choice"):
                assert forbidden not in body, (role, forbidden)
            assert headers["anthropic-version"] == "2023-06-01"
            assert headers["x-api-key"] == FAKE_KEY
            # Server-side refusal fallback (beta) on Opus 5.5 / Sonnet 5.5.
            assert body["fallbacks"] == "default" and FALLBACK_BETA in headers["anthropic-beta"]
            # Prompt caching: breakpoints on the system prompt and on the last tool definition.
            assert body["system"][-1]["cache_control"] == {"type": "ephemeral", "ttl": "5m"}
            assert body["tools"][-1]["cache_control"] == {"type": "ephemeral", "ttl": "5m"}
            assert [t["name"] for t in body["tools"]] == tool_names(role)
        first, second = requests
        # Fixed system prompt and tool list: the cached prefix is byte-identical between calls.
        assert json.dumps(first["body"]["tools"]) == json.dumps(second["body"]["tools"])
        assert first["body"]["system"] == second["body"]["system"]
        # Append-only history: the first turn is replayed unchanged, thinking block and signature included.
        assert second["body"]["messages"][0] == first["body"]["messages"][0]
        assistant = second["body"]["messages"][1]
        assert assistant["role"] == "assistant"
        thinking = assistant["content"][0]
        assert thinking["type"] == "thinking" and re.match(r"sig-\d+", thinking["signature"])
        assert assistant["content"][-1]["type"] == "tool_use"
        tool_result = second["body"]["messages"][2]["content"][0]
        assert tool_result["type"] == "tool_result" and tool_result["tool_use_id"] == assistant["content"][-1]["id"]

    root = reader.run(result.run_id)
    child = reader.run(root["children"][0])
    assert root["model"] == "claude-opus-5-5" and child["model"] == "claude-sonnet-5-5"
    assert "search_knowledge" in child["tools"]
    # Usage from the responses: LangChain's input_tokens includes cache reads and writes.
    expected = {"tokens_in": 4 * 200 + 1000 + 3 * 1000, "tokens_out": 4 * 50, "cache_read": 3000,
                "cache_write": 1000}
    assert {k: result.usage[k] for k in expected} == expected
    assert root["tokens_in"] + child["tokens_in"] == expected["tokens_in"]
    assert root["cache_read"] + child["cache_read"] == 3000


def test_haiku_critic_gets_no_fallback_beta(claude: AgentSystem, fake: FakeAnthropic) -> None:
    fake.requests.clear()
    claude.specialist("critic", "Review the knowledge that is waiting for review.")
    assert fake.requests and all(r["body"]["model"] == "claude-haiku-5-5" for r in fake.requests)
    for req in fake.requests:
        assert "fallbacks" not in req["body"] and "anthropic-beta" not in req["headers"]
        assert req["body"]["output_config"] == {"effort": "medium"} and req["body"]["thinking"] == {"type": "adaptive"}


def test_a_run_that_fails_midway_still_records_the_tokens_it_spent(claude: AgentSystem, fake: FakeAnthropic,
                                                                    reader: Reader) -> None:
    from anthropic import BadRequestError

    fake.requests.clear()
    fake.fail_models = {"claude-sonnet-5-5"}
    try:
        with pytest.raises(BadRequestError):
            claude.specialist("forecaster", "Forecast weekly demand for product type 272 for the next 4 weeks.")
    finally:
        fake.fail_models = set()
    assert len(fake.requests) == 2  # one answered call, then the 400
    run_id = reader.cypher("MATCH (r:Run:Ops)-[:BY]->(:Agent {id: $agent}) RETURN r.id AS id "
                           "ORDER BY r.started_at DESC LIMIT 1", agent=claude.settings.agent_id("forecaster"))[0]["id"]
    run = reader.run(run_id)
    assert run["status"] == "failed"
    assert (run["tokens_in"], run["tokens_out"], run["cache_read"]) == (1200, 50, 0)  # the first call's usage


@pytest.mark.parametrize("role", ROLES)
def test_every_tool_converts_to_a_valid_anthropic_definition(claude: AgentSystem, role: str) -> None:
    ctx = RunContext(role=role, agent_id="x", run_id="x", goal="schema check", model=None)
    for tool in claude.tools(role, ctx):
        spec = convert_to_anthropic_tool(tool)
        assert re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", spec["name"]) and spec["description"]
        assert spec["input_schema"]["type"] == "object"
        json.dumps(spec)
