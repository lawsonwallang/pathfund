"""Tests for the Scholarship Manager (ngwebsolutions) adapter. They read a
hand-written HTML fixture with made-up Sample: content, so they never touch
the network. Run with: pytest"""

from pathlib import Path

from scraper import academicworks
from scraper.ngwebsolutions import parse_search, scrape_site, slug

FIXTURES = Path(__file__).parent / "fixtures"
SEARCH = "https://sample.scholarships.ngwebsolutions.com/Scholarships/Search"


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def parsed():
    return parse_search(fixture("ngwebsolutions_search.html"), SEARCH)


class FakeFetcher:
    """Serves pages from a dict. Unknown URLs return None, like a failed page."""

    def __init__(self, pages):
        self.pages = pages
        self.requested = []

    def get(self, url):
        self.requested.append(url)
        return self.pages.get(url)


def test_every_item_is_read_in_page_order():
    assert [s["name"] for s in parsed()] == [
        "Sample: Marching Band Award",  # extra spaces and the screen-reader label removed
        "Sample: First-Gen Gator Scholarship",
        "Sample: Endowed Scholarship in Accounting",
        "Sample: Endowed Scholarship in Accounting",
        "Sample: Graduate Research Fellowship",
    ]


def test_url_is_search_page_plus_name_fragment_and_repeats_stay_unique():
    urls = [s["url"] for s in parsed()]
    assert urls[0] == f"{SEARCH}#sample-marching-band-award"
    assert urls[2] == f"{SEARCH}#sample-endowed-scholarship-in-accounting"
    assert urls[3] == f"{SEARCH}#sample-endowed-scholarship-in-accounting-2"
    assert len(set(urls)) == len(urls)


def test_slug():
    assert slug("Sample: 3G's Award (2027)") == "sample-3g-s-award-2027"


def test_amount_comes_from_the_amount_label_only():
    scholarships = parsed()
    assert scholarships[1]["amount_text"] == "$1,000 per semester"
    assert scholarships[1]["amount"] == 1000.0
    # A range keeps its text but gives no single number
    assert scholarships[4]["amount_text"] == "$500 - $1,000"
    assert scholarships[4]["amount"] is None
    # No label table: no amount, even if the text mentions money elsewhere
    assert scholarships[0]["amount_text"] is None and scholarships[0]["amount"] is None


def test_description_keeps_label_rows_and_list_items_on_their_own_lines():
    lines = parsed()[1]["description"].split("\n")
    assert "TYPE: Merit based" in lines  # cells wrapped in <p> still join into one line
    assert "AMOUNT: $1,000 per semester" in lines
    assert "GPA REQUIREMENT: Minimum 2.7 GPA" in lines
    # A list value starts on its label's line and continues one item per line
    i = lines.index("OTHER REQUIREMENTS: Sample: first-generation student")
    assert lines[i + 1] == "Enrolled in 12 or more credit hours"


def test_description_is_full_text_and_deadline_stays_in_it():
    fellowship = parsed()[4]
    assert "Deadline is March 1." in fellowship["description"]
    assert fellowship["deadline"] is None and fellowship["deadline_text"] is None
    assert "(opens in a new tab)" not in parsed()[0]["description"]


def test_apply_url_prefers_the_name_link():
    assert parsed()[0]["extra_fields"] == {"apply_url": "https://example.com/sample-band/scholarships"}


def test_apply_url_keeps_the_sso_link_without_following_it():
    url = parsed()[1]["extra_fields"]["apply_url"]
    assert url.startswith("https://nextgensso.example.com/sp/startSSO.ping?")
    assert "TargetResource=" in url  # kept whole, & unescaped


def test_apply_url_makes_relative_links_absolute():
    assert parsed()[2]["extra_fields"]["apply_url"] == (
        "https://sample.scholarships.ngwebsolutions.com/ScholarX_StudentLanding.aspx"
    )


def test_no_apply_url_from_broken_or_mailto_links():
    assert parsed()[3]["extra_fields"] == {}  # broken name href, mailto only
    assert parsed()[4]["extra_fields"] == {}  # no links at all


def test_no_status_and_full_text_already_fetched():
    for s in parsed():
        assert s["section"] == "main"
        assert s["listing_status"] is None and s["summary"] is None
        assert s["detail_fetched"] is True


def test_records_have_the_same_keys_as_academicworks():
    base = "https://sample.academicworks.com"
    aw_pages = {f"{base}/opportunities": fixture("academicworks_listing_last.html")}
    aw_record = academicworks.scrape_site(FakeFetcher(aw_pages), f"{base}/opportunities")[0]
    assert all(set(s) == set(aw_record) for s in parsed())


def test_scrape_site_fetches_one_page_only():
    fetcher = FakeFetcher({SEARCH: fixture("ngwebsolutions_search.html")})
    scholarships = scrape_site(fetcher, SEARCH)
    assert len(scholarships) == 5
    assert fetcher.requested == [SEARCH]  # never follows apply or outside links


def test_scrape_site_limit():
    scholarships = scrape_site(FakeFetcher({SEARCH: fixture("ngwebsolutions_search.html")}), SEARCH, limit=2)
    assert [s["name"] for s in scholarships] == [
        "Sample: Marching Band Award",
        "Sample: First-Gen Gator Scholarship",
    ]


def test_scrape_site_failed_page_gives_nothing():
    assert scrape_site(FakeFetcher({}), SEARCH) == []
