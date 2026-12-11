# data/

| Path | What | In git? |
|---|---|---|
| `scholarships.json` | Placeholder sample scholarships used by `search.py` (names start with `Sample:`) | yes |
| `students/` | Sample student profiles for `search.py` | yes |
| `sources.json` | Seed list of real scholarship sites to scrape: `id`, `name`, `url`, `platform` (`academicworks`, `ngwebsolutions`, `tmcf` or `generic`), `region` | yes |
| `raw/` | Cached HTML pages, one folder per website | **no** (local only) |
| `scraped/` | Scraper output, one JSON file per source | **no** (local only) |
| `llm_cache/` | Raw LLM answers, one file per question (keyed by a hash of text + model + prompt version) | **no** (local only) |
| `extracted/` | `extract.py` output, one file per model: the model's eligibility fields + validation flags | **no** (local only) |
| `labels/` | Hand labels for measuring extraction accuracy (`"TODO"` = not labeled yet, `null` = not stated) | **no** (local only) |
| `eval/samples/` | The frozen eval samples: the exact input records `extract.py` reads | **no** (local only) |
| `eval/*.full.txt` | Full score reports, including the scraped text of every disagreement | **no** (local only) |
| `eval/*.scores.txt` | Score tables only (per-field accuracy, no scraped text) | yes |

Scraped content stays on your machine. Only code and the seed list go in the repo.

## Regenerating scraped data

```bash
python scrape.py uhf            # writes data/scraped/uhf.json
python scrape.py uhf --limit 5  # just the first 5 scholarships, for a quick try
```

`uhf` is an `id` from `sources.json`. Only `academicworks`, `ngwebsolutions` and `tmcf` sources can be scraped so far; `generic` ones are listed for later.

The first run downloads every page politely (it checks robots.txt and waits 3 seconds between requests), so a site with about 75 scholarships takes about 4 minutes. Every page is saved in `raw/`, so later runs take seconds and make no requests. To force a fresh download of a site, delete its folder, for example `raw/uhf.academicworks.com/`.

## Extracting eligibility fields

```bash
python extract.py            # the fixed 20-record sample -> extracted/sample_20.<model>.<prompt version>.json
python extract.py --limit 1  # just the first record, for a quick check
python extract.py --model gemini-3.5-flash-lite   # same sample, another model
python extract.py --sample holdout_15             # 15 other records for honest measurement
```

It needs `GEMINI_API_KEY=...` in `.env` at the project root (a free key from Google AI Studio). `extract_config.json` holds the default model plus a limits table (requests per minute and per day, and retries) with one row per model; requests are spaced to 80% of the per-minute limit. Each model and prompt version writes its own `extracted/sample_20.<model>.<prompt version>.json`, e.g. `sample_20.gemini-3.5-flash-lite.v2.json`. Answers are cached in `llm_cache/`, so a rerun makes no API calls; delete that folder to ask again. The first run also writes `labels/sample_20_labels.json` with every field set to `"TODO"` for hand labeling. It is never overwritten, so delete it yourself if you want a blank one.

Both samples are frozen in `eval/samples/<sample>.json`, and `extract.py` reads only those files. They can't be regenerated from `scraped/` (some records come from San Jacinto College, a source since removed), so keep them; if one is missing, `extract.py` stops instead of drawing a new sample.

`holdout_15` is 15 records not in `sample_20`. Its first run only writes `labels/holdout_15_labels.json`; the model won't run on it until every `"TODO"` is replaced. Score it with `python score.py --sample holdout_15 <run>`.

Once the labels are filled in, `python score.py <model>.<version> [...]` (e.g. `gemini-3.5-flash-lite.v1 gemini-3.5-flash-lite.v2`) prints accuracy per field, overall accuracy, and every disagreement with its source text.
