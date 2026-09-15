"""Command-line tasks, run as `flask --app cti_clusterer <command>`."""

from __future__ import annotations

import json
import time
from datetime import timedelta
from importlib import resources

import click
from flask import Flask, current_app
from flask.cli import with_appcontext

from .clustering import cluster_articles
from .collector import Entry, collect, store_entries
from .feeds import load_feeds
from .models import db, recent_articles, utcnow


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
        click.secho(f"[{story.size}] {story.headline}", bold=True)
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
    raw = resources.files("cti_clusterer").joinpath("data/demo_articles.json").read_text("utf-8")
    now = utcnow()
    entries = [
        Entry(
            source=item["source"],
            title=item["title"],
            link=item["link"],
            summary=item["summary"],
            published=now - timedelta(hours=item["hours_ago"]),
        )
        for item in json.loads(raw)
    ]
    click.echo(f"Loaded {store_entries(entries)} demo article(s).")


def register(app: Flask) -> None:
    for command in (collect_command, stories_command, demo_command):
        app.cli.add_command(command)
