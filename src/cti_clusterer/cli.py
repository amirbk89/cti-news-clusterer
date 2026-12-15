"""Command-line tasks, run as `flask --app cti_clusterer <command>`."""

from __future__ import annotations

import time
from importlib import import_module
from types import ModuleType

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


@click.command("mcp")
@with_appcontext
def mcp_command() -> None:
    """Offer the stories to AI agents over the Model Context Protocol (stdin/stdout)."""
    app = current_app._get_current_object()
    _agent_module("mcp_server").create_server(app).run("stdio")


def register(app: Flask) -> None:
    for command in (collect_command, stories_command, demo_command, mcp_command):
        app.cli.add_command(command)
