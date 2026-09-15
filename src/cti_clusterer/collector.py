"""Fetching feeds, parsing their entries and storing new articles."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

import feedparser
import requests
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .extract import clean_summary, extract_cves, html_to_text
from .feeds import Feed
from .models import Article, db

log = logging.getLogger(__name__)

USER_AGENT = "cti-news-clusterer/0.1 (+https://github.com/amirbk89/cti-news-clusterer)"
MAX_LINK_LENGTH = 2000  # matches Article.link
MAX_FEED_BYTES = 5 * 1024 * 1024


@dataclass(frozen=True)
class Entry:
    """A feed entry, cleaned up and ready to be stored."""

    source: str
    title: str
    link: str
    summary: str
    published: datetime | None


@dataclass(frozen=True)
class CollectResult:
    feed: str
    new_articles: int = 0
    error: str | None = None


def describe_error(exc: Exception) -> str:
    """A short, readable reason for a failed feed."""
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, requests.Timeout):
        return "timed out"
    if isinstance(exc, requests.ConnectionError):
        return "could not connect"
    if isinstance(exc, IntegrityError):
        return "article stored by another process at the same time"
    return str(exc)


def fetch_feed(feed: Feed, timeout: float) -> bytes:
    """Download a feed, refusing responses larger than MAX_FEED_BYTES."""
    headers = {"User-Agent": USER_AGENT}
    with requests.get(feed.url, timeout=timeout, headers=headers, stream=True) as response:
        response.raise_for_status()
        content = response.raw.read(MAX_FEED_BYTES + 1, decode_content=True)
    if len(content) > MAX_FEED_BYTES:
        raise ValueError(f"feed is larger than {MAX_FEED_BYTES // (1024 * 1024)} MB")
    return content


def _published(entry: feedparser.FeedParserDict) -> datetime | None:
    # feedparser normalises dates to UTC struct_time values.
    for key in ("published_parsed", "updated_parsed"):
        value = entry.get(key)
        if value:
            return datetime(*value[:6])
    return None


def parse_feed(content: bytes, source: str, exclude: re.Pattern[str] | None = None) -> list[Entry]:
    """Turn raw RSS/Atom content into cleaned entries.

    Entries without a title, without an http(s) link, or with a title matching
    `exclude` are skipped.
    """
    parsed = feedparser.parse(content)
    if parsed.bozo and not parsed.entries:
        raise ValueError(f"could not parse feed: {parsed.get('bozo_exception')}")

    entries = []
    for item in parsed.entries:
        link = (item.get("link") or "").strip()
        title = html_to_text(item.get("title"))
        # Only web links are kept: a javascript: or data: URL would end up in an <a href>.
        is_web_link = link.startswith(("http://", "https://")) and len(link) <= MAX_LINK_LENGTH
        if not title or not is_web_link or (exclude and exclude.search(title)):
            continue
        entries.append(
            Entry(
                source=source,
                title=title[:500],
                link=link,
                summary=clean_summary(html_to_text(item.get("summary"))),
                published=_published(item),
            )
        )
    return entries


def store_entries(entries: Iterable[Entry]) -> int:
    """Insert entries whose link is not in the database yet. Returns how many were added."""
    entries = list(entries)
    links = [entry.link for entry in entries]
    known = set(db.session.scalars(select(Article.link).where(Article.link.in_(links))))

    added = 0
    for entry in entries:
        if entry.link in known:
            continue
        cves = extract_cves(f"{entry.title} {entry.summary}")
        db.session.add(
            Article(
                source=entry.source,
                title=entry.title,
                link=entry.link,
                summary=entry.summary,
                published=entry.published,
                cves=",".join(cves),
            )
        )
        known.add(entry.link)
        added += 1
    db.session.commit()
    return added


def collect(feeds: Iterable[Feed], timeout: float = 15) -> list[CollectResult]:
    """Fetch every feed and store new articles. One failing feed does not stop the others."""
    results = []
    for feed in feeds:
        try:
            entries = parse_feed(fetch_feed(feed, timeout), feed.name, feed.exclude)
            added = store_entries(entries)
        # IntegrityError: another collector stored the same link at the same moment.
        except (requests.RequestException, ValueError, IntegrityError) as exc:
            db.session.rollback()
            log.warning("Skipping %s: %s", feed.name, exc)
            results.append(CollectResult(feed=feed.name, error=describe_error(exc)))
            continue
        log.info("%s: %d new of %d entries", feed.name, added, len(entries))
        results.append(CollectResult(feed=feed.name, new_articles=added))
    return results
