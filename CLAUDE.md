# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Pathfund ranks scholarships by how well they fit a student's plain-English profile. It uses embeddings and does not rely on keyword overlap. Milestone 1 is done: a command-line semantic search over sample data. The next milestone is eligibility filtering (hybrid search), which comes before pgvector storage in PostgreSQL. After those come a FastAPI search endpoint, scraping and deduplicating real listings, and a web frontend.

## Product focus

Pathfund is for Texas students. Prioritize local scholarships (city, county and school level), then statewide and national ones. Keep this in mind when designing data fields, filters, scrapers and ranking.

Hybrid search here means filtering scholarships on eligibility (location, school, level and so on) and then ranking the ones that pass by semantic similarity. Today `eligibility` is a single free-text string with no structured fields, so filtering will need new fields in the data.

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python search.py "first gen CS student who works retail"   # without args, uses a built-in default profile
```

The first run downloads the `BAAI/bge-small-en-v1.5` embedding model (about 70 MB) through fastembed. The model runs locally on CPU and needs no API key. There are no tests, linter, or build step yet.

## Architecture

All logic lives in `search.py`. The pipeline is: load JSON → `scholarship_to_text` (joins name, description, and eligibility into one string) → `embed` → dot product → top-k.

- `embed()` L2-normalizes the vectors, so the dot product in `search()` equals cosine similarity. Keep vectors normalized if you change the storage or scoring code. This matters for the pgvector move.
- `search()` currently re-embeds every scholarship on each query. The pgvector milestone is meant to replace this with precomputed embeddings.
- Changing `scholarship_to_text` or `MODEL_NAME` changes every embedding. Any stored vectors would then need to be regenerated.

## Data

`data/scholarships.json` holds placeholder sample records (names start with "Sample:" and URLs point to example.com). Each record has the fields `id`, `name`, `description`, `eligibility`, and `url`. `scholarship_to_text` requires `name`, `description`, and `eligibility`.

## Working with me

I'm learning as I build this.

- Explain what you changed and why, in plain terms.
- Keep changes small and focused.
- Before any big edit (new files, refactors, schema or dependency changes), show me a plan and wait for my approval.
- Never run `git commit` or `git push`. I handle all commits myself.
