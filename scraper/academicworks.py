"""Adapter for AcademicWorks scholarship sites (https://<school>.academicworks.com).

Many schools use the same AcademicWorks software, so their pages share the same
HTML layout and one adapter works for all of them:

- Listing pages (/opportunities, then ?page=2, ...) show a table with one row
  per scholarship: award amount, name + link, a short blurb, and a status.
- Two more sections use the same table: /opportunities/flexible (often titled
  "Grant Opportunities") and /opportunities/external (outside scholarships the
  school passes along). Every record is tagged main, flexible or external.
- Each opportunity page (/opportunities/12345) has the name and full
  description in a header, then label/value pairs written as
  <dl><dt>Award</dt><dd>$1,000.00</dd></dl>.

The parse_* functions only read HTML strings, so tests can feed them saved
files with no network. scrape_site() is the part that actually fetches.
"""

import re
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup

MAX_LISTING_PAGES = 100  # safety net in case "next" links ever loop

# Besides the main /opportunities listing, sites can have two more public
# sections, reachable only from the site menu. Found by URL, not by page title,
# because titles vary (sjcd calls flexible "Grant Opportunities").
EXTRA_SECTIONS = ["flexible", "external"]


def clean(text):
    """Collapse runs of spaces and newlines into single spaces."""
    return " ".join(text.split())


def block_text(element):
    """Readable text from HTML: keep line breaks between paragraphs and list
    items, but not around inline tags like <span>."""
    for button in element.select("a.js-show-all"):
        button.decompose()  # the "Show 1 more" button, not real content
    for br in element.find_all("br"):
        br.replace_with("\n")
    # Line break before and after each block, so a nested list doesn't run
    # into the text right before it ("...major?Are you...").
    for block in element.find_all(["p", "li", "div", "ol", "ul"]):
        block.insert(0, "\n")
        block.append("\n")
    lines = (clean(line) for line in element.get_text().split("\n"))
    return "\n".join(line for line in lines if line)


def parse_listing(html, page_url):
    """Read one listing page. Returns (rows, next_url).

    rows: dicts with name, url (absolute), amount_text, summary, listing_status
    next_url: absolute URL of the next page, or None on the last page
    """
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for tr in soup.select("table tr"):
        link = tr.select_one('th[scope="row"] a[href*="/opportunities/"]')
        if link is None:
            continue  # header row or something else
        cells = tr.find_all("td")
        summary = tr.select_one('th[scope="row"] div')
        # The last column says "Ended" for closed scholarships, or shows
        # <span>Deadline</span><span>04/01/2027</span> for open ones. The " "
        # separator keeps the two spans from running together.
        status_text = clean(cells[-1].get_text(" ")) if len(cells) >= 2 else ""
        rows.append(
            {
                "name": clean(link.get_text()),
                "url": urljoin(page_url, link["href"]),
                "amount_text": clean(cells[0].get_text()) if cells else None,
                "summary": clean(summary.get_text()) if summary else None,
                "listing_status": parse_status(status_text),
                "listing_status_text": status_text or None,
            }
        )

    # On the last page the Next link is still there (pointing at a page that
    # doesn't exist) but marked disabled, so check for that, not just the link.
    next_link = soup.select_one('a[rel="next"]')
    if (
        next_link is None
        or not next_link.get("href")
        or "disabled" in (next_link.get("class") or [])
        or next_link.get("aria-disabled") == "true"
    ):
        next_url = None
    else:
        next_url = urljoin(page_url, next_link["href"])
    return rows, next_url


def parse_status(text):
    """The listing's status column as "open", "ended", or None if blank or unknown.
    "Ended" -> "ended"; "Deadline 04/01/2027" -> "open"."""
    lowered = (text or "").lower()
    if "ended" in lowered:
        return "ended"
    if "deadline" in lowered or re.search(r"\d{1,2}/\d{1,2}/\d{4}", lowered):
        return "open"
    return None


