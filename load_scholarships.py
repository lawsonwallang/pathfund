"""Load the placeholder sample data (data/scholarships.json) into the
sample_scholarships table, embedding each scholarship once. Real records are
loaded by load_clean.py into the scholarships table.

Run this whenever data/scholarships.json changes:
    python load_scholarships.py

The table is emptied and refilled in a single transaction, so it always mirrors
the JSON file, and if anything fails partway through the old data stays put.
"""

import json

import psycopg
from fastembed import TextEmbedding

from matching import DATABASE_URL, MODEL_NAME, embed, to_vector_literal
from migrate import migrate
from search import DATA_PATH, load_json

# Pathfund is for college students. "undergraduate" means a four-year school.
ALLOWED_LEVELS = {"community_college", "undergraduate", "graduate"}

INSERT_SQL = """
INSERT INTO sample_scholarships
    (id, name, description, eligibility, url,
     level, majors, min_gpa, state, county, city, schools, requirements, embedding)
VALUES
    (%(id)s, %(name)s, %(description)s, %(eligibility)s, %(url)s,
     %(level)s::text[], %(majors)s::text[], %(min_gpa)s::float8,
     %(state)s, %(county)s, %(city)s, %(schools)s::text[],
     %(requirements)s::jsonb, %(embedding)s::vector)
"""


def check_levels(scholarships):
    # Catch typos and out-of-scope levels (like high_school) before anything is loaded.
    for s in scholarships:
        unknown = set(s.get("level") or []) - ALLOWED_LEVELS
        if unknown:
            raise SystemExit(
                f"Scholarship {s['id']}: unknown level {sorted(unknown)}; allowed: {sorted(ALLOWED_LEVELS)}"
            )


def scholarship_to_text(s):
    """What gets embedded for a sample scholarship: name, description and eligibility text."""
    return f"{s['name']}. {s['description']} Eligibility: {s['eligibility']}"


def main():
    scholarships = load_json(DATA_PATH)
    check_levels(scholarships)

    # Embed everything in one batch: the slow part, done once here instead of on every search.
    model = TextEmbedding(MODEL_NAME)
    vectors = embed(model, [scholarship_to_text(s) for s in scholarships])

    rows = [
        {
            "id": s["id"],
            "name": s["name"],
            "description": s["description"],
            "eligibility": s["eligibility"],
            "url": s["url"],
            "level": s.get("level") or [],
            "majors": s.get("majors") or [],
            "min_gpa": s.get("min_gpa"),
            "state": s.get("state"),
            "county": s.get("county"),
            "city": s.get("city"),
            "schools": s.get("schools") or [],
            "requirements": json.dumps(s.get("requirements") or {}),
            "embedding": to_vector_literal(vector),
        }
        for s, vector in zip(scholarships, vectors, strict=True)
    ]

    # Leaving the transaction block commits everything at once; an error rolls it all back.
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        migrate(conn)  # creates or updates the tables (migrations/)
        with conn.transaction():
            conn.execute("TRUNCATE sample_scholarships")
            with conn.cursor() as cur:
                cur.executemany(INSERT_SQL, rows)

    print(f"Loaded {len(rows)} scholarships")


if __name__ == "__main__":
    main()
