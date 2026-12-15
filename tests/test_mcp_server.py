import asyncio
import os
import sys

import pytest

pytest.importorskip("mcp", reason="needs the agent packages")

from mcp import Client, StdioServerParameters

from cti_clusterer.mcp_server import MAX_SUMMARY_LENGTH, NOTICE, create_server


@pytest.fixture
def call(app, runner):
    """Call a tool of the server, which reads the demo articles."""
    runner.invoke(args=["demo"])

    async def call_tool(name, arguments):
        async with Client(create_server(app)) as client:
            return await client.call_tool(name, arguments)

    return lambda name, **arguments: asyncio.run(call_tool(name, arguments))


def test_stories_come_with_sources_cves_and_articles(call):
    result = call("search_stories", query="examplevpn").structured_content
    story = result["stories"][0]
    assert story["cves"] == ["CVE-2099-10421"]
    assert story["sources"] == ["Demo Security Wire", "Demo-CERT (DE)", "Sample Threat Journal"]
    assert len(story["articles"]) == 3


def test_search_finds_words_in_any_order(call):
    # As one phrase, "hospital ransomware" occurs in no article.
    result = call("search_stories", query="hospital ransomware").structured_content
    assert "Otter42" in result["stories"][0]["headline"]


def test_empty_query_returns_the_most_covered_stories(call):
    result = call("search_stories", limit=2).structured_content
    assert len(result["stories"]) == 2
    assert result["total"] > 2
    assert "ExampleVPN" in result["stories"][0]["headline"]


def test_articles_for_cve_ignores_case(call):
    result = call("articles_for_cve", cve="cve-2099-10421").structured_content
    assert result["total"] == 4
    assert all("CVE-2099-10421" in article["cves"] for article in result["articles"])


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("search_stories", {"days": 1000}),
        ("search_stories", {"limit": 0}),
        ("search_stories", {"query": "x" * 101}),
        ("articles_for_cve", {"cve": "' OR 1=1"}),
        ("articles_for_cve", {}),
    ],
)
def test_arguments_outside_the_limits_are_rejected(call, tool, arguments):
    assert call(tool, **arguments).is_error


def test_results_are_marked_as_data_and_kept_short(app, call):
    from cti_clusterer.collector import Entry, store_entries

    with app.app_context():
        store_entries([Entry("Wire", "LongRead", "https://example.com/long", "word " * 300, None)])
    result = call("search_stories", query="longread").structured_content
    assert result["notice"] == NOTICE
    assert len(result["stories"][0]["articles"][0]["summary"]) <= MAX_SUMMARY_LENGTH + 2


def test_server_starts_from_the_command_line(tmp_path):
    """A client such as Claude Desktop starts the server as its own process."""
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "flask", "--app", "cti_clusterer", "mcp"],
        env={**os.environ, "CTI_INSTANCE_PATH": str(tmp_path)},
    )

    async def list_tools():
        async with Client(server) as client:
            return (await client.list_tools()).tools

    tools = asyncio.run(list_tools())
    assert {tool.name for tool in tools} >= {"search_stories", "articles_for_cve"}
    assert all(tool.annotations.read_only_hint for tool in tools)
