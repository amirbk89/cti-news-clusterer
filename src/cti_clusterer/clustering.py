"""Grouping articles that report the same event into stories.

1. Each article becomes a TF-IDF vector built from its title (counted twice) and summary.
2. Agglomerative clustering with average linkage merges articles whose cosine distance
   stays below a threshold, so the number of stories does not have to be chosen upfront.
3. Stories that mention the same CVE ID are merged, which also links articles written
   in different languages. Roundups that list many CVEs are ignored for this step.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import numpy as np
from sklearn.cluster import AgglomerativeClustering
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_distances

# Articles listing more CVE IDs than this (e.g. monthly patch roundups) do not link stories.
MAX_CVES_FOR_LINKING = 3

# Words common to most security news that say little about the specific event.
DOMAIN_STOP_WORDS = set(
    """
    according also attack attacker attackers attacks bug bugs company critical cyber
    cybersecurity disclosed exploit exploitation exploited exploiting exploits firm fix
    fixed fixes flaw flaws hackers including issue issues latest new news patch patched
    patches post published read report reported researchers said says security threat
    threats today update updated updates use used users using vulnerabilities vulnerability
    warn warning warns week zero-day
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

STOP_WORDS = sorted(ENGLISH_STOP_WORDS | DOMAIN_STOP_WORDS | GERMAN_STOP_WORDS)

# Tokens start with a letter and may contain digits and hyphens ("zero-day", "cve-2024-3400").
TOKEN_PATTERN = r"(?u)\b[^\W\d_][\w-]*\w\b"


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
    return f"{article.title}. {article.title}. {article.summary[:600]}"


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
        distances = np.clip(cosine_distances(matrix), 0.0, 1.0)
        labels = AgglomerativeClustering(
            n_clusters=None,
            metric="precomputed",
            linkage="average",
            distance_threshold=distance_threshold,
        ).fit_predict(distances)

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
