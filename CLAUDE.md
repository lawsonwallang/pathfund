# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Pathfund ranks scholarships by how well they fit a student's plain-English profile. It uses embeddings and does not rely on keyword overlap. Milestone 1 is done: a command-line semantic search over sample data. The next milestone is eligibility filtering (hybrid search), which comes before pgvector storage in PostgreSQL. After those come a FastAPI search endpoint, scraping and deduplicating real listings, and a web frontend.

## Product focus

Pathfund is for Texas students. Prioritize local scholarships (city, county and school level), then statewide and national ones. Keep this in mind when designing data fields, filters, scrapers and ranking.

Hybrid search here means filtering scholarships on structured eligibility fields (location, school, level and so on) and then ranking the ones that pass by semantic similarity plus a small local boost.

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python search.py                                            # default student (data/students/houston_cs.json), its "about" text
python search.py "first gen CS student who works retail"    # your text, default student's eligibility fields
python search.py --student data/students/dallas_nursing.json --top 8 --show-excluded
```

The first run downloads the `BAAI/bge-small-en-v1.5` embedding model (about 70 MB) through fastembed. The model runs locally on CPU and needs no API key. There are no tests, linter, or build step yet.

## Architecture

All logic lives in `search.py`. The pipeline is: load scholarships + student → `check_eligibility` filter → `scholarship_to_text` (joins name, description, and eligibility text) → `embed` the survivors → dot product → add `LOCAL_BOOST` → top-k.

- `check_eligibility` returns `(reason, notes)`: a reason means excluded. Rules for a blank student field differ on purpose:
  - level, major, school, GPA, state, county, city: a blank field never excludes (discovery tool; better to show than wrongly hide).
  - `requirements` keys (gender, first_gen, ...): a blank field keeps the award but adds a "check eligibility: requires X" note. A filled-in value that doesn't match excludes it.
- `locality()` picks the most specific restriction (school > city > county > state > national). The boost applies only if the student filled in that same field, so it's only given when the match is actually confirmed.
- `embed()` L2-normalizes the vectors, so the dot product in `search()` equals cosine similarity. Keep vectors normalized if you change the storage or scoring code. This matters for the pgvector move.
- `search()` currently re-embeds every scholarship on each query. The pgvector milestone is meant to replace this with precomputed embeddings.
- Changing `scholarship_to_text` or `MODEL_NAME` changes every embedding. Any stored vectors would then need to be regenerated.

## Data

`data/scholarships.json` holds placeholder sample records. Every record must keep a `Sample:` name prefix and an `example.com` URL so nothing looks like a real listing; real school and place names go only in eligibility fields.

Each record has `id`, `name`, `description`, `eligibility` (free text, embedded and shown), `url`, plus structured fields where empty/`null` means no restriction:
- `level` (list of `high_school`, `undergraduate`, `graduate`), `majors` (list), `schools` (list)
- `min_gpa` (number), `state` (two-letter code), `county`, `city`
- `requirements` (object): each key must equal the student field of the same name, e.g. `{"first_gen": true}`

Student profiles in `data/students/*.json` use the singular names (`level`, `major`, `school`, `gpa`, `state`, `county`, `city`), any `requirements` keys, and `about` (the text that gets embedded). Text compares case-insensitively.

## Working with me

I'm learning as I build this.

- Explain what you changed and why, in plain terms.
- Keep changes small and focused.
- Before any big edit (new files, refactors, schema or dependency changes), show me a plan and wait for my approval.
- Never run `git commit` or `git push`. I handle all commits myself.
