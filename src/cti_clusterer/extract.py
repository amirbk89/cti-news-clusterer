"""Text cleaning and indicator extraction for feed entries."""

from __future__ import annotations

import re
from html.parser import HTMLParser

# CVE IDs: "CVE-" + four-digit year + a sequence number of at least four digits.
CVE_PATTERN = re.compile(r"\bCVE-(\d{4})-(\d{4,7})\b", re.IGNORECASE)

# Boilerplate that feeds append to every summary. Left in, it makes unrelated
# articles from the same site look similar to each other.
_BOILERPLATE = [
    re.compile(r"The post .{1,300}? appeared first on .{1,120}?\.?\s*$", re.IGNORECASE),
    re.compile(r"\(c\)\s.{0,120}?Creative Commons.{0,120}?Licen[cs]e\.?\s*$", re.IGNORECASE),
    re.compile(r"\s*(\[(?:\.\.\.|…)\]|Continue reading.*|Read more.*)\s*$", re.IGNORECASE),
]

_WHITESPACE = re.compile(r"\s+")


class _TextExtractor(HTMLParser):
    """Collects the visible text of an HTML fragment."""

    _SKIPPED_TAGS = {"script", "style"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self._SKIPPED_TAGS:
            self._skip_depth += 1
        elif tag in {"br", "p", "div", "li"}:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIPPED_TAGS and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(fragment: str | None) -> str:
    """Strip tags and entities from an HTML fragment and collapse whitespace."""
    if not fragment:
        return ""
    parser = _TextExtractor()
    parser.feed(fragment)
    parser.close()
    return _WHITESPACE.sub(" ", "".join(parser.parts)).strip()


def clean_summary(text: str, max_length: int = 2000) -> str:
    """Remove feed boilerplate and cap the length of a summary."""
    for pattern in _BOILERPLATE:
        text = pattern.sub("", text).strip()
    if len(text) > max_length:
        text = text[:max_length].rsplit(" ", 1)[0] + " …"
    return text


def _cve_sort_key(cve: str) -> tuple[int, int]:
    _, year, number = cve.split("-")
    return int(year), int(number)


def extract_cves(text: str) -> list[str]:
    """Return the unique CVE IDs in `text`, normalised to upper case and sorted."""
    found = {f"CVE-{year}-{number}" for year, number in CVE_PATTERN.findall(text or "")}
    return sorted(found, key=_cve_sort_key)
