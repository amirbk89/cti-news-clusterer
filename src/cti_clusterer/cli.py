"""Command-line tasks, run as `flask --app cti_clusterer <command>`."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Coroutine
from importlib import import_module
from types import ModuleType
from typing import Any

import click
from flask import Flask, current_app
from flask.cli import with_appcontext

from .clustering import cluster_articles
from .collector import collect, store_entries
from .demo import demo_entries
from .feeds import load_feeds
from .models import db, recent_articles


@click.command("collect")
@click.option("--loop", is_flag=True, help="Keep running and collect again after each interval.")
@click.option(
    "--interval",
    type=click.IntRange(min=60),
    default=1800,
    show_default=True,
    envvar="COLLECT_INTERVAL_SECONDS",
    help="Seconds between runs when --loop is set.",
)
@with_appcontext
def collect_command(loop: bool, interval: int) -> None:
    """Fetch the configured feeds and store new articles."""
    while True:
        feeds = load_feeds(current_app.config["FEEDS_FILE"])
        for result in collect(feeds, timeout=current_app.config["REQUEST_TIMEOUT"]):
            if result.error:
                click.echo(f"{result.feed}: failed ({result.error})", err=True)
            else:
                click.echo(f"{result.feed}: {result.new_articles} new")
        db.session.remove()
        if not loop:
            break
        click.echo(f"Next run in {interval} s.")
        time.sleep(interval)


@click.command("stories")
@click.option("--days", type=click.IntRange(min=1), help="Look back this many days.")
@click.option("--threshold", type=click.FloatRange(0, 1), help="Cosine distance threshold.")
@with_appcontext
def stories_command(days: int | None, threshold: float | None) -> None:
    """Print the stories that group two or more articles."""
    config = current_app.config
    if threshold is None:
        threshold = config["CLUSTER_DISTANCE_THRESHOLD"]
    articles = recent_articles(days or config["DEFAULT_DAYS"])
    stories = cluster_articles(articles, distance_threshold=threshold)
    grouped = [story for story in stories if story.size > 1]
    click.echo(f"{len(articles)} articles -> {len(stories)} stories ({len(grouped)} with 2+)\n")
    for story in grouped:
        click.echo(f"[{story.size}] {story.headline}")
        details = ", ".join(story.keywords)
        if story.cves:
            details += " | " + ", ".join(story.cves)
        click.echo(f"    {details}")
        for article in story.articles:
            click.echo(f"    - {article.source}: {article.title}")
        click.echo()


@click.command("demo")
@with_appcontext
def demo_command() -> None:
    """Load a few fictional articles so the app can be tried without network access."""
    click.echo(f"Loaded {store_entries(demo_entries())} demo article(s).")


def _agent_module(name: str) -> ModuleType:
    """Import a module that needs the optional `agent` packages."""
    try:
        return import_module(f"{__package__}.{name}")
    except ImportError as exc:
        hint = 'Install the agent packages first: pip install -e ".[agent]"'
        raise click.ClickException(hint) from exc


def _run_agent(coroutine: Coroutine) -> Any:
    """Run the agent and explain a failed connection to the language model in one line."""
    from openai import OpenAIError

    reason = None
    try:
        return asyncio.run(coroutine)
    except* OpenAIError as group:  # the MCP client wraps errors in exception groups
        error = group
        while isinstance(error, BaseExceptionGroup):
            error = error.exceptions[0]
        reason = f"The language model did not answer: {error}"
    raise click.ClickException(f"{reason} Check LLM_BASE_URL, LLM_MODEL and LLM_API_KEY.")


@click.command("mcp")
@with_appcontext
def mcp_command() -> None:
    """Offer the stories to AI agents over the Model Context Protocol (stdin/stdout)."""
    app = current_app._get_current_object()
    _agent_module("mcp_server").create_server(app).run("stdio")


@click.command("ask")
@click.argument("question")
@with_appcontext
def ask_command(question: str) -> None:
    """Let a language model answer a QUESTION about the collected news."""
    agent = _agent_module("agent")
    answer = _run_agent(agent.ask_about(current_app._get_current_object(), question))
    click.echo(answer.text or f"No answer after {agent.MAX_STEPS} steps.")
    for call in answer.tool_calls:
        click.echo(f"  tool: {call}", err=True)
    tokens = f"{answer.input_tokens} tokens in, {answer.output_tokens} out"
    click.echo(f"  {tokens}, {answer.seconds:.1f} s", err=True)


@click.command("evaluate")
@click.option("--runs", type=click.IntRange(1, 20), default=3, show_default=True)
@click.option("--output", type=click.Path(dir_okay=False), help="Save every answer as JSON.")
def evaluate_command(runs: int, output: str | None) -> None:
    """Test the agent with questions about the demo articles, each asked several times."""
    evaluation = _agent_module("evaluation")
    llm, model = _agent_module("agent").connect_model()
    results = _run_agent(evaluation.run_evaluation(llm, model, runs, progress=click.echo))
    click.echo("\n" + evaluation.format_report(results, model))
    if output:
        with open(output, "w", encoding="utf-8") as fh:
            json.dump(evaluation.to_json(results, model), fh, ensure_ascii=False, indent=2)
        click.echo(f"\nSaved every answer to {output}.")


def register(app: Flask) -> None:
    commands = (
        collect_command,
        stories_command,
        demo_command,
        mcp_command,
        ask_command,
        evaluate_command,
    )
    for command in commands:
        app.cli.add_command(command)
