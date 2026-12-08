# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Pathfund ranks scholarships by how well they fit a student's plain-English profile. It uses embeddings and does not rely on keyword overlap. Done so far: command-line semantic search (1), eligibility filtering / hybrid search (2), and storage in PostgreSQL with pgvector (3). Still to come: a FastAPI search endpoint, scraping and deduplicating real listings, and a web frontend. The README milestone table is the source of truth for status.

## Product focus

Pathfund is for Texas college students: community college, undergraduate (four-year) and graduate. High school scholarships are out of scope for now. Prioritize local scholarships (city, county and school level), then statewide and national ones. Keep this in mind when designing data fields, filters, scrapers and ranking.

Hybrid search here means filtering scholarships on structured eligibility fields (location, school, level and so on) and then ranking the ones that pass by semantic similarity plus a small local boost.

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python load_scholarships.py                                 # (re)load JSON into Postgres; rerun after editing data/scholarships.json
python search.py                                            # default student (data/students/houston_cs.json), its "about" text
python search.py "first gen CS student who works retail"    # your text, default student's eligibility fields
python search.py --student data/students/dallas_nursing.json --top 8 --show-excluded
```

The first run downloads the `BAAI/bge-small-en-v1.5` embedding model (about 70 MB) through fastembed. The model runs locally on CPU and needs no API key. Postgres (local, database `pathfund`, `vector` extension) is required; the connection string comes from `DATABASE_URL`, default `dbname=pathfund`. There are no tests, linter, or build step yet.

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
