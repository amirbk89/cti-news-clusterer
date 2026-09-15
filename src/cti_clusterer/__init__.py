"""CTI News Clusterer: groups cyber threat news from RSS feeds into stories."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from flask import Flask

from .config import load_config
from .models import db

__version__ = "0.1.0"


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    """Application factory used by `flask --app cti_clusterer` and by gunicorn."""
    # Local data (the SQLite database) lives in ./instance unless configured otherwise.
    instance_path = Path(os.environ.get("CTI_INSTANCE_PATH", "instance")).resolve()
    app = Flask(__name__, instance_path=str(instance_path))
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    app.config.from_mapping(load_config(app.instance_path))
    app.json.sort_keys = False  # keep API fields in a readable order
    if test_config:
        app.config.from_mapping(test_config)

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    db.init_app(app)
    with app.app_context():
        db.create_all()
        # Close the connections opened above, so that server processes forked from
        # this one (gunicorn --preload) each open their own.
        db.engine.dispose()

    from . import cli, views

    app.register_blueprint(views.bp)
    cli.register(app)
    return app
