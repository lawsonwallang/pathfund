# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Pathfund ranks scholarships by how well they fit a student's plain-English profile. It uses embeddings and does not rely on keyword overlap. Done so far: command-line semantic search (1), eligibility filtering / hybrid search (2), and storage in PostgreSQL with pgvector (3). In progress: scraping and deduplicating real listings (4). Still to come: a FastAPI search endpoint and a web frontend. The README milestone table is the source of truth for status.

## Product focus

Pathfund is for current Texas college students (already enrolled in community college, a four-year university, or graduate school). Awards for high school seniors, incoming freshmen, or faculty/staff are out of scope and should be filtered in the validation slice. Prioritize local scholarships (city, county and school level), then statewide and national ones. Keep this in mind when designing data fields, filters, scrapers and ranking.

Hybrid search here means filtering scholarships on structured eligibility fields (location, school, level and so on) and then ranking the ones that pass by semantic similarity plus a small local boost.

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python load_scholarships.py                                 # (re)load JSON into Postgres; rerun after editing data/scholarships.json
python search.py                                            # default student (data/students/houston_cs.json), its "about" text
python search.py "first gen CS student who works retail"    # your text, default student's eligibility fields
python search.py --student data/students/dallas_nursing.json --top 8 --show-excluded
python scrape.py uhf [--limit 5]                            # scrape one source from data/sources.json -> data/scraped/uhf.json
python extract.py [--model gemini-3.5-flash-lite] [--limit 1]  # LLM-extract the 20-record sample (needs GEMINI_API_KEY in .env)
python score.py gemini-3.5-flash-lite.v1 gemini-3.5-flash-lite.v2  # accuracy vs hand labels, per field + head-to-head
python extract.py --sample holdout_15                       # holdout: refuses to run until its labels have no "TODO"
python extract.py --all --dry-run                           # full run plan: per-source counts and estimated days, no API calls
python extract.py --all                                     # full run: one daily budget per day; rerun daily to continue
python extract.py --batch 5 --model gemini-3.5-flash-lite   # 5 records per request (also with --all / --sample)
pytest                                                      # all tests (no network)
pytest tests/test_academicworks.py::test_parse_amount       # one test
```

The first run downloads the `BAAI/bge-small-en-v1.5` embedding model (about 70 MB) through fastembed. The model runs locally on CPU and needs no API key. Postgres (local, database `pathfund`, `vector` extension) is required; the connection string comes from `DATABASE_URL`, default `dbname=pathfund`. Tests use pytest; there is no linter or build step. CI (`.github/workflows/tests.yml`) runs `pytest` on every push and PR with Python 3.14. Tests must stay offline, with no Postgres and no `.env`: `tests/conftest.py` blocks network connections in every test, so use saved fixtures or `FakeFetcher`.

## Architecture

- `schema.sql`: the `scholarships` table (JSON fields as columns, list fields as `text[]`, `requirements` as `jsonb`, `embedding vector(384)`). No vector index on purpose: exact scan is instant at this size, and an approximate index combined with a `WHERE` filter can return fewer rows.
- `load_scholarships.py`: runs `schema.sql`, embeds every scholarship once, then `TRUNCATE` + insert in one transaction so the table mirrors the JSON. It reuses `scholarship_to_text`, `embed` and `to_vector_literal` from `search.py`. Vectors go to Postgres as text cast with `::vector` (no `pgvector` Python package).
- `search.py`: embeds only the profile, then runs SQL. `CHECKED_SQL` (a CTE shared by `RANKED_SQL` and `ELIGIBILITY_SQL`) computes for each row:
  - `reason` (NULL = eligible). Rules for a blank student field differ on purpose:
    - level, major, school, GPA, state, county, city: a blank field never excludes (discovery tool; better to show than wrongly hide).
    - `requirements` keys (gender, first_gen, ...): a blank field keeps the award but adds a "check eligibility: requires X" note. A filled-in value that doesn't match excludes it.
  - `notes` (requirements the student left blank) and `locality` (school > city > county > state > national).
- Ranking: `1 - (embedding <=> query)` (cosine similarity) + a boost from `LOCAL_BOOST`. The boost applies only if the student filled in that same field, so it's only given when the match is actually confirmed. Ties break on `id`.
- The SQL is commented rule by rule in plain English; keep it that way when changing it.
- `embed()` L2-normalizes vectors. Keep stored vectors normalized.
- Changing `scholarship_to_text` or `MODEL_NAME` changes every embedding: rerun `load_scholarships.py`. Changing a column in `schema.sql` needs `DROP TABLE scholarships;` first, because the schema uses `CREATE TABLE IF NOT EXISTS`.

### Scraper (milestone 4, in slices; slice 1 = foundation + AcademicWorks)

- `scraper/fetcher.py`: `Fetcher.get(url)` returns HTML or `None`. It reads the cache in `data/raw/<host>/` first; a cached page means no request and no wait. On a cache miss it checks robots.txt (once per host per run; 401, 403 or a network error means stay out), waits at least 3s or the site's `Crawl-delay` between requests, and sends `USER_AGENT` (the `+https://github.com/...` repo link, no email). Error pages are never cached. Don't weaken any of this.
- `scraper/academicworks.py`: one adapter for every `*.academicworks.com` site. The `parse_*` functions take HTML strings only, so they're testable offline. `scrape_site(fetcher, start_url, limit)` follows `a[rel=next]`. On the last page that link still exists but is marked `disabled` / `aria-disabled="true"`. Besides the main listing it walks `/opportunities/flexible` and `/opportunities/external` (`EXTRA_SECTIONS`). It finds them by URL, not by page title, because titles vary by site. Every record gets `section` = `main` / `flexible` / `external`, and a URL seen in an earlier section is skipped, so main wins. Nothing is filtered out here: faculty/staff grants, high-school awards and national duplicates are left for the validation slice. Listing data is kept when an opportunity page is skipped. `--limit` counts across sections, main first. `parse_amount` returns a number only for a single non-zero dollar figure; the raw text is always kept in `amount_text`.
- `scraper/ngwebsolutions.py`: Scholarship Manager (`*.scholarships.ngwebsolutions.com`, e.g. utexas, uhd). The public `/Scholarships/Search` page lists every scholarship at once (`li.result`: name in `h3`, description in `div.ng-force-wrap`), so `scrape_site` makes one request. There are no public detail pages, deadlines or open/ended status, so `deadline`/`listing_status` are `None` and `url` is the search page plus `#<name-slug>` (`-2`, `-3` for repeated names). `amount_text` comes only from an `AMOUNT:` cell in a description's label table (UHD writes these); label rows become one line each (`TYPE: Merit`). The item's best link (name link, then an SSO/apply/login link, then any other web link; never `mailto:`) goes in `extra_fields["apply_url"]` and is never followed, because applying needs a login. Records have the same keys as AcademicWorks records.
- `scraper/tmcf.py`: the Thurgood Marshall College Fund (WordPress + Beaver Builder; national). The listing is one page of cards (`div.fl-post-grid-post h3.fl-post-grid-title a`); the FAQ accordion on the same page is ignored. Each detail page's content is in `div#primary`: name in `h1`, then `h4` section headings each followed by a rich-text module (kept as lines in `description`). `deadline_text` is the "Application Dates:" section, and `deadline` is the date after "closes". There is no amount field, so `amount` stays `None` (amounts are only in the prose). Status: a listed scholarship is `open` (it's on the Open Scholarships page) unless its closing date is before today, then `ended`; `scrape_site` takes `today` for tests. The apply button (portal login) goes in `extra_fields["apply_url"]` and is never followed.
- `scraper/pages.py` (platform `pages`, e.g. `tsu`): plain school pages with no scholarship markup. The source lists its URLs in `pages`. `main_lines` takes `main` (minus header/nav/aside/form) as one line per paragraph, list item or heading, each with its web links. An LLM splits each page (one cached call per page): it returns `name` + `start_line`/`end_line` per scholarship, and `apply_split` cuts those lines out of the page, so a description is always the page's own text, never the model's. Flag, never fix: bad ranges, overlaps, a name not in its lines, and uncovered lines are printed; usable records are kept. `url` is the page + `#<name-slug>`; amount/deadline/status are `None`; the first link in a scholarship's own lines is `extra_fields["apply_url"]`. Stale or duplicate entries are left for validation and dedupe.
- `scraper/split_prompt.py`: `SPLIT_PROMPT`, `SPLIT_SCHEMA`, `SPLIT_PROMPT_VERSION` (bump on any change) and `SPLIT_MODEL` (gemini-3.5-flash-lite, not the config default with only 20 requests/day). Kept apart from `extraction/base.py`. Split answers share `data/llm_cache/` but their keys include the split version and schema, so they never collide with extraction.
- `scrape.py <id>`: looks up `data/sources.json`, picks the adapter by `platform` (`ADAPTERS` dict), and writes `data/scraped/<id>.json`. For `pages` sources it builds the splitter with `load_extractor(SPLIT_MODEL or --model, prompt=SPLIT_PROMPT, schema=SPLIT_SCHEMA)`.
- Tests in `tests/` use hand-written fixtures in AcademicWorks markup with made-up `Sample:` content, plus a `FakeFetcher`. Never commit real scraped HTML or text as fixtures.
- Scraped data is real and separate: `data/raw/` and `data/scraped/` are git-ignored and stay local. `data/README.md` explains how to regenerate them. `data/scholarships.json` stays sample data until a later slice loads real data into Postgres.
- Planned slices: accuracy check against hand labels, validation/filtering, dedupe, then loading into Postgres.

