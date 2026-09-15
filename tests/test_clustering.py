from datetime import datetime

from cti_clusterer.clustering import cluster_articles

from helpers import FakeArticle

VPN_1 = FakeArticle(
    "ExampleVPN gateway authentication bypass exploited",
    "Attackers exploit an authentication bypass in ExampleVPN gateway appliances.",
    source="Wire",
)
VPN_2 = FakeArticle(
    "ExampleVPN releases gateway fix for exploited authentication bypass",
    "ExampleVPN gateway customers should install the fix for the authentication bypass.",
    source="Journal",
)
RANSOM_1 = FakeArticle(
    "Otter42 ransomware hits hospital network",
    "The Otter42 ransomware gang encrypted servers at a hospital network.",
    source="Wire",
)
RANSOM_2 = FakeArticle(
    "Hospital network confirms Otter42 ransomware incident",
    "The hospital network confirmed the Otter42 ransomware incident.",
    source="Daily",
)
OTHER = FakeArticle(
    "Timing side channel found in DemoChip processors",
    "Researchers leak encryption keys across virtual machines on DemoChip.",
)


def title_groups(stories):
    return {frozenset(article.title for article in story.articles) for story in stories}


def test_no_articles_means_no_stories():
    assert cluster_articles([]) == []


def test_single_article_becomes_one_story():
    [story] = cluster_articles([OTHER])
    assert story.articles == [OTHER]
    assert story.size == 1


def test_articles_about_the_same_event_are_grouped():
    stories = cluster_articles([VPN_1, RANSOM_1, OTHER, VPN_2, RANSOM_2])

    assert title_groups(stories) == {
        frozenset({VPN_1.title, VPN_2.title}),
        frozenset({RANSOM_1.title, RANSOM_2.title}),
        frozenset({OTHER.title}),
    }
    vpn_story = next(story for story in stories if VPN_1 in story.articles)
    assert "examplevpn" in vpn_story.keywords
    assert vpn_story.sources == ["Journal", "Wire"]


def test_stories_covered_by_more_sources_come_first():
    stories = cluster_articles([OTHER, VPN_1, VPN_2])
    assert stories[0].size == 2
    assert stories[-1].articles == [OTHER]


def test_shared_cve_links_articles_in_different_languages():
    english = FakeArticle("ExampleCMS remote code execution fixed", cves=("CVE-2099-30011",))
    german = FakeArticle(
        "Kritische Sicherheitslücke in Beispielsoftware - Updates verfügbar",
        "Schadcode kann ausgeführt werden.",
        source="CERT",
        cves=("CVE-2099-30011",),
    )
    [story] = cluster_articles([english, german])
    assert story.size == 2
    assert story.cves == ["CVE-2099-30011"]
    assert all(not keyword.startswith("cve-") for keyword in story.keywords)


def test_roundups_listing_many_cves_do_not_link_stories():
    specific = FakeArticle("ExampleCMS remote code execution fixed", cves=("CVE-2099-1001",))
    roundup = FakeArticle(
        "Monthly browser and kernel release notes",
        cves=tuple(f"CVE-2099-100{i}" for i in range(1, 7)),
    )
    assert len(cluster_articles([specific, roundup])) == 2


def test_documents_made_only_of_stop_words_do_not_crash():
    stories = cluster_articles([FakeArticle("The"), FakeArticle("and the")])
    assert len(stories) == 2
    assert all(story.keywords == [] for story in stories)


def test_story_properties_and_search():
    newer = FakeArticle("Otter42 leak site lists hospital", published=datetime(2099, 1, 5))
    [story] = cluster_articles([RANSOM_1, newer], distance_threshold=0.99)
    assert story.latest == datetime(2099, 1, 5)
    assert story.headline in {RANSOM_1.title, newer.title}
    assert story.matches("OTTER42")
    assert story.matches("  ")
    assert not story.matches("acmemail")
    assert story.to_dict()["size"] == 2
