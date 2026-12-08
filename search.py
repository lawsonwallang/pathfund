"""Pathfund: hybrid search over scholarships stored in PostgreSQL + pgvector.

How it works:
1. load_scholarships.py has already embedded every scholarship once and stored
   it in the "scholarships" table (see schema.sql)
2. Here we embed only the student's profile text
3. One SQL query filters out scholarships the student isn't eligible for, then
   ranks the rest by cosine similarity plus a small boost for local awards
"""

import argparse
import json
import os
from pathlib import Path

import numpy as np
import psycopg
from fastembed import TextEmbedding
from psycopg.rows import dict_row

DATA_DIR = Path(__file__).parent / "data"
DATA_PATH = DATA_DIR / "scholarships.json"
DEFAULT_STUDENT = DATA_DIR / "students" / "houston_cs.json"
MODEL_NAME = "BAAI/bge-small-en-v1.5"  # small, free, runs locally on CPU
DATABASE_URL = os.environ.get("DATABASE_URL", "dbname=pathfund")

# Added to the similarity score. Similarity scores usually sit close together
# (within ~0.1), so these are enough to break near-ties without letting a
# poorly matched local award beat a much better national one.
LOCAL_BOOST = {"school": 0.05, "city": 0.04, "county": 0.04, "state": 0.02, "national": 0.0}


# ---------------------------------------------------------------------------
# The SQL. Placeholders like %(level)s are filled in safely by psycopg from a
# Python dict; we never paste student data into the SQL string ourselves.
# "::text", "::float8" etc. are casts: they tell Postgres what type a value is,
# which matters when the value is NULL (Postgres can't guess the type of nothing).
# ---------------------------------------------------------------------------

# Shared first step for both queries below. A CTE ("WITH name AS (...)") is a
# named subquery: think of "checked" as a temporary table that lives only for
# this one query. It holds every scholarship plus three computed columns:
# reason, notes and locality.
CHECKED_SQL = """
WITH checked AS (
    SELECT
        s.*,

        -- reason: why the student CAN'T apply, or NULL if they can.
        -- CASE tries each WHEN in order and stops at the first true one,
        -- so the reason shown is the first rule the student fails.
        -- In every rule, a blank student field (NULL) never excludes anyone.
        CASE
            -- LEVEL: if the scholarship lists levels (cardinality = array length)
            -- and the student gave theirs, the student's level must be in the list.
            -- unnest() turns an array into rows; "x = ANY (rows)" is true if x
            -- equals at least one of them. lower(trim()) ignores case and spaces.
            WHEN cardinality(s.level) > 0
                 AND %(level)s::text IS NOT NULL
                 AND NOT lower(trim(%(level)s::text)) = ANY (SELECT lower(trim(v)) FROM unnest(s.level) AS v)
            THEN 'requires level in ' || array_to_string(s.level, ', ')

            -- MAJOR: if the scholarship lists majors and the student gave one,
            -- it must be in the list.
            WHEN cardinality(s.majors) > 0
                 AND %(major)s::text IS NOT NULL
                 AND NOT lower(trim(%(major)s::text)) = ANY (SELECT lower(trim(v)) FROM unnest(s.majors) AS v)
            THEN 'requires major in ' || array_to_string(s.majors, ', ')

            -- SCHOOL: if the scholarship is limited to certain schools and the
            -- student named theirs, it must be one of them.
            WHEN cardinality(s.schools) > 0
                 AND %(school)s::text IS NOT NULL
                 AND NOT lower(trim(%(school)s::text)) = ANY (SELECT lower(trim(v)) FROM unnest(s.schools) AS v)
            THEN 'requires school in ' || array_to_string(s.schools, ', ')

            -- GPA: if there's a minimum GPA and the student gave theirs,
            -- the student's GPA must be at least the minimum.
            WHEN s.min_gpa IS NOT NULL
                 AND %(gpa)s::float8 IS NOT NULL
                 AND %(gpa)s::float8 < s.min_gpa
            THEN 'requires GPA ' || s.min_gpa || '+'

            -- STATE: if the scholarship is for one state and the student gave
            -- theirs, they must be the same. (<> means "not equal".)
            WHEN s.state IS NOT NULL
                 AND %(state)s::text IS NOT NULL
                 AND lower(trim(%(state)s::text)) <> lower(trim(s.state))
            THEN 'requires state ' || s.state

            -- COUNTY: same idea as state.
            WHEN s.county IS NOT NULL
                 AND %(county)s::text IS NOT NULL
                 AND lower(trim(%(county)s::text)) <> lower(trim(s.county))
            THEN 'requires county ' || s.county

            -- CITY: same idea as state.
            WHEN s.city IS NOT NULL
                 AND %(city)s::text IS NOT NULL
                 AND lower(trim(%(city)s::text)) <> lower(trim(s.city))
            THEN 'requires city ' || s.city

            -- REQUIREMENTS (gender, first_gen, ...): for each requirement the
            -- student DID fill in, their value must equal the required one.
            -- jsonb_each() turns {"first_gen": true} into rows of (key, value).
            -- "->" looks up a key in JSON and returns JSON; "->>" returns text;
            -- "#>> '{}'" turns a JSON value into plain text ("female", "true").
            -- A blank field here doesn't exclude: it becomes a note (see below).
            -- This subquery returns the first mismatch as text, or NULL if none,
            -- and that NULL becomes "reason is NULL" = eligible.
            ELSE (
                SELECT 'requires ' || r.key || ' = ' || r.value::text
                FROM jsonb_each(s.requirements) AS r(key, value)
                WHERE coalesce(jsonb_typeof(%(student)s::jsonb -> r.key), 'null') <> 'null'
                  AND lower(trim(%(student)s::jsonb ->> r.key)) <> lower(trim(r.value #>> '{}'))
                ORDER BY r.key
                LIMIT 1
            )
        END AS reason,

        -- notes: requirements we couldn't check because the student left that
        -- field blank. ARRAY(SELECT ...) collects the rows into a text array.
        -- coalesce(x, 'null') means "x, or 'null' if x is missing", so a key
        -- that's absent and a key set to null are both treated as blank.
        ARRAY(
            SELECT 'requires ' || r.key || ' = ' || r.value::text
            FROM jsonb_each(s.requirements) AS r(key, value)
            WHERE coalesce(jsonb_typeof(%(student)s::jsonb -> r.key), 'null') = 'null'
            ORDER BY r.key
        ) AS notes,

        -- locality: the most specific place restriction, used for the boost.
        -- First match wins, so school beats city beats county beats state.
        CASE
            WHEN cardinality(s.schools) > 0 THEN 'school'
            WHEN s.city IS NOT NULL THEN 'city'
            WHEN s.county IS NOT NULL THEN 'county'
            WHEN s.state IS NOT NULL THEN 'state'
            ELSE 'national'
        END AS locality
    FROM scholarships AS s
)
"""

