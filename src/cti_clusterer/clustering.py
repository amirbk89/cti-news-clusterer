"""Grouping articles that report the same event into stories.

1. Each article becomes a TF-IDF vector built from its title (counted twice) and summary,
   after links, template sentences and generic words (dates, "vulnerability",
   "data breach", ...) are removed.
2. Articles are compared by cosine similarity. Two articles from the same site need
   stronger evidence, because a site rarely covers one event twice: their similarity is
   scaled down by SAME_SOURCE_FACTOR.
3. Agglomerative clustering with average linkage merges articles whose distance stays
   below a threshold, so the number of stories does not have to be chosen upfront.
4. Stories that mention the same CVE ID are merged, which also links articles written
   in different languages. Roundups that list many CVEs are ignored for this step.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import numpy as np
from sklearn.cluster import AgglomerativeClustering
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

# Articles listing more CVE IDs than this (e.g. monthly patch roundups) do not link stories.
MAX_CVES_FOR_LINKING = 3

# Similarity multiplier for two articles from the same source (1.0 would disable it).
SAME_SOURCE_FACTOR = 0.5

# Words common to most security news that say little about the specific event.
DOMAIN_STOP_WORDS = set(
    """
    according active actively also attack attacker attackers attacks breach breaches bug
    bugs code company critical cvss cyber cybersecurity data disclosed execution exploit
    exploitation exploited exploiting exploits exposed exposes exposing exposure firm fix
    fixed fixes flaw flaws hackers hit hits including info information issue issues latest
    max maximum maximum-severity new news patch patched patches personal post published
    rce read remote report reported researchers said says score security severity threat
    threats today update updated updates use used users using vulnerabilities vulnerability
    warn warning warns week wild
    """.split()
)

# Dates are shared by unrelated articles from the same days. Full weekday names are kept
# on purpose: "Patch Tuesday" is the name of an event.
DATE_STOP_WORDS = set(
    """
    january february march april may june july august september october november december
    jan feb mar apr jun jul aug sep sept oct nov dec mon tue wed thu fri sat sun
    """.split()
)

# Common German words and the section headings of CERT.at warnings, so that German
# advisories are grouped by product rather than by their shared template.
GERMAN_STOP_WORDS = set(
    """
    aber abhilfe aktiv aktuelle alle als am an auch auf aus ausgenutzt auswirkungen bei
    beschreibung betroffen betroffene betroffenen bis da damit das dass dem den der des die
    diese dieser durch ein eine einem einen einer es für hat hinweis im in
    informationsquelle informationsquellen ist kann können kritische mehrere mit nach nicht
    noch oder sich sicherheitslücke sicherheitslücken sind systeme über um und unter updates
    verfügbar version versionen vom von vor werden wie wird zu zum zur
    """.split()
)

STOP_WORDS = sorted(ENGLISH_STOP_WORDS | DOMAIN_STOP_WORDS | DATE_STOP_WORDS | GERMAN_STOP_WORDS)

# Tokens start with a letter and may contain digits and hyphens ("zero-day", "cve-2024-3400").
TOKEN_PATTERN = r"(?u)\b[^\W\d_][\w-]*\w\b"

_URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)

# Template sentences that make unrelated CISA announcements look alike.
_BOILERPLATE = re.compile(
    r"Cybersecurity and Infrastructure Security Agency"
    r"|Known Exploited Vulnerabilities(?: \(KEV\))?(?: catalog)?"
    r"|Federal Civilian Executive Branch(?: \(FCEB\))?(?: agencies)?",
    re.IGNORECASE,
)


class ArticleLike(Protocol):
    source: str
    title: str
    summary: str

    @property
    def cve_list(self) -> list[str]: ...

    @property
    def timestamp(self) -> datetime: ...

    def to_dict(self) -> dict: ...


@dataclass
class Story:
    articles: list  # the most representative article comes first
    keywords: list[str]
    cves: list[str]

    @property
    def headline(self) -> str:
        return self.articles[0].title

    @property
    def size(self) -> int:
        return len(self.articles)

    @property
    def sources(self) -> list[str]:
        return sorted({article.source for article in self.articles})

    @property
    def latest(self) -> datetime:
        return max(article.timestamp for article in self.articles)

    def matches(self, query: str) -> bool:
        """Case-insensitive search over titles, summaries, sources and CVE IDs."""
        needle = query.casefold().strip()
        if not needle:
            return True
        haystacks = [cve.casefold() for cve in self.cves]
        for article in self.articles:
            haystacks += [article.title.casefold(), article.summary.casefold()]
            haystacks.append(article.source.casefold())
        return any(needle in text for text in haystacks)

    def to_dict(self) -> dict:
        return {
            "headline": self.headline,
            "size": self.size,
            "sources": self.sources,
            "latest": self.latest.isoformat() + "Z",
            "keywords": self.keywords,
            "cves": self.cves,
            "articles": [article.to_dict() for article in self.articles],
        }


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[int, int] = {}

    def find(self, item: int) -> int:
        self.parent.setdefault(item, item)
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, a: int, b: int) -> None:
        self.parent[self.find(a)] = self.find(b)


def _document(article: ArticleLike) -> str:
    text = f"{article.title}. {article.title}. {article.summary[:600]}"
    return _BOILERPLATE.sub(" ", _URL.sub(" ", text))


def _distances(matrix, sources: Sequence[str]) -> np.ndarray:
    similarity = cosine_similarity(matrix)
    labels = np.asarray(sources)
    similarity[labels[:, None] == labels[None, :]] *= SAME_SOURCE_FACTOR
    distances = np.clip(1.0 - similarity, 0.0, 1.0)
    np.fill_diagonal(distances, 0.0)
    return distances


def _link_by_cves(labels: np.ndarray, articles: Sequence[ArticleLike]) -> np.ndarray:
    groups = _UnionFind()
    first_label = {}
    for label, article in zip(labels, articles, strict=True):
        cves = article.cve_list
        if not cves or len(cves) > MAX_CVES_FOR_LINKING:
            continue
        for cve in cves:
            if cve in first_label:
                groups.union(int(label), first_label[cve])
            else:
                first_label[cve] = int(label)
    return np.array([groups.find(int(label)) for label in labels])


def _keywords(centroid: np.ndarray, vocabulary: np.ndarray, limit: int) -> list[str]:
    nonzero = np.flatnonzero(centroid)
    keywords = []
    for index in nonzero[np.argsort(-centroid[nonzero], kind="stable")]:
        term = vocabulary[index]
        if term.startswith("cve-"):  # CVE IDs are listed separately
            continue
        keywords.append(term)
        if len(keywords) == limit:
            break
    return keywords


def cluster_articles(
    articles: Sequence[ArticleLike],
    distance_threshold: float = 0.8,
    n_keywords: int = 5,
) -> list[Story]:
    """Group `articles` into stories, ordered by how widely each story was covered."""
    articles = list(articles)
    if not articles:
        return []

    vectorizer = TfidfVectorizer(
        stop_words=STOP_WORDS, token_pattern=TOKEN_PATTERN, sublinear_tf=True
    )
    try:
        matrix = vectorizer.fit_transform(_document(article) for article in articles)
    except ValueError:  # every document consisted of stop words only
        matrix = None

    if matrix is None or len(articles) == 1:
        labels = np.arange(len(articles))
    else:
        labels = AgglomerativeClustering(
            n_clusters=None,
            metric="precomputed",
            linkage="average",
            distance_threshold=distance_threshold,
        ).fit_predict(_distances(matrix, [article.source for article in articles]))

    labels = _link_by_cves(labels, articles)
    vocabulary = vectorizer.get_feature_names_out() if matrix is not None else None

    stories = []
    for label in np.unique(labels):
        members = np.flatnonzero(labels == label)
        cves = sorted({cve for i in members for cve in articles[i].cve_list})
        if matrix is None:
            stories.append(Story([articles[i] for i in members], [], cves))
            continue
        rows = matrix[members]
        centroid = np.asarray(rows.mean(axis=0)).ravel()
        # Most representative article first: the one closest to the story's centroid.
        closeness = rows @ centroid
        order = members[np.argsort(-closeness)]
        stories.append(
            Story(
                articles=[articles[i] for i in order],
                keywords=_keywords(centroid, vocabulary, n_keywords),
                cves=cves,
            )
        )

    stories.sort(key=lambda s: (len(s.sources), s.size, s.latest), reverse=True)
    return stories
