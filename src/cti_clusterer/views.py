"""Web pages and the JSON API."""

from __future__ import annotations

import time
from datetime import datetime

from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy import func, select

from .clustering import Story, cluster_articles
from .collector import collect
from .feeds import load_feeds
from .models import Article, db, recent_articles

bp = Blueprint("main", __name__)

MAX_DAYS = 90


@bp.after_app_request
def add_security_headers(response):
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; form-action 'self'; frame-ancestors 'none'",
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


@bp.app_template_filter("plural")
def pluralize(count: int, singular: str, plural: str | None = None) -> str:
    """`{{ n | plural("story", "stories") }}` renders "1 story" or "3 stories"."""
    word = singular if count == 1 else (plural or singular + "s")
    return f"{count} {word}"


@bp.app_template_filter("datetime")
def format_datetime(value: datetime | None) -> str:
    return value.strftime("%d %b %Y, %H:%M UTC") if value else "never"


def _days() -> int:
    days = request.args.get("days", type=int) or current_app.config["DEFAULT_DAYS"]
    return max(1, min(days, MAX_DAYS))


def build_stories(days: int) -> list[Story]:
    return cluster_articles(
        recent_articles(days),
        distance_threshold=current_app.config["CLUSTER_DISTANCE_THRESHOLD"],
    )


@bp.get("/")
def index():
    days = _days()
    query = request.args.get("q", "").strip()
    stories = build_stories(days)
    article_count = sum(story.size for story in stories)
    source_count = len({source for story in stories for source in story.sources})
    if query:
        stories = [story for story in stories if story.matches(query)]

    return render_template(
        "index.html",
        stories=[story for story in stories if story.size > 1],
        singles=[story.articles[0] for story in stories if story.size == 1],
        query=query,
        days=days,
        article_count=article_count,
        source_count=source_count,
        last_fetch=db.session.scalar(select(func.max(Article.fetched_at))),
    )


@bp.post("/collect")
def collect_now():
    # The button has no login in front of it, so repeated clicks are rate limited.
    state = current_app.extensions.setdefault("cti_clusterer", {})
    cooldown = current_app.config["COLLECT_COOLDOWN_SECONDS"]
    now = time.monotonic()
    last = state.get("last_collect")
    if last is not None and now - last < cooldown:
        flash(f"Feeds were just collected. Try again in {int(cooldown - (now - last)) + 1} s.")
        return redirect(url_for("main.index"))

    try:
        feeds = load_feeds(current_app.config["FEEDS_FILE"])
    except (OSError, ValueError) as exc:
        flash(f"Could not read the feed list: {exc}")
        return redirect(url_for("main.index"))

    state["last_collect"] = now
    results = collect(feeds, timeout=current_app.config["REQUEST_TIMEOUT"])
    added = sum(result.new_articles for result in results)
    failed = [result.feed for result in results if result.error]
    succeeded = len(results) - len(failed)
    message = f"{pluralize(added, 'new article')} from {pluralize(succeeded, 'feed')}."
    if failed:
        message += f" Could not read: {', '.join(failed)}."
    flash(message)
    return redirect(url_for("main.index"))


@bp.get("/api/stories")
def api_stories():
    days = _days()
    query = request.args.get("q", "")
    stories = [story for story in build_stories(days) if story.matches(query)]
    return jsonify(
        {"days": days, "count": len(stories), "stories": [story.to_dict() for story in stories]}
    )


@bp.get("/api/articles")
def api_articles():
    days = _days()
    cve = request.args.get("cve", "").strip().upper()
    articles = recent_articles(days)
    if cve:
        articles = [article for article in articles if cve in article.cve_list]
    return jsonify(
        {
            "days": days,
            "count": len(articles),
            "articles": [article.to_dict() for article in articles],
        }
    )


@bp.get("/healthz")
def healthz():
    db.session.execute(select(1))
    return {"status": "ok"}
