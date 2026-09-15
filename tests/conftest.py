from __future__ import annotations

from pathlib import Path

import pytest

from cti_clusterer import create_app

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("CTI_INSTANCE_PATH", str(tmp_path / "instance"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'test.db'}",
            "COLLECT_COOLDOWN_SECONDS": 0,
        }
    )


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def runner(app):
    return app.test_cli_runner()


@pytest.fixture
def sample_feed() -> bytes:
    return (FIXTURES / "sample_feed.xml").read_bytes()
