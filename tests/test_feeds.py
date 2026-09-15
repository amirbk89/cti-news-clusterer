import re

import pytest

from cti_clusterer.config import DEFAULT_FEEDS_FILE
from cti_clusterer.feeds import Feed, load_feeds


def write(tmp_path, text):
    path = tmp_path / "feeds.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_feeds_reads_entries(tmp_path):
    path = write(
        tmp_path,
        '[[feed]]\nname = "One"\nurl = "https://example.com/1.xml"\n'
        '[[feed]]\nname = " Two "\nurl = "http://example.com/2.xml"\n',
    )
    assert load_feeds(path) == [
        Feed("One", "https://example.com/1.xml"),
        Feed("Two", "http://example.com/2.xml"),
    ]


def test_load_feeds_reads_exclude_patterns(tmp_path):
    path = write(
        tmp_path,
        '[[feed]]\nname = "ISC"\nurl = "https://example.com/isc.xml"\nexclude = "^Stormcast"\n',
    )
    [feed] = load_feeds(path)
    assert feed.exclude.search("Stormcast for Monday")
    assert not feed.exclude.search("Scans for Proxmox servers")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('[[feed]]\nname = "No URL"\n', "missing"),
        ('[[feed]]\nname = "Bad"\nurl = "file:///etc/passwd"\n', "invalid URL"),
        ("title = 'no feeds here'\n", "no [[feed]] entries"),
        (
            '[[feed]]\nname = "Bad"\nurl = "https://example.com/x.xml"\nexclude = "(unclosed"\n',
            "invalid exclude pattern",
        ),
    ],
)
def test_load_feeds_rejects_invalid_files(tmp_path, text, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        load_feeds(write(tmp_path, text))


def test_default_feed_list_is_valid():
    feeds = load_feeds(DEFAULT_FEEDS_FILE)
    assert len(feeds) >= 3
    assert all(feed.url.startswith("https://") for feed in feeds)
