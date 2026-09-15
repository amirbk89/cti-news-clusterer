"""Database models. All timestamps are stored as naive UTC datetimes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import DateTime, String, Text, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


db = SQLAlchemy(model_class=Base)


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Article(db.Model):
    __tablename__ = "articles"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(200), index=True)
    title: Mapped[str] = mapped_column(String(500))
    link: Mapped[str] = mapped_column(String(2000), unique=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    published: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    # Comma-separated CVE IDs found in the title and summary, e.g. "CVE-2024-3400".
    cves: Mapped[str] = mapped_column(Text, default="")

    @property
    def cve_list(self) -> list[str]:
        return [cve for cve in (self.cves or "").split(",") if cve]

    @property
    def timestamp(self) -> datetime:
        """Publication time if the feed gave one, otherwise when we fetched it."""
        return self.published or self.fetched_at

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "source": self.source,
            "title": self.title,
            "link": self.link,
            "summary": self.summary,
            "published": self.published.isoformat() + "Z" if self.published else None,
            "fetched_at": self.fetched_at.isoformat() + "Z",
            "cves": self.cve_list,
        }

    def __repr__(self) -> str:
        return f"<Article {self.id} {self.source!r} {self.title[:40]!r}>"


def recent_articles(days: int) -> list[Article]:
    """Articles published (or, if the feed gave no date, fetched) in the last `days` days."""
    since = utcnow() - timedelta(days=days)
    when = func.coalesce(Article.published, Article.fetched_at)
    return list(db.session.scalars(select(Article).where(when >= since).order_by(Article.id)))
