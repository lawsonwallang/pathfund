# data/

| Path | What | In git? |
|---|---|---|
| `scholarships.json` | Placeholder sample scholarships used by `search.py` (names start with `Sample:`) | yes |
| `students/` | Sample student profiles for `search.py` | yes |
| `sources.json` | Seed list of real scholarship sites to scrape: `id`, `name`, `url`, `platform` (`academicworks` or `generic`), `region` | yes |
| `raw/` | Cached HTML pages, one folder per website | **no** (local only) |
| `scraped/` | Scraper output, one JSON file per source | **no** (local only) |

Scraped content stays on your machine. Only code and the seed list go in the repo.

## Regenerating scraped data

```bash
python scrape.py sjcd            # writes data/scraped/sjcd.json
python scrape.py sjcd --limit 5  # just the first 5 scholarships, for a quick try
```

`sjcd` is an `id` from `sources.json`. Only `academicworks` sources can be scraped so far.

The first run downloads every page politely (it checks robots.txt and waits 3 seconds between requests), so a site with about 170 scholarships takes about 10 minutes. Every page is saved in `raw/`, so later runs take seconds and make no requests. To force a fresh download of a site, delete its folder, for example `raw/sjcd.academicworks.com/`.
