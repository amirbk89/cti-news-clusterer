import asyncio

import pytest

pytest.importorskip("mcp", reason="needs the agent packages")

from mcp import Client

from cti_clusterer import agent
from cti_clusterer.mcp_server import create_server

from helpers import ScriptedModel, model_reply


@pytest.fixture
def ask(app, runner):
    """Ask the agent a question about the demo articles, with a scripted model."""
    runner.invoke(args=["demo"])

    async def run(model):
        async with Client(create_server(app)) as tools:
            return await agent.ask("Who attacked the hospital?", tools, model, "scripted")

    return lambda model: asyncio.run(run(model))


def test_tool_result_is_sent_back_to_the_model(ask):
    model = ScriptedModel(
        model_reply(tool="search_stories", arguments='{"query": "hospital"}'),
        model_reply("Otter42, according to Demo Security Wire."),
    )
    answer = ask(model)

    assert answer.text == "Otter42, according to Demo Security Wire."
    assert answer.tool_calls == ['search_stories({"query": "hospital"})']
    assert answer.rejected_calls == 0
    assert (answer.input_tokens, answer.output_tokens) == (200, 20)

    first, second = model.requests
    assert {tool["function"]["name"] for tool in first["tools"]} >= {"search_stories"}
    assert [message["role"] for message in second["messages"]] == [
        "system",
        "user",
        "assistant",
        "tool",
    ]
    assert "Otter42" in second["messages"][-1]["content"]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("delete_articles", "{}"),
        ("search_stories", '{"days": 1000}'),
        ("search_stories", "not JSON"),
        ("search_stories", "[]"),
    ],
)
def test_model_is_told_about_a_wrong_tool_call(ask, tool, arguments):
    model = ScriptedModel(model_reply(tool=tool, arguments=arguments), model_reply("NOT FOUND"))
    answer = ask(model)
    assert answer.rejected_calls == 1
    assert model.requests[1]["messages"][-1]["role"] == "tool"
    assert answer.text == "NOT FOUND"


def test_agent_stops_when_the_model_never_answers(ask):
    endless = [model_reply(tool="search_stories") for _ in range(agent.MAX_STEPS + 1)]
    answer = ask(ScriptedModel(*endless))
    assert answer.text == ""
    assert len(answer.tool_calls) == agent.MAX_STEPS


def test_ask_command_explains_a_missing_model(runner, monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")  # nothing listens here
    result = runner.invoke(args=["ask", "Who attacked the hospital?"])
    assert result.exit_code == 1
    assert "The language model did not answer: Connection error." in result.output


def test_ask_command_prints_the_answer(runner, monkeypatch):
    runner.invoke(args=["demo"])
    model = ScriptedModel(
        model_reply(tool="search_stories", arguments='{"query": "otter42"}'),
        model_reply("Otter42."),
    )
    monkeypatch.setattr(agent, "connect_model", lambda: (model, "scripted"))
    output = runner.invoke(args=["ask", "Who attacked the hospital?"]).output
    assert output.startswith("Otter42.\n")
    assert 'search_stories({"query": "otter42"})' in output
