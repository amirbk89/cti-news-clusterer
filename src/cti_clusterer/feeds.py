"""Loading the list of feeds to collect from a TOML file."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Feed:
    name: str
    url: str
    # Entries whose title matches this pattern are not collected.
    exclude: re.Pattern[str] | None = None


def load_feeds(path: str | Path) -> list[Feed]:
    """Read `[[feed]]` entries (name, url and an optional exclude pattern) from a TOML file."""
    with open(path, "rb") as fh:
        data = tomllib.load(fh)

    feeds = []
    for index, entry in enumerate(data.get("feed", []), start=1):
        try:
            name, url = str(entry["name"]).strip(), str(entry["url"]).strip()
        except KeyError as exc:
            raise ValueError(f"feed #{index} in {path} is missing {exc}") from exc
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"feed {name!r} in {path} has an invalid URL: {url!r}")
        try:
            exclude = re.compile(entry["exclude"]) if entry.get("exclude") else None
        except re.error as exc:
            message = f"feed {name!r} in {path} has an invalid exclude pattern: {exc}"
            raise ValueError(message) from exc
        feeds.append(Feed(name=name, url=url, exclude=exclude))

    if not feeds:
        raise ValueError(f"no [[feed]] entries found in {path}")
    return feeds
