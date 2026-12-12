"""Adapter for the Thurgood Marshall College Fund (https://tmcf.org), a WordPress
site built with Beaver Builder.

- The listing (/scholarships/open-scholarships) is one page of cards, grouped
  by academic year: div.fl-post-grid-post > h3.fl-post-grid-title > a. The FAQ
  accordion further down the page is not scholarships and is ignored.
- Each detail page keeps its content in div#primary (no site header or footer):
  the name in h1, then h4 headings ("Scholarship Overview:", "Eligibility
  Requirements:", "How to Apply:", "Application Dates:") each followed by a
  rich-text module, then a "Click Here to Apply" button to the portal login.
- There is no amount field (amounts are in prose, left for LLM extraction) and
  no status. Every listed scholarship is on the "Open Scholarships" page, so it
  is marked open, unless its "closes <date>" has already passed: then ended.
- The apply button's link is kept as extra_fields["apply_url"] and never
  followed: the portal needs a login.

parse_* only read HTML strings, so tests can feed them saved files.
scrape_site() is the part that fetches.
"""

import re
from datetime import date, datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from scraper.academicworks import block_text, clean

OPEN_PAGE_NOTE = "listed on Open Scholarships"
CLOSES = re.compile(r"closes\s+(?:on\s+)?([A-Za-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})", re.I)


def parse_listing(html, page_url):
    """The scholarship cards on the listing page: dicts with name and url."""
    soup = BeautifulSoup(html, "html.parser")
    rows, seen = [], set()
    for link in soup.select("div.fl-post-grid-post h3.fl-post-grid-title a[href]"):
        url = urljoin(page_url, link["href"].strip())
        if url in seen:
            continue
        seen.add(url)
        rows.append({"name": clean(link.get_text()), "url": url})
    return rows


def parse_closes(text):
    """The date after "closes" as "YYYY-MM-DD", or None.
    "... and closes January 8, 2027, at 11:59 p.m." -> "2027-01-08"."""
    match = CLOSES.search(text or "")
    if not match:
        return None
    month, day, year = match.groups()
    for fmt in ("%B %d %Y", "%b %d %Y"):  # "January" or "Jan"
        try:
            return datetime.strptime(f"{month} {day} {year}", fmt).date().isoformat()
        except ValueError:
            continue
    return None


def section_text(primary, heading):
    """The text of the rich-text module right after the h4 that starts with
    `heading`, or None."""
    for h4 in primary.find_all("h4"):
        if clean(h4.get_text()).lower().startswith(heading.lower()):
            module = h4.find_parent(class_="fl-module") or h4
            body = module.find_next_sibling(class_="fl-module-rich-text")
            return block_text(body) if body else None
    return None


def parse_detail(html, url):
    """Read one scholarship page into a dict."""
    soup = BeautifulSoup(html, "html.parser")
    primary = soup.select_one("#primary")
    if primary is None:
        return {}
    title = primary.find("h1")
    name = clean(title.get_text()) if title else None
    button = primary.select_one(".fl-module-button a.fl-button[href]")
    apply_url = urljoin(url, button["href"].strip()) if button else None
    deadline_text = section_text(primary, "Application Dates")

    # The description is everything else in #primary: drop the title (kept
    # in name) and the button (kept in apply_url). The h4 headings stay as lines.
    if title is not None:
        title.decompose()
    for module in primary.select(".fl-module-button"):
        module.decompose()
    return {
        "name": name,
        "description": block_text(primary) or None,
        "deadline_text": deadline_text,
        "apply_url": apply_url,
    }


def listing_status(deadline, today):
    """Open, because the site lists it under Open Scholarships, unless the
    closing date has already passed. Closing day itself still counts as open."""
    if deadline is not None and deadline < today.isoformat():
        return "ended"
    return "open"


def scrape_site(fetcher, start_url, limit=None, today=None):
    """Fetch the listing, then each scholarship page. Same signature as the
    other adapters (plus `today`, for tests). Returns [] if the listing fails."""
    today = today or date.today()
    html = fetcher.get(start_url)
    if html is None:
        return []
    rows = parse_listing(html, start_url)
    if limit is not None:
        rows = rows[:limit]

    scholarships = []
    for row in rows:
        page = fetcher.get(row["url"])
        detail = parse_detail(page, row["url"]) if page else {}
        deadline_text = detail.get("deadline_text")
        deadline = parse_closes(deadline_text)
        status = listing_status(deadline, today)
        scholarships.append(
            {
                "name": detail.get("name") or row["name"],
                "url": row["url"],
                "section": "main",
                "amount": None,  # no amount field; "up to $15,000" stays in the description
                "amount_text": None,
                "deadline": deadline,
                "deadline_text": deadline_text,
                "description": detail.get("description"),
                "summary": None,
                "listing_status": status,
                "listing_status_text": OPEN_PAGE_NOTE
                if status == "open"
                else f"{OPEN_PAGE_NOTE}; closed {deadline}",
                "extra_fields": {"apply_url": detail["apply_url"]} if detail.get("apply_url") else {},
                "detail_fetched": bool(page),
            }
        )
    return scholarships