def parse_opportunity(html, url):
    """Read one opportunity page into a dict."""
    soup = BeautifulSoup(html, "html.parser")
    header = soup.select_one("header.section-header")
    name, description = None, None
    if header is not None:
        title = header.find(["h1", "h2", "h3"])
        if title is not None:
            name = clean(title.get_text())
            title.extract()  # remove it so it isn't repeated in the description
        description = block_text(header) or None

    # Every <dt>label</dt><dd>value</dd> pair on the page.
    fields = {}
    for dl in soup.select("dl"):
        for dt in dl.find_all("dt"):
            dd = dt.find_next_sibling("dd")
            if dd is not None:
                fields[clean(dt.get_text())] = block_text(dd)

    return {
        "name": name,
        "url": url,
        "description": description,
        "amount_text": fields.pop("Award", None),
        "deadline_text": fields.pop("Deadline", None),
        "extra_fields": fields,  # everything else, e.g. "Supplemental Questions"
    }


def parse_amount(text):
    """A dollar amount as a number, only when the text has exactly one.
    "$1,656.25" -> 1656.25; "Varies", "$500 - $1,000", "" -> None.
    "$0.00" -> None too: sites use it as a placeholder, not a real award."""
    amounts = re.findall(r"\$\s*([\d,]+(?:\.\d+)?)", text or "")
    if len(amounts) != 1:
        return None
    amount = float(amounts[0].replace(",", ""))
    return amount if amount > 0 else None


def parse_deadline(text):
    """The first MM/DD/YYYY date as "YYYY-MM-DD", or None."""
    match = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text or "")
    if not match:
        return None
    month, day, year = (int(g) for g in match.groups())
    try:
        return date(year, month, day).isoformat()
    except ValueError:  # e.g. 02/30/2026
        return None


def collect_section(fetcher, start_url, section, seen, limit=None):
    """Listing rows for one section, following "next" links. Each row is
    tagged with its section. URLs already in `seen` (e.g. a scholarship listed
    in both main and external) are skipped, so the first section wins."""
    rows = []
    url, pages = start_url, 0
    while url and pages < MAX_LISTING_PAGES:
        if limit is not None and len(rows) >= limit:
            break
        html = fetcher.get(url)
        pages += 1
        if html is None:
            break
        page_rows, url = parse_listing(html, url)
        new_rows = [r for r in page_rows if r["url"] not in seen]
        if not new_rows:
            break  # an empty page, or nothing new: past the end, so stop
        for r in new_rows:
            seen.add(r["url"])
            r["section"] = section
        rows.extend(new_rows)
    return rows


def scrape_site(fetcher, start_url, limit=None):
    """Collect every listing row from the main listing and the extra sections,
    then fetch each opportunity page. Returns a list of scholarship dicts.

    fetcher: anything with get(url) -> html or None (tests pass a fake one)
    limit:   only the first N scholarships in total, for quick tries
             (main comes first, so a small limit may never reach the extra sections)
    """
    seen = set()
    rows = collect_section(fetcher, start_url, "main", seen, limit)
    for section in EXTRA_SECTIONS:
        remaining = None if limit is None else limit - len(rows)
        if remaining is not None and remaining <= 0:
            break
        rows += collect_section(fetcher, f"{start_url.rstrip('/')}/{section}", section, seen, remaining)

    if limit is not None:
        rows = rows[:limit]

    scholarships = []
    for row in rows:
        html = fetcher.get(row["url"])
        detail = parse_opportunity(html, row["url"]) if html else {}
        # Prefer the full opportunity page; fall back to what the listing showed.
        amount_text = detail.get("amount_text") or row["amount_text"]
        deadline_text = detail.get("deadline_text")
        scholarships.append(
            {
                "name": detail.get("name") or row["name"],
                "url": row["url"],
                "section": row["section"],  # main, flexible or external
                "amount": parse_amount(amount_text),
                "amount_text": amount_text,
                "deadline": parse_deadline(deadline_text),
                "deadline_text": deadline_text,
                "description": detail.get("description"),
                "summary": row["summary"],
                "listing_status": row["listing_status"],
                "listing_status_text": row["listing_status_text"],
                "extra_fields": detail.get("extra_fields", {}),
                "detail_fetched": bool(html),
            }
        )
    return scholarships
