"""Fictional articles for trying the app without network access and for testing the agent."""

from __future__ import annotations

import json
from datetime import timedelta
from importlib import resources
from typing import Any

from .collector import Entry
from .models import utcnow


def read_data(name: str) -> Any:
    """Read one of the JSON files in the `data` folder."""
    path = resources.files("cti_clusterer").joinpath("data", name)
    return json.loads(path.read_text("utf-8"))


def to_entries(items: list[dict[str, Any]]) -> list[Entry]:
    """Turn JSON articles into feed entries. `hours_ago` keeps their dates recent."""
    now = utcnow()
    return [
        Entry(
            source=item["source"],
            title=item["title"],
            link=item["link"],
            summary=item["summary"],
            published=now - timedelta(hours=item["hours_ago"]),
        )
        for item in items
    ]


def demo_entries() -> list[Entry]:
    return to_entries(read_data("demo_articles.json"))
