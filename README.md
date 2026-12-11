# Pathfund

[![tests](https://github.com/lawsonwallang/pathfund/actions/workflows/tests.yml/badge.svg)](https://github.com/lawsonwallang/pathfund/actions/workflows/tests.yml)

Semantic scholarship matching. Describe yourself in plain English and Pathfund ranks scholarships by how well they actually fit you, not just by keyword overlap.

## Status

Milestone 4 of 6 in progress: 5,185 real scholarships scraped from 9 Texas universities and the Thurgood Marshall College Fund (2,608 marked open; the 2,165 from UT Austin, UHD and Texas Southern have no status on their sites).

Extraction accuracy: 93.3% across 13 fields on a 15-record hand-labeled holdout (95.8% on the tuning set), gemini-3.5-flash-lite, prompt v3.

| Milestone | What | Status |
|---|---|---|
| 1 | Embeddings + cosine similarity search in Python | Done |
| 2 | Eligibility filtering (hybrid search) | Done |
| 3 | Store embeddings in PostgreSQL with pgvector | Done |
| 4 | Scrape real scholarship listings + deduplicate | In progress |
| 5 | FastAPI endpoint for search | |
| 6 | Simple web frontend | |

## Run it

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python load_scholarships.py                         # embed scholarships once and store them in Postgres
python search.py                                    # default sample student (Houston, CS)
python search.py "first gen CS student who works retail and builds side projects"
python search.py --student data/students/dallas_nursing.json --show-excluded
```

Student profiles live in `data/students/`. Scholarships the student isn't eligible for are filtered out first; the rest are ranked by meaning, with a small boost for local (school, city, county, state) awards.

The first run downloads a small embedding model (about 70 MB).

You need PostgreSQL running locally with a database called `pathfund` and the [pgvector](https://github.com/pgvector/pgvector) extension enabled. To use a different database, set `DATABASE_URL` (for example `postgresql://user@host/dbname`). Rerun `load_scholarships.py` after editing `data/scholarships.json`.

## How it works

Each scholarship is converted into an embedding, a list of numbers that represents its meaning. Your profile gets embedded the same way. Scholarships are ranked by cosine similarity between the two vectors, so "I work at CVS" can match a scholarship for "students with part time jobs" even with no shared keywords.

Scholarship embeddings are computed once and stored in Postgres. At search time only your profile is embedded, and a single SQL query filters by eligibility and ranks by similarity.

Note: `data/scholarships.json` is placeholder sample data. Real scraped listings are being added in milestone 4 (see Scraping below).

## Scraping (in progress)

So far it has collected 5,137 scholarships from the University of Houston Foundation, Prairie View A&M, Texas State, UTSA, Sam Houston State, Texas Woman's University, UT Austin, UH-Downtown, Texas Southern and the Thurgood Marshall College Fund (national, for HBCU students), using four adapters: one for every school on the AcademicWorks platform, one for Scholarship Manager (NG Web Solutions) sites, one for TMCF, and one for plain school pages, where an LLM splits each page into individual scholarships.

`python scrape.py uhf` scrapes one source from `data/sources.json`. Right now AcademicWorks sites, Scholarship Manager sites, TMCF and plain school pages are supported (plain pages need `GEMINI_API_KEY` for the split). The scraper checks robots.txt, waits between requests, identifies itself as `PathfundBot` with a link to this repo, and caches pages locally. Scraped data stays on your machine; see [data/README.md](data/README.md). Run the tests with `pytest`.

`python extract.py` uses an LLM (Gemini's free tier for now) to read a 20-record sample and pull out structured eligibility fields: level, majors, GPA, location, requirements, amount, essay, and who the award is for. Every answer is validated and flagged if anything looks wrong, and cached so reruns are free. The model is swappable through `extract_config.json`.