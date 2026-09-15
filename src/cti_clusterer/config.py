"""Settings, read from environment variables with sensible local defaults."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

DEFAULT_FEEDS_FILE = Path(__file__).with_name("feeds.toml")


def _database_url(instance_path: str) -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        return f"sqlite:///{Path(instance_path) / 'cti.db'}"
    # Some platforms still hand out the old "postgres://" scheme.
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url.removeprefix("postgres://")
    return url


def load_config(instance_path: str) -> dict[str, Any]:
    return {
        "SECRET_KEY": os.environ.get("SECRET_KEY", "dev-only-change-me"),
        "SQLALCHEMY_DATABASE_URI": _database_url(instance_path),
        "FEEDS_FILE": os.environ.get("FEEDS_FILE", str(DEFAULT_FEEDS_FILE)),
        # Seconds to wait for a feed before giving up on it.
        "REQUEST_TIMEOUT": float(os.environ.get("REQUEST_TIMEOUT", "15")),
        # Default time window, in days, of the stories view and the API.
        "DEFAULT_DAYS": int(os.environ.get("DEFAULT_DAYS", "14")),
        # Cosine distance below which articles are merged into one story (0-1).
        "CLUSTER_DISTANCE_THRESHOLD": float(os.environ.get("CLUSTER_DISTANCE_THRESHOLD", "0.8")),
        # Minimum pause between two collections started from the web UI.
        "COLLECT_COOLDOWN_SECONDS": int(os.environ.get("COLLECT_COOLDOWN_SECONDS", "300")),
    }
