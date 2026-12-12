"""Tests for the TMCF adapter. They read hand-written HTML fixtures with
made-up Sample: content, so they never touch the network. Run with: pytest"""

from datetime import date
from pathlib import Path

from scraper import academicworks
from scraper.tmcf import listing_status, parse_closes, parse_detail, parse_listing, scrape_site

FIXTURES = Path(__file__).parent / "fixtures"
LISTING = "https://example.com/scholarships/open-scholarships"
HBCU = "https://example.com/open-scholarships/sample-hbcu-leaders-scholarship/"
FINISH = "https://example.com/open-scholarships/sample-finish-line-scholarship/"
ROLLING = "https://example.com/open-scholarships/sample-rolling-award/"
BEFORE_CLOSE = date(2026, 12, 10)  # the fixture's page closes January 8, 2027


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeFetcher:
    """Serves pages from a dict. Unknown URLs return None, like a skipped page."""

    def __init__(self, pages):
        self.pages = pages
        self.requested = []

    def get(self, url):
        self.requested.append(url)
        return self.pages.get(url)


def site_pages():
    return {LISTING: fixture("tmcf_listing.html"), HBCU: fixture("tmcf_detail.html")}


# --- listing -------------------------------------------------------------------


def test_listing_reads_cards_only_not_the_faq():
    rows = parse_listing(fixture("tmcf_listing.html"), LISTING)
    assert [r["name"] for r in rows] == [
        "2026-2027 Sample | Finish Line Scholarship",  # extra spaces collapsed
        "2027-2028 Sample | HBCU Leaders Scholarship",
        "2027-2028 Sample | Rolling Award",
    ]
    assert rows[1]["url"] == HBCU  # relative link made absolute


# --- detail page ---------------------------------------------------------------


def test_detail_name_description_and_apply_url():
    detail = parse_detail(fixture("tmcf_detail.html"), HBCU)
    assert detail["name"] == "2027-2028 Sample | HBCU Leaders Scholarship"
    lines = detail["description"].split("\n")
    assert lines[0] == "Scholarship Overview:"
    assert "Eligibility Requirements:" in lines
    assert "Current cumulative grade point average of 2.75 or higher" in lines
    assert detail["apply_url"] == "https://portal.example.com/studentlogin.asp"


def test_detail_leaves_out_title_button_header_and_footer():
    description = parse_detail(fixture("tmcf_detail.html"), HBCU)["description"]
    assert "HBCU Leaders" not in description  # the title is in name, not repeated
    assert "Click Here to Apply" not in description
    assert "Donate" not in description and "All Rights Reserved" not in description


def test_detail_deadline_text_is_the_application_dates_section():
    detail = parse_detail(fixture("tmcf_detail.html"), HBCU)
    assert detail["deadline_text"].startswith("This application opens August 3, 2026")


def test_detail_without_primary_gives_nothing():
    assert parse_detail("<html><body><p>Sample: moved</p></body></html>", HBCU) == {}


# --- closing date and status -----------------------------------------------------


def test_parse_closes():
    assert parse_closes("opens August 3, 2026 , and closes January 8, 2027, at 11:59 p.m.") == "2027-01-08"
    assert parse_closes("Closes on Feb. 1, 2027") == "2027-02-01"
    assert parse_closes("Applications are accepted on a rolling basis.") is None
    assert parse_closes("closes Smarch 1, 2027") is None  # not a month
    assert parse_closes(None) is None


def test_status_is_open_until_the_closing_date_passes():
    assert listing_status("2027-01-08", date(2026, 12, 10)) == "open"
    assert listing_status("2027-01-08", date(2027, 1, 8)) == "open"  # closing day still counts
    assert listing_status("2027-01-08", date(2027, 1, 9)) == "ended"
    assert listing_status(None, date(2027, 1, 9)) == "open"  # no date: trust the Open page


def test_scrape_marks_past_closing_date_as_ended():
    after = scrape_site(FakeFetcher(site_pages()), LISTING, today=date(2027, 1, 9))[1]
    assert after["deadline"] == "2027-01-08"
    assert after["listing_status"] == "ended"
    assert after["listing_status_text"] == "listed on Open Scholarships; closed 2027-01-08"


# --- the whole site ----------------------------------------------------------------


def test_scrape_site_merges_listing_and_detail():
    hbcu = scrape_site(FakeFetcher(site_pages()), LISTING, today=BEFORE_CLOSE)[1]
    assert hbcu["name"] == "2027-2028 Sample | HBCU Leaders Scholarship"
    assert hbcu["url"] == HBCU and hbcu["section"] == "main"
    assert hbcu["deadline"] == "2027-01-08"
    assert hbcu["listing_status"] == "open"
    assert hbcu["listing_status_text"] == "listed on Open Scholarships"
    assert hbcu["amount"] is None and hbcu["amount_text"] is None  # "$15,000" stays in the prose
    assert "up to $15,000" in hbcu["description"]
    assert hbcu["extra_fields"] == {"apply_url": "https://portal.example.com/studentlogin.asp"}
    assert hbcu["detail_fetched"] is True


def test_scrape_site_keeps_listing_data_when_page_skipped():
    finish = scrape_site(FakeFetcher(site_pages()), LISTING, today=BEFORE_CLOSE)[0]
    assert finish["name"] == "2026-2027 Sample | Finish Line Scholarship"
    assert finish["description"] is None and finish["deadline"] is None
    assert finish["listing_status"] == "open"
    assert finish["extra_fields"] == {}
    assert finish["detail_fetched"] is False


def test_scrape_site_requests_only_listing_and_detail_pages():
    fetcher = FakeFetcher(site_pages())
    scrape_site(fetcher, LISTING, today=BEFORE_CLOSE)
    assert fetcher.requested == [LISTING, FINISH, HBCU, ROLLING]  # never the portal or FAQ links


def test_scrape_site_limit():
    fetcher = FakeFetcher(site_pages())
    assert len(scrape_site(fetcher, LISTING, limit=1, today=BEFORE_CLOSE)) == 1
    assert fetcher.requested == [LISTING, FINISH]


def test_scrape_site_failed_listing_gives_nothing():
    assert scrape_site(FakeFetcher({}), LISTING) == []


def test_records_have_the_same_keys_as_academicworks():
    base = "https://sample.academicworks.com"
    aw_pages = {f"{base}/opportunities": fixture("academicworks_listing_last.html")}
    aw_record = academicworks.scrape_site(FakeFetcher(aw_pages), f"{base}/opportunities")[0]
    for record in scrape_site(FakeFetcher(site_pages()), LISTING, today=BEFORE_CLOSE):
        assert set(record) == set(aw_record)
