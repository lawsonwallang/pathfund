"""Adapter for schools without a scholarship platform: plain web pages that
list scholarships in free-form text (e.g. Texas Southern University).

A page has no per-scholarship markup, so:
1. main_lines() takes the page's main content as numbered lines, each with
   the web links it contains (site header, breadcrumbs, sidebars dropped).
2. An LLM splits the page: for each scholarship it returns the name and the
   first and last line numbers (prompt in scraper/split_prompt.py). One cached
   call per page.
3. apply_split() cuts those lines out of the page itself, so a description is
   always the page's own text, word for word; the model never rewrites it.
   Problems are flagged, never fixed.

Records have the same keys as the other adapters. These pages have no amount,
deadline or status fields, so those stay None; extraction reads the text.
"""

import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from extraction.base import DailyQuotaExceeded, ExtractionFailed
from extraction.cache import cache_key
from scraper.academicworks import clean
from scraper.split_prompt import SPLIT_PROMPT_VERSION, SPLIT_SCHEMA

# Inside the main content, these are navigation, not scholarship text.
NOT_CONTENT = "header, nav, aside, footer, script, style, noscript, form, label, input, select, iframe"
BLOCKS = [
    "p",
    "li",
    "div",
    "ol",
    "ul",
    "section",
    "article",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "tr",
    "dt",
    "dd",
    "blockquote",
    "button",
    "table",
]
LINK_MARK = "\x00{}\x00"  # stands in for a link inside the text, removed before anyone sees it


def slug(name):
    """A URL fragment from a name: "Sample: Band Award" -> "sample-band-award"."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def main_lines(html, page_url):
    """The page's main content as a list of {"text", "links"}, one per line."""
    soup = BeautifulSoup(html, "html.parser")
    main = soup.select_one("main") or soup.select_one("#content") or soup.select_one("article") or soup.body
    if main is None:
        return []
    for element in main.select(NOT_CONTENT):
        element.decompose()

    # Replace each web link with a numbered marker after its text, so after
    # splitting into lines we know which line each link sits on.
    links = []
    for a in main.find_all("a"):
        href = (a.get("href") or "").strip()
        if href.startswith(("http://", "https://", "/")):
            links.append(urljoin(page_url, href))
            a.append(LINK_MARK.format(len(links) - 1))
    # Newlines inside the HTML source are just wrapping, not line breaks: turn
    # them into spaces first, so a paragraph stays one line.
    for text in main.find_all(string=True):
        if "\n" in text:
            text.replace_with(re.sub(r"\s+", " ", str(text)))
    for br in main.find_all("br"):
        br.replace_with("\n")
    for block in main.find_all(BLOCKS):
        block.insert(0, "\n")
        block.append("\n")

    lines = []
    for raw in main.get_text().split("\n"):
        found = [links[int(n)] for n in re.findall(r"\x00(\d+)\x00", raw)]
        text = clean(re.sub(r"\x00\d+\x00", "", raw))
        if text:
            lines.append({"text": text, "links": list(dict.fromkeys(found))})
        elif found and lines:
            lines[-1]["links"] += [u for u in found if u not in lines[-1]["links"]]
    return lines


def numbered(lines):
    """The text the splitter reads: "1: first line", "2: second line", ..."""
    return "\n".join(f"{i}: {line['text']}" for i, line in enumerate(lines, 1))


def apply_split(lines, raw, page_url):
    """Turn the splitter's answer into records. Returns (records, flags).
    Flags describe problems; records are still made for every usable range."""
    try:
        answer = json.loads(raw)
        items = answer["scholarships"]
        assert isinstance(items, list)
    except ValueError, KeyError, TypeError, AssertionError:
        return [], ['invalid_answer: not {"scholarships": [...]}']

    records, flags, used, covered = [], [], {}, {}
    for item in items:
        name = clean(str(item.get("name") or ""))
        start, end = item.get("start_line"), item.get("end_line")
        if not name or not isinstance(start, int) or not isinstance(end, int):
            flags.append(f"bad_item: {item!r}")
            continue
        if not 1 <= start <= end <= len(lines):
            flags.append(f"bad_range: {name!r} lines {start}-{end} (page has {len(lines)})")
            continue
        for n in range(start, end + 1):
            if n in covered:
                flags.append(f"overlap: line {n} is in {covered[n]!r} and {name!r}")
                break
        for n in range(start, end + 1):
            covered.setdefault(n, name)
        chunk = lines[start - 1 : end]
        text = "\n".join(line["text"] for line in chunk)
        if name.lower() not in text.lower():
            flags.append(f"name_not_in_text: {name!r} (lines {start}-{end})")
        link = next((u for line in chunk for u in line["links"]), None)

        base = slug(name)
        used[base] = used.get(base, 0) + 1
        fragment = base if used[base] == 1 else f"{base}-{used[base]}"
        records.append(
            {
                "name": name,
                "url": f"{page_url}#{fragment}",
                "section": "main",
                "amount": None,  # no amount field on a plain page; extraction reads the text
                "amount_text": None,
                "deadline": None,
                "deadline_text": None,
                "description": text,
                "summary": None,
                "listing_status": None,
                "listing_status_text": None,
                "extra_fields": {"apply_url": link} if link else {},
                "detail_fetched": True,
            }
        )
    uncovered = [n for n in range(1, len(lines) + 1) if n not in covered]
    if uncovered:
        flags.append(
            f"uncovered: {len(uncovered)} of {len(lines)} lines in no scholarship "
            f"(intros, general text): {compact(uncovered)}"
        )
    return records, flags


def compact(numbers):
    """[1, 2, 3, 7, 9, 10] -> "1-3, 7, 9-10"."""
    ranges, start = [], None
    for i, n in enumerate(numbers):
        if start is None:
            start = n
        if i + 1 == len(numbers) or numbers[i + 1] != n + 1:
            ranges.append(f"{start}" if start == n else f"{start}-{n}")
            start = None
    return ", ".join(ranges)


def split_page(lines, splitter, cache):
    """The splitter's raw answer for one page, from the cache when asked before.
    Only successful answers are cached."""
    text = numbered(lines)
    key = cache_key(splitter.name, text, SPLIT_PROMPT_VERSION, SPLIT_SCHEMA)
    raw = cache.get(key)
    if raw is None:
        raw = splitter.extract(text)
        cache.put(key, raw, splitter.name, prompt_version=SPLIT_PROMPT_VERSION)
    return raw


def scrape_source(fetcher, source, splitter, cache, limit=None, log=print):
    """Fetch each page in source["pages"], split it, and return all records."""
    scholarships = []
    for page_url in source["pages"]:
        if limit is not None and len(scholarships) >= limit:
            break
        html = fetcher.get(page_url)
        if html is None:
            log(f"  skipped (not fetched): {page_url}")
            continue
        lines = main_lines(html, page_url)
        try:
            raw = split_page(lines, splitter, cache)
        except ExtractionFailed as error:
            log(f"  split failed: {page_url}: {error}")
            continue
        except DailyQuotaExceeded:
            log("  daily quota used up: stopping; finished pages are cached")
            break
        records, flags = apply_split(lines, raw, page_url)
        log(f"  {page_url}: {len(records)} scholarships from {len(lines)} lines")
        for flag in flags:
            log(f"    flag: {flag}")
        scholarships.extend(records)
    return scholarships[:limit] if limit is not None else scholarships
