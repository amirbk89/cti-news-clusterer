import pytest

from cti_clusterer import views
from cti_clusterer.collector import CollectResult


@pytest.fixture
def demo_client(client, runner):
    result = runner.invoke(args=["demo"])
    assert "Loaded 14 demo article(s)." in result.output
    return client


def test_index_without_articles_explains_how_to_start(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"No articles yet" in response.data


def test_index_shows_grouped_stories(demo_client):
    page = demo_client.get("/").get_data(as_text=True)
    assert "14 articles from 4 sources" in page
    assert "ExampleVPN" in page
    assert "CVE-2099-10421" in page
    assert "https://nvd.nist.gov/vuln/detail/CVE-2099-10421" in page
    assert "Single articles" in page


def test_pages_send_security_headers(client):
    response = client.get("/")
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_search_filters_stories(demo_client):
    page = demo_client.get("/?q=otter42").get_data(as_text=True)
    assert "Otter42" in page
    assert "AcmeMail" not in page
    assert "clear search" in page


def test_search_escapes_the_query(client):
    page = client.get("/?q=<script>alert(1)</script>").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_api_stories(demo_client):
    data = demo_client.get("/api/stories?days=7").get_json()
    assert data["days"] == 7
    assert data["count"] == len(data["stories"])
    top = data["stories"][0]
    assert top["size"] == 3
    assert top["cves"] == ["CVE-2099-10421"]
    assert {"headline", "sources", "latest", "keywords", "articles"} <= top.keys()


def test_api_articles_can_filter_by_cve(demo_client):
    data = demo_client.get("/api/articles?cve=cve-2099-10421").get_json()
    # Three reports on the exploited flaw plus the monthly roundup that lists it.
    assert data["count"] == 4
    assert all("CVE-2099-10421" in article["cves"] for article in data["articles"])


def test_days_parameter_is_clamped(client):
    assert client.get("/api/articles?days=100000").get_json()["days"] == views.MAX_DAYS
    assert client.get("/api/articles?days=-3").get_json()["days"] == 1


def test_collect_button_reports_results(client, monkeypatch):
    monkeypatch.setattr(
        views,
        "collect",
        lambda feeds, timeout: [
            CollectResult("Feed A", new_articles=3),
            CollectResult("Feed B", error="timed out"),
        ],
    )
    response = client.post("/collect", follow_redirects=True)
    page = response.get_data(as_text=True)
    assert "3 new articles from 1 feed. Could not read: Feed B." in page


def test_collect_button_is_rate_limited(app, client, monkeypatch):
    app.config["COLLECT_COOLDOWN_SECONDS"] = 600
    calls = []
    monkeypatch.setattr(views, "collect", lambda feeds, timeout: calls.append(1) or [])
    client.post("/collect")
    page = client.post("/collect", follow_redirects=True).get_data(as_text=True)
    assert len(calls) == 1
    assert "Try again in" in page


def test_collect_button_reports_a_broken_feed_list(app, client):
    app.config["FEEDS_FILE"] = "does-not-exist.toml"
    page = client.post("/collect", follow_redirects=True).get_data(as_text=True)
    assert "Could not read the feed list" in page


def test_healthz(client):
    assert client.get("/healthz").get_json() == {"status": "ok"}


def test_stories_command_prints_groups(runner):
    runner.invoke(args=["demo"])
    output = runner.invoke(args=["stories"]).output
    assert "14 articles -> " in output
    assert "[3] " in output


def test_counts_use_the_right_plural(demo_client):
    page = demo_client.get("/?q=otter42").get_data(as_text=True)
    assert "1 story and" in page
    assert "1 single article match" in page
