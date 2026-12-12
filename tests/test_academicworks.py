"""Tests for the AcademicWorks adapter. They read hand-written HTML fixtures,
so they never touch the network. Run with: pytest"""

from pathlib import Path

import pytest

from scraper.academicworks import (
    parse_amount,
    parse_deadline,
    parse_listing,
    parse_opportunity,
    parse_status,
    scrape_site,
)

FIXTURES = Path(__file__).parent / "fixtures"
BASE = "https://sample.academicworks.com"


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


# --- listing pages -----------------------------------------------------------


def test_listing_rows():
    rows, _ = parse_listing(fixture("academicworks_listing.html"), f"{BASE}/opportunities")
    assert [r["name"] for r in rows] == [
        "Sample: Future Builders Scholarship",
        "Sample: Health Careers Award",  # extra spaces collapsed
        "Sample: Performing Arts Grant",
    ]
    # Relative links become full URLs
    assert rows[0]["url"] == f"{BASE}/opportunities/1"
    assert [r["amount_text"] for r in rows] == [
        "$1,500.00",
        "Varies",
        "Varies/Determined by enrollment in sample courses",
    ]
    assert [r["listing_status"] for r in rows] == ["ended", "open", "ended"]
    # The raw text is kept too, with a space between the two <span>s
    assert rows[1]["listing_status_text"] == "Deadline 04/01/2027"
    assert rows[0]["summary"] == "For students who build things and share them..."
    assert rows[2]["summary"] is None  # this row has no blurb


def test_listing_next_page():
    _, next_url = parse_listing(fixture("academicworks_listing.html"), f"{BASE}/opportunities")
    assert next_url == f"{BASE}/?page=2"


def test_last_listing_page_has_no_next():
    _, next_url = parse_listing(fixture("academicworks_listing_last.html"), f"{BASE}/?page=2")
    assert next_url is None


# --- opportunity pages -------------------------------------------------------


def test_opportunity_page():
    opp = parse_opportunity(fixture("academicworks_opportunity.html"), f"{BASE}/opportunities/1")
    assert opp["name"] == "Sample: Future Builders Scholarship"
    assert opp["url"] == f"{BASE}/opportunities/1"
    assert opp["amount_text"] == "$1,500.00"
    assert opp["deadline_text"] == "03/15/2025"
    # Inline tags like <span>STEM</span> stay on the same line; <br> becomes a line break
    assert opp["description"] == (
        "The Future Builders Scholarship (STEM) is a $1,500.00 award. To be eligible, students must:\n"
        "1. Be enrolled in a computing program\n"
        "2. Have a minimum GPA of 3.0"
    )
    # The name isn't repeated inside the description
    assert "Future Builders Scholarship\n" not in opp["description"]


def test_opportunity_extra_fields():
    opp = parse_opportunity(fixture("academicworks_opportunity.html"), f"{BASE}/opportunities/1")
    # Award and Deadline are pulled out; everything else is kept as-is
    assert set(opp["extra_fields"]) == {"Supplemental Questions"}
    # Nested list items get their own lines, and the "Show 1 more" button is dropped
    assert opp["extra_fields"]["Supplemental Questions"] == (
        "What are you building?\nLink to your project.\nWhy this field?"
    )


def test_opportunity_page_missing_parts():
    opp = parse_opportunity("<html><body><p>Nothing here</p></body></html>", f"{BASE}/opportunities/9")
    assert opp["name"] is None
    assert opp["description"] is None
    assert opp["amount_text"] is None
    assert opp["deadline_text"] is None
    assert opp["extra_fields"] == {}


