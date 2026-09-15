"""Test helpers shared by several test modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class FakeArticle:
    """Stands in for the Article model in clustering tests."""

    title: str
    summary: str = ""
    source: str = "Source A"
    cves: tuple[str, ...] = ()
    published: datetime = field(default_factory=lambda: datetime(2099, 1, 1))
    link: str = "https://example.com/article"

    @property
    def cve_list(self) -> list[str]:
        return list(self.cves)

    @property
    def timestamp(self) -> datetime:
        return self.published

    def to_dict(self) -> dict:
        return {"title": self.title, "source": self.source, "cves": self.cve_list}