### LLM extraction (milestone 4, slice 2)

- `extraction/base.py`: `SCHEMA` (fixed JSON Schema, every field nullable: null = "not stated"), allowed `LEVELS`/`AUDIENCES` (`audience` is a list, because one award can be open to current students *and* incoming freshmen), `PROMPT`, `record_text(record)`, and the `Extractor` shape (`name` + `extract(text) -> raw JSON str`). Bump `PROMPT_VERSION` whenever `PROMPT` or `SCHEMA` changes.
- `extraction/__init__.py`: `PROVIDERS` registry plus `load_extractor(model=None)`. It reads `extract_config.json`: provider, default model, `rpm_safety` (0.8) and a `models` table of the free-tier limits per model (`rpm`, `rpd`, `max_retries`). The throttle is `rpm × rpm_safety`. On the 20-RPD models `max_retries` is 1, because failed requests also count against the daily quota. A model not in the table is refused. A new provider means one class plus one dict entry.
- `extraction/gemini.py`: `google-genai` SDK, temperature 0, `response_json_schema=SCHEMA`. It throttles to `requests_per_minute`, retries 429/500/503 and network errors (`NETWORK_ERRORS`: both `httpx` and `httpx2` classes, because the SDK raises `httpx2` errors that aren't `httpx` subclasses; using Google's `retryDelay` if given, else 15/30/60s, up to `max_retries` from the config), and stops the run on a per-day quota. The key comes from `.env` through python-dotenv only when no client is injected; tests always inject a fake. `prompt`/`schema` are optional constructor arguments (default: the eligibility `PROMPT`/`SCHEMA`), and `load_extractor(model, **overrides)` passes them through; a test pins the default request so extraction can't change by accident.
- `extraction/cache.py`: `data/llm_cache/<sha256>.json`, keyed by text + extractor name + prompt version + schema. Failures are never cached.
- `extraction/validate.py`: flag, never fix. It returns the parsed answer unchanged plus a list of flags (keys, types, allowed values, two-letter state, GPA 0–5, amount > 0, and the hallucination check: `amount`/`min_gpa` must appear as a number in the text).
- `extract.py [--sample NAME] [--model NAME] [--limit N]`: named samples in `SAMPLES`: `sample_20` (the prompt was tuned on it) and `holdout_15` (15 different records). Each is frozen in `data/eval/samples/<sample>.json` (the exact input records, git-ignored because it is scraped text) and read by `load_sample`; nothing is re-drawn from `data/scraped/`, so removing or re-scraping a source can't change a sample. Some frozen records come from sources since dropped (sjcd); keep them, or the labels and past scores stop matching. Results go to `data/extracted/<sample>.<model>.<PROMPT_VERSION>.json` (one file per sample, model and prompt version, so old runs stay comparable), labels to `data/labels/<sample>_labels.json` (all `"TODO"`, never overwritten). A holdout refuses to run while its labels contain `"TODO"`; the check happens before the extractor is built, so the API key is never read. Don't tune the prompt on holdout mistakes, or it stops being a holdout. `data/llm_cache/`, `data/extracted/`, `data/labels/`, `data/eval/samples/` and `data/eval/*.full.txt` are git-ignored; `data/eval/*.scores.txt` (score tables only, no scraped text) can be committed.
- `extract.py --all [--dry-run] [--model] [--limit]`: the full run, separate from the eval samples (it never reads or writes `eval/`, `labels/` or `sample_*`/`holdout_*` files). `all_records()` reads `data/scraped/<id>.json` for sources in `sources.json`, `HOUSTON_FIRST` (uhf, uhd, tsu, pvamu, tmcf) first, and skips `listing_status == "ended"` and blank descriptions. It uses `ALL_MODEL` (gemini-3.5-flash-lite) unless `--model` is given. Daily budget = `rpd × rpd_safety` (0.9 in `extract_config.json`; 450 for flash-lite), counting retries. `run_extraction(..., budget=)` stops before a record whose `max_attempts` might not fit; without `budget` it behaves as for the samples. `UsageLedger` (`data/extracted/usage.json`) keeps requests per Pacific day, so a second run the same day only gets the rest. Calls outside `--all` aren't counted; the margin covers them. Each rerun skips cached records at no cost and retries failures (never cached). Output: `data/extracted/all.<model>.<PROMPT_VERSION>.json` (every record reached so far, with flags) plus a per-source summary and estimated days left. `--dry-run` builds no extractor, reads no `.env` and writes nothing.
- `extraction/batch.py` + `extract.py --batch N` (N ≥ 2; single mode is the default): N records per request. `BATCH_PROMPT` = a short wrapper + `PROMPT` unchanged; bump `BATCH_PROMPT_VERSION` on any wrapper/schema change. Records are `R1`…`RN` inside a request and mapped back in code. `make_batches` (b2) never mixes sources; a source's leftover records form a smaller batch. `parse_batch` checks only the outer shape (array, exactly N items, IDs in order); each answer then goes through `validate()` as usual. A batch that fails (API error or mismatch) is never cached and its records fall back to `run_extraction` (single mode, single cache). Batch answers are cached per record under `v3+batch5.b2` (size included), so they never mix with single or other sizes. `--all` passes `reuse_single=True`: a record with no batch answer but a single-mode cached answer uses that (`mode: "single_cached"`) and isn't sent again, and the dry run counts it as cached. Sample runs never reuse (they measure batch answers). Output: `<sample>.<model>.v3.batch5-b2.json`, scored as run `<model>.v3.batch5-b2`. With `--all` the budget is checked before each batch and each fallback record; dry-run requests are ⌈records/N⌉ per source. `GeminiExtractor.extract(text, prompt=None, schema=None)` takes per-call overrides so batch and single calls share one throttle and counter. Results on sample_20, flash-lite: single 95.8%, batch5-b1 91.9%, batch5-b2 94.2% (still misses `schools` on 3 sjcd records). On holdout_15, batch5-b2 scored 89.7% vs 93.3% single (losses mostly in `audience`, plus missed `level`/`amount` and gender written as "Female Student"), so the full run uses single mode: run `--all` without `--batch`. The holdout has now been seen for batch mode, so it can't fairly judge a later batch prompt.
- `score.py [--sample NAME] <run>...`: a run is `<model>.<prompt version>`. It compares `<sample>.<run>.json` to the hand labels on 13 fields. Lists compare as lowercase sets with `[]` = null, text compares case-insensitively, numbers by value, booleans exactly. Every mistake is a `guess` (label null), a `miss` (model null) or `different`. `requirements.other` is free text, so it isn't scored, only shown side by side. Unanswered records are skipped, not counted wrong. With 2+ runs it adds a head-to-head on the shared records. It refuses labels that still contain `"TODO"`.

## Data

`data/scholarships.json` holds placeholder sample records. Every record must keep a `Sample:` name prefix and an `example.com` URL so nothing looks like a real listing; real school and place names go only in eligibility fields.

Each record has `id`, `name`, `description`, `eligibility` (free text, embedded and shown), `url`, plus structured fields where empty/`null` means no restriction:
- `level` (list of `community_college`, `undergraduate` = four-year, `graduate`; `load_scholarships.py` rejects anything else), `majors` (list), `schools` (list)
- `min_gpa` (number), `state` (two-letter code), `county`, `city`
- `requirements` (object): each key must equal the student field of the same name, e.g. `{"first_gen": true}`

Student profiles in `data/students/*.json` use the singular names (`level`, `major`, `school`, `gpa`, `state`, `county`, `city`), any `requirements` keys, and `about` (the text that gets embedded). Text compares case-insensitively.

## Working with me

I'm learning as I build this.

- Explain what you changed and why, in plain terms.
- Keep changes small and focused.
- Before any big edit (new files, refactors, schema or dependency changes), show me a plan and wait for my approval.
- Never run `git commit` or `git push`. I handle all commits myself.