# --- status, amount and deadline parsing -------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Ended", "ended"),  # sjcd, uhf
        ("Deadline 04/01/2027", "open"),  # pvamu: open scholarships show their deadline
        ("04/01/2027", "open"),
        ("", None),  # one sjcd row has a blank status
        (None, None),
        ("Something new", None),  # unknown text: don't guess
    ],
)
def test_parse_status(text, expected):
    assert parse_status(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("$1,500.00", 1500.0),
        ("$1,656.25", 1656.25),
        ("$375", 375.0),
        ("$ 2,000", 2000.0),
        ("Up to $5,000 per year", 5000.0),
        ("Varies", None),
        ("$500 - $1,000", None),  # a range: no single number
        ("$0.00", None),  # placeholder, not a real award
        ("", None),
        (None, None),
    ],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("09/23/2019", "2019-09-23"),
        ("3/5/2026", "2026-03-05"),
        ("03/15/2025 11:59PM CDT", "2025-03-15"),
        ("02/30/2026", None),  # not a real date
        ("Rolling", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_deadline(text, expected):
    assert parse_deadline(text) == expected


# --- scrape_site, with a fake fetcher instead of the network ----------------


class FakeFetcher:
    """Serves pages from a dict. Unknown URLs return None, like a skipped page."""

    def __init__(self, pages):
        self.pages = pages
        self.requested = []

    def get(self, url):
        self.requested.append(url)
        return self.pages.get(url)


def site_pages():
    return {
        f"{BASE}/opportunities": fixture("academicworks_listing.html"),
        f"{BASE}/?page=2": fixture("academicworks_listing_last.html"),
        f"{BASE}/opportunities/1": fixture("academicworks_opportunity.html"),
        # /opportunities/2, /3 and the last page's rows are "skipped" (not in the dict)
    }


def test_scrape_site_follows_pagination():
    fetcher = FakeFetcher(site_pages())
    scholarships = scrape_site(fetcher, f"{BASE}/opportunities")
    assert f"{BASE}/?page=2" in fetcher.requested
    last_page_rows, _ = parse_listing(fixture("academicworks_listing_last.html"), f"{BASE}/?page=2")
    assert len(scholarships) == 3 + len(last_page_rows)


def test_scrape_site_merges_detail_page():
    first = scrape_site(FakeFetcher(site_pages()), f"{BASE}/opportunities")[0]
    assert first["amount"] == 1500.0
    assert first["deadline"] == "2025-03-15"
    assert first["description"].startswith("The Future Builders Scholarship")
    assert first["listing_status"] == "ended"
    assert first["detail_fetched"] is True


def test_scrape_site_keeps_listing_data_when_page_skipped():
    second = scrape_site(FakeFetcher(site_pages()), f"{BASE}/opportunities")[1]
    assert second["name"] == "Sample: Health Careers Award"
    assert second["amount_text"] == "Varies"
    assert second["amount"] is None
    assert second["description"] is None
    assert second["detail_fetched"] is False


def test_scrape_site_limit():
    fetcher = FakeFetcher(site_pages())
    scholarships = scrape_site(fetcher, f"{BASE}/opportunities", limit=2)
    assert len(scholarships) == 2
    # 2 rows were already on page 1, so page 2 and the extra sections are never requested
    assert f"{BASE}/?page=2" not in fetcher.requested
    assert f"{BASE}/opportunities/external" not in fetcher.requested


# --- extra sections: /opportunities/flexible and /opportunities/external ----


def site_with_sections():
    pages = site_pages()
    pages[f"{BASE}/opportunities/flexible"] = fixture("academicworks_flexible.html")
    pages[f"{BASE}/opportunities/external"] = fixture("academicworks_external.html")
    return pages


def test_scrape_site_visits_extra_sections_by_url():
    fetcher = FakeFetcher(site_with_sections())
    scrape_site(fetcher, f"{BASE}/opportunities")
    assert f"{BASE}/opportunities/flexible" in fetcher.requested
    assert f"{BASE}/opportunities/external" in fetcher.requested


def test_every_record_is_tagged_with_its_section():
    scholarships = scrape_site(FakeFetcher(site_with_sections()), f"{BASE}/opportunities")
    by_url = {s["url"]: s["section"] for s in scholarships}
    assert by_url[f"{BASE}/opportunities/1"] == "main"
    assert by_url[f"{BASE}/opportunities/4"] == "main"  # from main's page 2
    assert by_url[f"{BASE}/opportunities/10"] == "flexible"
    assert by_url[f"{BASE}/opportunities/20"] == "external"
    assert by_url[f"{BASE}/opportunities/21"] == "external"
    assert all(s["section"] in {"main", "flexible", "external"} for s in scholarships)


def test_scholarship_in_two_sections_is_kept_once():
    # /opportunities/1 is on the main listing AND the external page
    scholarships = scrape_site(FakeFetcher(site_with_sections()), f"{BASE}/opportunities")
    urls = [s["url"] for s in scholarships]
    assert urls.count(f"{BASE}/opportunities/1") == 1
    assert len(urls) == len(set(urls))
    # main (3 + 1) + flexible (1) + external (2 new; the duplicate is skipped)
    assert len(scholarships) == 7
    # The first section wins: it stays tagged "main"
    first = next(s for s in scholarships if s["url"] == f"{BASE}/opportunities/1")
    assert first["section"] == "main"


def test_nothing_is_filtered_out():
    # Grants, emergency funds and outside awards are all kept; validation decides later
    names = {s["name"] for s in scrape_site(FakeFetcher(site_with_sections()), f"{BASE}/opportunities")}
    assert "Sample: Emergency Assistance Fund" in names
    assert "Sample: National Service Scholarship" in names


def test_external_section_quirks():
    scholarships = scrape_site(FakeFetcher(site_with_sections()), f"{BASE}/opportunities")
    by_url = {s["url"]: s for s in scholarships}
    national = by_url[f"{BASE}/opportunities/20"]
    assert national["listing_status"] == "open"  # "Visit by 02/04/2027"
    assert national["listing_status_text"] == "Visit by 02/04/2027"
    assert national["amount"] == 7000.0
    essay = by_url[f"{BASE}/opportunities/21"]
    assert essay["amount"] is None  # a link, not an amount
    assert essay["amount_text"] == "https://example.com/sample-scholarship"
    flexible = by_url[f"{BASE}/opportunities/10"]
    assert flexible["listing_status"] is None  # blank status column
    # One dollar figure, so it's parsed (like "Up to $5,000 per year" above);
    # the "up to" wording stays in amount_text for the validation slice.
    assert flexible["amount"] == 500.0
    assert flexible["amount_text"] == "Awards up to $500"


def test_missing_sections_are_fine():
    # Most sites have an empty or missing flexible/external page
    scholarships = scrape_site(FakeFetcher(site_pages()), f"{BASE}/opportunities")
    assert {s["section"] for s in scholarships} == {"main"}


def test_scrape_site_stops_at_empty_page():
    # Real AcademicWorks sites keep an ACTIVE "Next" link on empty pages past
    # the end (uhf ?page=3 links to ?page=4, forever). An empty page must stop us.
    first = fixture("academicworks_listing.html")  # its Next goes to ?page=2
    empty = first.split("<tbody>")[0] + "<tbody></tbody></table>" + first.split("</table>")[1]
    fetcher = FakeFetcher({f"{BASE}/opportunities": first, f"{BASE}/?page=2": empty})
    scholarships = scrape_site(fetcher, f"{BASE}/opportunities")
    assert len(scholarships) == 3
    assert f"{BASE}/?page=3" not in fetcher.requested


def test_scrape_site_stops_if_pagination_repeats():
    # A "next" link that points back to a page we've seen shouldn't loop forever
    looping = {
        f"{BASE}/opportunities": fixture("academicworks_listing.html"),
        f"{BASE}/?page=2": fixture("academicworks_listing.html"),
    }
    scholarships = scrape_site(FakeFetcher(looping), f"{BASE}/opportunities")
    assert len(scholarships) == 3
