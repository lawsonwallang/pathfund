"""Adapter for Scholarship Manager sites by NG Web Solutions
(https://<school>.scholarships.ngwebsolutions.com).

Unlike AcademicWorks, the public part of these sites is a single page:

- /Scholarships/Search lists every scholarship at once (no paging), each as
  <li class="result"> with the name in <h3> and the full description in
  <div class="ng-force-wrap">.
- There are no public detail pages, deadlines or open/ended status. Some schools
  (UHD) write a label table in the description (TYPE:, AMOUNT:, GPA
  REQUIREMENT: ...); the AMOUNT: cell becomes amount_text. Anything else, such
  as a deadline in the text, is left in the description for the LLM extraction.
- Applying needs a login, so we never follow links; the item's best link is
  kept as extra_fields["apply_url"] so users have somewhere to click.

parse_search() only reads an HTML string, so tests can feed it a saved file.
scrape_site() is the part that fetches.
"""

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from scraper.academicworks import block_text, clean, parse_amount

# Links that start an application (the SSO login, or the site's own apply and
# student-login pages). Preferred over other links in the description.
APPLY_LINK = re.compile(r"startSSO|/Applications/Apply|ScholarX_Apply|ScholarX_StudentLanding", re.I)


def slug(name):
    """A URL fragment from a name: "Sample: Band Award" -> "sample-band-award"."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def web_link(a, page_url):
    """The link's absolute URL, or None if it isn't a web link (mailto:, or a
    broken href like " scholarships webpage" that some items have)."""
    href = (a.get("href") or "").strip()
    if not href.startswith(("http://", "https://", "/")):
        return None
    return urljoin(page_url, href)


def apply_url(item, page_url):
    """Where a user can go for this scholarship, in order of preference:
    the link on the name, then an apply/login link, then any other web link."""
    title_link = item.select_one("h3 a")
    if title_link is not None and web_link(title_link, page_url):
        return web_link(title_link, page_url)
    body = item.select_one("div.ng-force-wrap")
    links = [url for a in (body.find_all("a") if body else []) if (url := web_link(a, page_url))]
    for url in links:
        if APPLY_LINK.search(url):
            return url
    return links[0] if links else None


def description_text(div):
    """The description as readable text. Each label-table row becomes one line,
    "AMOUNT: $1,000 per semester", even when the cells wrap their text in <p>;
    a value that is a list continues on the lines below its label."""
    for tr in div.find_all("tr"):
        cells = [block_text(cell) for cell in tr.find_all(["td", "th"])]
        line = BeautifulSoup("", "html.parser").new_tag("p")
        line.string = " ".join(text for text in cells if text)
        tr.replace_with(line)
    return block_text(div) or None


def label_value(div, label):
    """The value cell next to a "LABEL:" cell in a description's table, or None."""
    for cell in div.find_all("td"):
        if clean(cell.get_text()).upper() == f"{label}:":
            value = cell.find_next_sibling("td")
            return clean(value.get_text(" ")) if value else None
    return None


def parse_search(html, page_url):
    """Read the search page into a list of scholarship dicts, in page order."""
    soup = BeautifulSoup(html, "html.parser")
    scholarships, used = [], {}
    for item in soup.select("ul.ng-scholarship-search-results > li.result"):
        for label in item.select("span.sr-only"):
            label.decompose()  # "(opens in a new tab)", for screen readers only
        title = item.find("h3")
        name = clean(title.get_text()) if title else ""
        if not name:
            continue
        # No per-scholarship page exists, so the key is the search page plus a
        # fragment from the name; a repeated name gets -2, -3, ...
        base = slug(name)
        used[base] = used.get(base, 0) + 1
        fragment = base if used[base] == 1 else f"{base}-{used[base]}"

        link = apply_url(item, page_url)
        div = item.select_one("div.ng-force-wrap")
        amount_text = label_value(div, "AMOUNT") if div else None
        scholarships.append(
            {
                "name": name,
                "url": f"{page_url}#{fragment}",
                "section": "main",
                "amount": parse_amount(amount_text),
                "amount_text": amount_text,
                "deadline": None,  # never a separate field on these sites
                "deadline_text": None,
                "description": description_text(div) if div else None,
                "summary": None,
                "listing_status": None,  # the public search shows no open/ended status
                "listing_status_text": None,
                "extra_fields": {"apply_url": link} if link else {},
                "detail_fetched": True,  # the search page already holds the full text
            }
        )
    return scholarships


def scrape_site(fetcher, start_url, limit=None):
    """Fetch the search page once and parse it. Same signature as the
    AcademicWorks adapter. Returns [] if the page can't be fetched."""
    html = fetcher.get(start_url)
    if html is None:
        return []
    scholarships = parse_search(html, start_url)
    return scholarships[:limit] if limit is not None else scholarships
