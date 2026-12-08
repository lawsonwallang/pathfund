# Pathfund

Semantic scholarship matching. Describe yourself in plain English and Pathfund ranks scholarships by how well they actually fit you, not just by keyword overlap.

## Status

Milestone 2 of 6: hybrid search (eligibility filters + semantic ranking) over sample data.

| Milestone | What | Status |
|---|---|---|
| 1 | Embeddings + cosine similarity search in Python | Done |
| 2 | Eligibility filtering (hybrid search) | Done |
| 3 | Store embeddings in PostgreSQL with pgvector | Next |
| 4 | FastAPI endpoint for search | |
| 5 | Scrape real scholarship listings + deduplicate | |
| 6 | Simple web frontend | |

## Run it

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python search.py                                    # default sample student (Houston, CS)
python search.py "first gen CS student who works retail and builds side projects"
python search.py --student data/students/dallas_nursing.json --show-excluded
```

Student profiles live in `data/students/`. Scholarships the student isn't eligible for are filtered out first; the rest are ranked by meaning, with a small boost for local (school, city, county, state) awards.

The first run downloads a small embedding model (about 70 MB).

## How it works

Each scholarship is converted into an embedding, a list of numbers that represents its meaning. Your profile gets embedded the same way. Scholarships are ranked by cosine similarity between the two vectors, so "I work at CVS" can match a scholarship for "students with part time jobs" even with no shared keywords.

Note: `data/scholarships.json` is placeholder sample data. Real listings come in milestone 4.