# Every scholarship with its reason (NULL = eligible). No vector math here.
# Used for the "Eligible: X of Y" count and for --show-excluded.
ELIGIBILITY_SQL = CHECKED_SQL + """
SELECT name, reason
FROM checked
ORDER BY id
"""

# The ranked results. A second CTE, "scored", builds on "checked".
RANKED_SQL = CHECKED_SQL + """
, scored AS (
    SELECT
        *,
        -- <=> is pgvector's cosine DISTANCE (0 = same direction, 2 = opposite).
        -- 1 - distance gives cosine SIMILARITY, the same number numpy computed.
        1 - (embedding <=> %(query)s::vector) AS similarity,

        -- Look up this row's locality in the boosts JSON, e.g. {"city": 0.04, ...},
        -- and turn the text result into a number.
        (%(boosts)s::jsonb ->> locality)::float8 AS boost
    FROM checked
    -- Only scholarships with no reason to exclude them.
    WHERE reason IS NULL
)
SELECT name, eligibility, notes, locality, similarity, boost,
       similarity + boost AS score
FROM scored
-- Best score first; id breaks exact ties so the order never changes between runs.
ORDER BY score DESC, id
-- Only the top results.
LIMIT %(top_k)s
"""


def load_json(path):
    with open(path) as f:
        return json.load(f)


def scholarship_to_text(s):
    # What we embed. Combining fields gives the model more to work with.
    return f"{s['name']}. {s['description']} Eligibility: {s['eligibility']}"


def embed(model, texts):
    vectors = np.array(list(model.embed(texts)))
    # Normalize so a plain dot product equals cosine similarity
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def to_vector_literal(vector):
    # pgvector accepts vectors written as text, like '[0.1, -0.2, ...]'
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def search(conn, profile, student, model, top_k=5):
    """Returns (results, eligibility).

    results:     dicts with name, eligibility, notes, locality, similarity, boost, score
    eligibility: (name, reason) for every scholarship; reason is None if eligible
    """
    query_vector = embed(model, [profile])[0]

    # Only boost a locality if the student filled in that same field, so we
    # know the match is real (a blank field never filters anything out).
    boosts = {place: (boost if student.get(place) else 0.0) for place, boost in LOCAL_BOOST.items()}

    params = {
        "level": student.get("level"),
        "major": student.get("major"),
        "school": student.get("school"),
        "gpa": student.get("gpa"),
        "state": student.get("state"),
        "county": student.get("county"),
        "city": student.get("city"),
        "student": json.dumps(student),
        "query": to_vector_literal(query_vector),
        "boosts": json.dumps(boosts),
        "top_k": top_k,
    }

    with conn.cursor(row_factory=dict_row) as cur:
        results = cur.execute(RANKED_SQL, params).fetchall()
        eligibility = [(r["name"], r["reason"]) for r in cur.execute(ELIGIBILITY_SQL, params).fetchall()]
    return results, eligibility


def main():
    parser = argparse.ArgumentParser(description="Find scholarships that fit a student.")
    parser.add_argument("profile", nargs="*", help="profile text (default: the student's 'about')")
    parser.add_argument("--student", default=DEFAULT_STUDENT, help="path to a student JSON file")
    parser.add_argument("--top", type=int, default=5, help="how many results to show")
    parser.add_argument("--show-excluded", action="store_true", help="list filtered-out scholarships")
    args = parser.parse_args()

    student = load_json(args.student)
    profile = " ".join(args.profile) or student["about"]

    print(f"Student: {args.student}")
    print(f"Profile: {profile}\n")

    model = TextEmbedding(MODEL_NAME)
    with psycopg.connect(DATABASE_URL) as conn:
        results, eligibility = search(conn, profile, student, model, top_k=args.top)

    excluded = [(name, reason) for name, reason in eligibility if reason]
    print(f"Eligible: {len(eligibility) - len(excluded)} of {len(eligibility)}\n")
    for r in results:
        print(f"{r['score']:.3f}  (match {r['similarity']:.3f} + {r['locality']} {r['boost']:.3f})  {r['name']}")
        print(f"       {r['eligibility']}")
        for note in r["notes"]:
            print(f"       check eligibility: {note}")
        print()

    if args.show_excluded:
        print("Filtered out:")
        for name, reason in excluded:
            print(f"  {name}: {reason}")


if __name__ == "__main__":
    main()
