# CTI News Clusterer

[![CI](https://github.com/amirbk89/cti-news-clusterer/actions/workflows/ci.yml/badge.svg)](https://github.com/amirbk89/cti-news-clusterer/actions/workflows/ci.yml)

Security news sites often publish the same event several times. CTI News Clusterer collects articles and advisories from RSS feeds, extracts the CVE IDs they mention and groups articles about the same event into one story. An analyst can then read a list of stories instead of every duplicate article.

It is a study project on open-source intelligence (OSINT) tooling. The idea comes from the story clustering in [Taranis AI](https://github.com/taranis-ai/taranis-ai), but this project is not affiliated with Taranis AI.

![Stories view with the fictional demo data](docs/screenshot.png)

*The screenshot shows the fictional demo data that ships with the app.*

## Features

- **Collection:** Reads the RSS and Atom feeds listed in [`feeds.toml`](src/cti_clusterer/feeds.toml) and stores articles it hasn't seen before. The defaults are BleepingComputer, The Hacker News, SecurityWeek, Krebs on Security, the SANS Internet Storm Center and the Austrian national CERT (CERT.at). A feed can skip entries by title, which is how the SANS daily podcast episodes are left out.
- **Cleaning and extraction:** Removes HTML and the boilerplate that feeds add to every summary, then extracts and normalises CVE IDs.
- **Clustering:** Groups articles with TF-IDF and agglomerative clustering, then merges stories that mention the same CVE. The CVE merge also connects CERT.at's German warnings to English coverage of the same vulnerability.
- **Serving:** A Flask web UI with search and a time window, a JSON API and command-line tasks. PostgreSQL or SQLite stores the data.

## How it works

```mermaid
flowchart LR
    F[RSS / Atom feeds] -->|requests + feedparser| C[Collector]
    C -->|clean text, extract CVE IDs| DB[(PostgreSQL or SQLite)]
    DB --> K["Clustering<br/>TF-IDF · agglomerative · shared CVEs"]
    K --> W[Flask web UI]
    K --> A[JSON API]
```

1. **Vectorise:** Each article is represented by its title, counted twice, and the first 600 characters of its summary. Links and the template sentences of CISA announcements are removed, and the rest is turned into a TF-IDF vector. The stop-word list covers:
   - normal English words
   - words that appear in almost all security news, such as *vulnerability*, *exploited* and *data breach*
   - month names and short day names
   - common German words and the section headings of CERT.at warnings
2. **Compare:** The app computes the cosine similarity between every pair of articles. A site rarely writes two articles about the same event, so the similarity of two articles from the same source is halved (`SAME_SOURCE_FACTOR` in `clustering.py`).
3. **Cluster:** Agglomerative clustering with average linkage merges articles until the distance (1 − similarity) reaches `CLUSTER_DISTANCE_THRESHOLD` (default `0.8`). You don't have to choose the number of stories in advance.
4. **Link by CVE:** Stories that mention the same CVE ID are merged with a small union-find. Articles that list more than three CVEs are left out of this step, because monthly patch roundups would otherwise join unrelated stories.
5. **Describe:** A story's keywords are the highest-weighted terms of its centroid, and its headline is the article closest to that centroid. Stories covered by more sources are listed first, followed by larger and more recent ones.

### Checking the results

The rules above were tuned on 91 real articles from 15 September 2026, against pairs labelled by hand:

- 13 of 15 pairs that report the same event end up in the same story.
- None of the 9 pairs that report different events are merged.

The two misses both involve Krebs on Security's "Microsoft Plugs Nearly 1,000 Security Holes", which shares almost no words with the other Patch Tuesday coverage. The feed articles themselves are not included in the repository.

## Quick start

### With Docker

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
git clone https://github.com/amirbk89/cti-news-clusterer.git
cd cti-news-clusterer
docker compose up --build
```

Open <http://localhost:8000>. Compose starts three containers:

- **`web`:** the Flask app, served by gunicorn
- **`collector`:** fetches the feeds every 30 minutes
- **`db`:** PostgreSQL 16

The first collection runs as soon as the web app is healthy. To look around before any real articles arrive, load the demo data with `docker compose exec web flask demo`.

### Without Docker

You need Python 3.11 or newer. Data is stored in SQLite in an `instance/` folder in the directory you run the commands from.

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
flask --app cti_clusterer collect
flask --app cti_clusterer run
```

macOS and Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
flask --app cti_clusterer collect
flask --app cti_clusterer run
```

Then open <http://127.0.0.1:5000>. The **Collect now** button fetches the feeds again.

## Command line

| Command | What it does |
| --- | --- |
| `flask --app cti_clusterer collect` | Fetch every feed once and store new articles |
| `flask --app cti_clusterer collect --loop --interval 1800` | Keep collecting, every 30 minutes |
| `flask --app cti_clusterer stories --days 7 --threshold 0.85` | Print the stories in the terminal; useful for tuning the threshold |
| `flask --app cti_clusterer demo` | Load 14 fictional articles, so the app works without network access |

## API

| Endpoint | Returns |
| --- | --- |
| `GET /api/stories?days=14&q=ransomware` | Stories with their articles, keywords, sources and CVE IDs |
| `GET /api/articles?days=14&cve=CVE-2024-3400` | Articles, optionally only those that mention one CVE |
| `GET /healthz` | `{"status": "ok"}` when the app can reach its database |

Example output from `GET /api/stories?days=7&q=examplevpn`, shortened:

```json
{
  "days": 7,
  "count": 1,
  "stories": [
    {
      "headline": "Attackers exploit critical ExampleVPN gateway flaw CVE-2099-10421",
      "size": 3,
      "sources": ["Demo Security Wire", "Demo-CERT (DE)", "Sample Threat Journal"],
      "latest": "2026-09-15T05:55:57.638696Z",
      "keywords": ["examplevpn", "gateway", "authentication", "bypass", "customers"],
      "cves": ["CVE-2099-10421"],
      "articles": ["..."]
    }
  ]
}
```

## Configuration

All settings are environment variables.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | SQLite in `instance/cti.db` | SQLAlchemy URL, e.g. `postgresql+psycopg://user:pass@host/db` |
| `FEEDS_FILE` | bundled `feeds.toml` | TOML file with `[[feed]]` entries (`name`, `url`, optional `exclude` pattern for titles to skip) |
| `CLUSTER_DISTANCE_THRESHOLD` | `0.8` | Higher values merge more articles into each story |
| `DEFAULT_DAYS` | `14` | Time window shown when the request doesn't set `days` |
| `REQUEST_TIMEOUT` | `15` | Seconds to wait for a feed |
| `COLLECT_INTERVAL_SECONDS` | `1800` | Pause between runs of `collect --loop` |
| `COLLECT_COOLDOWN_SECONDS` | `300` | Minimum gap between two uses of the **Collect now** button |
| `CTI_INSTANCE_PATH` | `./instance` | Folder for local data |
| `SECRET_KEY` | development value | Flask secret key; set your own outside local use |

## Development

```bash
pip install -e ".[dev]"
pytest                 # tests
ruff check .           # lint
ruff format --check .  # formatting
```

GitHub Actions runs on pushes to `main` and on pull requests. It lints the code and runs the tests on Python 3.11, 3.12 and 3.13. It then builds the Docker image, starts a container and checks that the API returns stories.

```text
src/cti_clusterer/
├── __init__.py      app factory
├── config.py        settings from environment variables
├── models.py        Article model and queries (SQLAlchemy)
├── feeds.py         feeds.toml loader
├── collector.py     fetching, parsing and storing feed entries
├── extract.py       HTML cleanup and CVE extraction
├── clustering.py    TF-IDF, agglomerative clustering, CVE linking
├── views.py         web pages and JSON API
├── cli.py           collect / stories / demo commands
├── templates/       Jinja templates
├── static/          stylesheet
└── data/            fictional demo articles
tests/               pytest suite with a fictional sample feed
```

## Security notes

- The app has no login. Docker Compose binds it to `127.0.0.1`, so don't expose it publicly without adding authentication in front of it.
- Only `http` and `https` article links are stored, so a malicious feed cannot inject `javascript:` links. Pages are sent with a restrictive Content Security Policy.
- The **Collect now** button has a cooldown, and the collector's default 30-minute interval keeps request volume low for the feed providers.

## Limitations and ideas

- TF-IDF compares words, not meaning. Two reports of the same event that use different wording can end up in separate stories, as the Patch Tuesday example above shows. Sentence embeddings would help here.
- Named-entity recognition (for example with spaCy) could tag vendors, products and threat actors.
- A language model could write a short summary for each story.
- More indicators of compromise could be extracted: file hashes, IP addresses and domains, including defanged ones.
- A job queue such as RQ could replace the collector loop, and stories could be exported as STIX 2.1 bundles or MISP events.
- The hand-labelled check covers a single day. A larger labelled set, collected over several weeks, would give a more reliable measure and a better threshold.

## License

[MIT](LICENSE)
