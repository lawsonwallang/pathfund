"""Scrape one scholarship source from data/sources.json.

    python scrape.py uhf            # whole site
    python scrape.py uhf --limit 5  # just the first 5 scholarships

Results go to data/scraped/<id>.json (local only, git-ignored). Raw pages are
cached in data/raw/, so running it again is fast and makes no requests.
"""

import argparse
import json
from datetime import date, datetime, timezone
from pathlib import Path

from scraper import academicworks, ngwebsolutions, pages, tmcf
from scraper.fetcher import Fetcher

DATA_DIR = Path(__file__).parent / "data"
SOURCES_PATH = DATA_DIR / "sources.json"
SCRAPED_DIR = DATA_DIR / "scraped"

ADAPTERS = {
    "academicworks": academicworks.scrape_site,
    "ngwebsolutions": ngwebsolutions.scrape_site,  # Scholarship Manager
    "tmcf": tmcf.scrape_site,  # Thurgood Marshall College Fund
}


def main():
    parser = argparse.ArgumentParser(description="Scrape one scholarship source.")
    parser.add_argument("source_id", help="an id from data/sources.json, e.g. uhf")
    parser.add_argument("--limit", type=int, help="only the first N scholarships")
    parser.add_argument(
        "--model",
        help="for 'pages' sources: the model that splits each page (default: gemini-3.5-flash-lite)",
    )
    args = parser.parse_args()

    sources = {s["id"]: s for s in json.loads(SOURCES_PATH.read_text())}
    source = sources.get(args.source_id)
    if source is None:
        raise SystemExit(f"Unknown source '{args.source_id}'. Known: {', '.join(sources)}")
    adapter = ADAPTERS.get(source["platform"])
    if adapter is None and source["platform"] != "pages":
        raise SystemExit(f"No adapter yet for platform '{source['platform']}' ({source['id']})")

    print(f"Scraping {source['name']} ...")
    fetcher = Fetcher()
    if source["platform"] == "pages":
        # Plain pages: an LLM splits each page into scholarships (one cached call per page).
        from extraction import load_extractor
        from extraction.cache import Cache
        from scraper.split_prompt import SPLIT_MODEL, SPLIT_PROMPT, SPLIT_SCHEMA

        splitter = load_extractor(args.model or SPLIT_MODEL, prompt=SPLIT_PROMPT, schema=SPLIT_SCHEMA)
        scholarships = pages.scrape_source(fetcher, source, splitter, Cache(), limit=args.limit)
    else:
        scholarships = adapter(fetcher, source["url"], limit=args.limit)

    SCRAPED_DIR.mkdir(parents=True, exist_ok=True)
    out_path = SCRAPED_DIR / f"{source['id']}.json"
    out_path.write_text(
        json.dumps(
            {
                "source": source,
                "scraped_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "scholarships": scholarships,
            },
            indent=2,
            ensure_ascii=False,
        )
    )

    today = date.today().isoformat()
    with_deadline = [s for s in scholarships if s["deadline"]]
    by_section = {}
    for s in scholarships:
        by_section[s["section"]] = by_section.get(s["section"], 0) + 1
    print(f"\n{source['id']}: {len(scholarships)} scholarships")
    print(f"  by section:       {', '.join(f'{k} {v}' for k, v in by_section.items()) or 'none'}")
    print(f"  with an amount:   {sum(1 for s in scholarships if s['amount'] is not None)}")
    print(f"  with a deadline:  {len(with_deadline)}")
    print(f"  deadline passed:  {sum(1 for s in with_deadline if s['deadline'] < today)} (before {today})")
    print(f"  pages skipped:    {sum(1 for s in scholarships if not s['detail_fetched'])}")
    print(f"  network requests: {fetcher.network_requests} (the rest came from data/raw/)")
    print(f"Saved {out_path}")


if __name__ == "__main__":
    main()
