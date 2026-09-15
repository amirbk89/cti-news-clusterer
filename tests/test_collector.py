import re
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from cti_clusterer import collector
from cti_clusterer.collector import (
    Entry,
    collect,
    describe_error,
    fetch_feed,
    parse_feed,
    store_entries,
)
from cti_clusterer.feeds import Feed
from cti_clusterer.models import Article, db


class _QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass  # the client hangs up on the oversized response on purpose


@pytest.fixture
def feed_server(sample_feed):
    """A local web server with a normal feed, an oversized one and a 404."""
    oversized = b"<rss>" + b"x" * (collector.MAX_FEED_BYTES + 10) + b"</rss>"
    routes = {"/feed.xml": sample_feed, "/huge.xml": oversized}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = routes.get(self.path)
            if body is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/rss+xml")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = _QuietServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_fetch_feed_downloads_the_feed(feed_server, sample_feed):
    assert fetch_feed(Feed("Local", f"{feed_server}/feed.xml"), timeout=5) == sample_feed


def test_fetch_feed_refuses_oversized_responses(feed_server):
    with pytest.raises(ValueError, match="larger than 5 MB"):
        fetch_feed(Feed("Huge", f"{feed_server}/huge.xml"), timeout=5)


def test_fetch_feed_raises_for_http_errors(feed_server):
    with pytest.raises(requests.HTTPError):
        fetch_feed(Feed("Missing", f"{feed_server}/missing.xml"), timeout=5)


def test_parse_feed_cleans_entries(sample_feed):
    entries = parse_feed(sample_feed, "Example Blog")

    assert [entry.link for entry in entries] == [
        "https://example.com/news/examplevpn-fix",
        "https://example.com/news/undated",
    ]
    first, undated = entries
    assert first.source == "Example Blog"
    assert first.title == "ExampleVPN fixes exploited flaw cve-2099-11111"
    assert first.summary == "ExampleVPN patched CVE-2099-11111 & CVE-2099-11112 in its gateway."
    assert first.published == datetime(2099, 9, 14, 6, 30)  # converted to UTC
    assert undated.title == "Undated & formatted title"
    assert undated.summary == "Text with a script tag"
    assert undated.published is None


def test_parse_feed_skips_excluded_titles(sample_feed):
    entries = parse_feed(sample_feed, "Example Blog", exclude=re.compile("^Undated"))
    assert [entry.title for entry in entries] == ["ExampleVPN fixes exploited flaw cve-2099-11111"]


def test_parse_feed_rejects_content_that_is_not_a_feed():
    with pytest.raises(ValueError, match="could not parse feed"):
        parse_feed(b"<html><body>Service unavailable", "Broken")


def test_store_entries_extracts_cves_and_skips_known_links(app, sample_feed):
    entries = parse_feed(sample_feed, "Example Blog")
    with app.app_context():
        assert store_entries(entries) == 2
        assert store_entries(entries) == 0

        article = db.session.scalar(db.select(Article).filter_by(link=entries[0].link))
        assert article.cve_list == ["CVE-2099-11111", "CVE-2099-11112"]
        assert db.session.scalar(db.select(db.func.count(Article.id))) == 2


def test_collect_keeps_going_when_a_feed_fails(app, sample_feed, monkeypatch):
    def fake_fetch(feed, timeout):
        if feed.name == "Down":
            raise requests.ConnectionError("connection refused")
        return sample_feed

    monkeypatch.setattr(collector, "fetch_feed", fake_fetch)
    feeds = [Feed("Down", "https://down.example.com/rss"), Feed("Up", "https://example.com/rss")]
    with app.app_context():
        results = collect(feeds)

    assert [(r.feed, r.new_articles, r.error) for r in results] == [
        ("Down", 0, "could not connect"),
        ("Up", 2, None),
    ]


def test_store_entries_keeps_the_first_copy_of_a_duplicate_link(app):
    entry = Entry("A", "Title", "https://example.com/same", "", None)
    duplicate = Entry("B", "Other title", "https://example.com/same", "", None)
    with app.app_context():
        assert store_entries([entry, duplicate]) == 1
        assert db.session.scalar(db.select(Article.source)) == "A"


def test_describe_error_is_short():
    response = requests.Response()
    response.status_code = 404
    assert describe_error(requests.HTTPError(response=response)) == "HTTP 404"
    assert describe_error(requests.ConnectTimeout()) == "timed out"
    assert describe_error(ValueError("could not parse feed")) == "could not parse feed"
