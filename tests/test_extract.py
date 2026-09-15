from cti_clusterer.extract import clean_summary, extract_cves, html_to_text


def test_html_to_text_strips_tags_entities_and_scripts():
    html = "<p>Patch <b>now</b> &amp; reboot</p><script>alert('x')</script><p>Done</p>"
    assert html_to_text(html) == "Patch now & reboot Done"


def test_html_to_text_handles_empty_input():
    assert html_to_text(None) == ""
    assert html_to_text("") == ""


def test_clean_summary_removes_wordpress_boilerplate():
    text = "A worm spreads through routers. The post Worm hits routers appeared first on Blog."
    assert clean_summary(text) == "A worm spreads through routers."


def test_clean_summary_removes_trailing_read_more_markers():
    assert clean_summary("Attackers moved laterally […]") == "Attackers moved laterally"
    assert clean_summary("Attackers moved laterally. Read more at the source") == (
        "Attackers moved laterally."
    )


def test_clean_summary_truncates_at_a_word_boundary():
    summary = clean_summary("word " * 100, max_length=22)
    assert summary == "word word word word …"


def test_extract_cves_normalises_deduplicates_and_sorts():
    text = "cve-2099-10000 and CVE-2099-9999, again CVE-2099-10000; old CVE-1999-0001"
    assert extract_cves(text) == ["CVE-1999-0001", "CVE-2099-9999", "CVE-2099-10000"]


def test_extract_cves_ignores_malformed_ids():
    assert extract_cves("CVE-99-1234, CVE-2024-123, XCVE-2024-12345, CVE2024-1234") == []
    assert extract_cves("") == []


def test_clean_summary_removes_creative_commons_footers():
    text = (
        "(c) SANS Internet Storm Center. https://isc.sans.edu Creative Commons "
        "Attribution-Noncommercial 3.0 United States License."
    )
    assert clean_summary(text) == ""
    assert clean_summary("Scans for Proxmox servers rose. " + text) == (
        "Scans for Proxmox servers rose."
    )
