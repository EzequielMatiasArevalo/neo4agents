"""Usage accounting: model usage_metadata -> Run token fields, per run, with subagent runs linked."""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage

from app.agents import AgentSystem
from app.fixtures import Fixtures
from app.runs import Usage

from .conftest import Reader


def test_usage_sums_input_output_and_cache_tokens() -> None:
    usage = Usage()
    usage.add_messages([
        HumanMessage("ignored"),
        AIMessage("a", usage_metadata={"input_tokens": 1200, "output_tokens": 50, "total_tokens": 1250,
                                       "input_token_details": {"cache_read": 0, "cache_creation": 1000}}),
        AIMessage("b", usage_metadata={"input_tokens": 1300, "output_tokens": 40, "total_tokens": 1340,
                                       "input_token_details": {"cache_read": 1000}}),
        AIMessage("no usage"),
    ])
    assert usage.as_dict() == {"tokens_in": 2500, "tokens_out": 90, "cache_read": 1000, "cache_write": 1000,
                               "model_calls": 2}


def test_runs_record_their_own_usage_and_link_subagent_runs(system: AgentSystem, fx: Fixtures,
                                                            reader: Reader) -> None:
    result = system.ask(f"Forecast demand for product type {fx.product_types[6]} for the next four weeks.",
                        arm="B", experiment="test-usage")
    root = reader.run(result.run_id)
    assert root["status"] == "completed" and root["model"].startswith("mock(")
    assert (root["arm"], root["experiment"], root["thread_id"]) == ("B", "test-usage", result.thread_id)
    total = root["tokens_in"]
    for child_id in root["children"]:
        child = reader.run(child_id)
        assert child["parent"] == result.run_id and child["thread_id"] == result.thread_id
        assert child["arm"] == "B" and child["experiment"] == "test-usage"
        assert child["tokens_in"] > 0 and child["tokens_out"] > 0
        total += child["tokens_in"]
    assert root["tokens_in"] > 0
    assert total == result.usage["tokens_in"]  # the tree total equals what the graph recorded per run
    assert result.usage["model_calls"] >= 2


def test_failed_runs_are_ended_as_failed(system: AgentSystem, reader: Reader) -> None:
    from app.runs import open_run

    run_id = None
    try:
        with open_run(system.gateway, role="analyst", agent_id=f"{system.settings.agent_prefix}-analyst",
                      model=None, goal="test: failing run") as ctx:
            run_id = ctx.run_id
            ctx.usage.tokens_in = 7
            raise RuntimeError("simulated failure")
    except RuntimeError:
        pass
    run = reader.run(run_id)  # type: ignore[arg-type]
    assert run["status"] == "failed" and run["tokens_in"] == 7
