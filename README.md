# Pathfund

[![tests](https://github.com/lawsonwallang/pathfund/actions/workflows/tests.yml/badge.svg)](https://github.com/lawsonwallang/pathfund/actions/workflows/tests.yml)

Semantic scholarship matching. Describe yourself in plain English and Pathfund ranks scholarships by how well they actually fit you, not just by keyword overlap.

## Status

Milestone 3 of 6: hybrid search stored in PostgreSQL + pgvector.

| Milestone | What | Status |
|---|---|---|
| 1 | Embeddings + cosine similarity search in Python | Done |
| 2 | Eligibility filtering (hybrid search) | Done |
| 3 | Store embeddings in PostgreSQL with pgvector | Done |
| 4 | Scrape real scholarship listings + deduplicate | Next |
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

Note: `data/scholarships.json` is placeholder sample data. Real listings come in milestone 4.

## Scraping (in progress)

`python scrape.py sjcd` scrapes one source from `data/sources.json`. Right now only AcademicWorks sites are supported. The scraper checks robots.txt, waits between requests, identifies itself as `PathfundBot` with a link to this repo, and caches pages locally. Scraped data stays on your machine; see [data/README.md](data/README.md). Run the tests with `pytest`.
