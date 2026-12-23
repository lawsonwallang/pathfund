"""Matching: the shared search logic behind search.py (command line) and api/ (FastAPI).

1. load_clean.py has already embedded every real scholarship once and stored it in
   the "scholarships" table (load_scholarships.py does the same for the sample data,
   in "sample_scholarships"; see migrations/)
2. Here we embed only the student's profile text
3. One SQL query filters out scholarships the student isn't eligible for, then
   ranks the rest by cosine similarity plus a small boost for local awards

A student is a dict with optional level, majors (list), school, gpa, state, county,
city, requirement keys (first_gen, gender, ...) and about. normalize_student() puts
the names into the same canonical forms validation uses for scholarships.
"""

import json
import os
from datetime import date

import numpy as np
from psycopg.rows import dict_row

from validation.normalize import (
    GENERIC_SCHOOL_KEYS,
    canonical_schools,
    normalize_county,
    normalize_majors,
    school_key,
)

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
# this one query. It holds every visible scholarship plus three computed columns:
# reason, notes and locality.
# __TABLE__, __VISIBLE__, __TIE__ and __COLUMNS__ are filled in by build_sql() from
# the fixed TABLES dict below (never from user input), so one query serves both the
# real table and the sample table.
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

            -- MAJORS: if the scholarship lists majors and the student gave any
            -- (a double major gives two), at least one of theirs must be in the list.
            -- EXISTS is true if the subquery finds any row: here, any pair of
            -- (scholarship major, student major) that are the same.
            WHEN cardinality(s.majors) > 0
                 AND cardinality(%(majors)s::text[]) > 0
                 AND NOT EXISTS (
                     SELECT 1
                     FROM unnest(s.majors) AS v, unnest(%(majors)s::text[]) AS m
                     WHERE lower(trim(v)) = lower(trim(m))
                 )
            THEN 'requires major in ' || array_to_string(s.majors, ', ')

            -- SCHOOL: if the scholarship is limited to certain schools and the
            -- student named theirs, it must be one of them.
            WHEN cardinality(s.schools) > 0
                 AND %(school)s::text IS NOT NULL
                 AND NOT lower(trim(%(school)s::text))
                         = ANY (SELECT lower(trim(v)) FROM unnest(s.schools) AS v)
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
            -- "other" is free text (e.g. "enrolled in 12 hours"), never matched; see notes.
            ELSE (
                SELECT 'requires ' || r.key || ' = ' || r.value::text
                FROM jsonb_each(s.requirements) AS r(key, value)
                WHERE r.key <> 'other'
                  AND coalesce(jsonb_typeof(%(student)s::jsonb -> r.key), 'null') <> 'null'
                  AND lower(trim(%(student)s::jsonb ->> r.key)) <> lower(trim(r.value #>> '{}'))
                ORDER BY r.key
                LIMIT 1
            )
        END AS reason,

        -- notes: requirements we couldn't check because the student left that
        -- field blank. ARRAY(SELECT ...) collects the rows into a text array.
        -- coalesce(x, 'null') means "x, or 'null' if x is missing", so a key
        -- that's absent and a key set to null are both treated as blank.
        -- "||" joins two arrays: then every free-text "other" condition is added
        -- as a note too. jsonb_array_elements_text() turns a JSON list into rows;
        -- the CASE makes a missing or non-list "other" an empty list.
        ARRAY(
            SELECT 'requires ' || r.key || ' = ' || r.value::text
            FROM jsonb_each(s.requirements) AS r(key, value)
            WHERE r.key <> 'other'
              AND coalesce(jsonb_typeof(%(student)s::jsonb -> r.key), 'null') = 'null'
            ORDER BY r.key
        ) || ARRAY(
            SELECT 'also requires: ' || o
            FROM jsonb_array_elements_text(
                CASE WHEN jsonb_typeof(s.requirements -> 'other') = 'array'
                     THEN s.requirements -> 'other' ELSE '[]'::jsonb END) AS o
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
    FROM __TABLE__ AS s
    -- Only rows a student should ever see (real table: active and not expired).
    WHERE __VISIBLE__
)
"""

# Every scholarship with its reason (NULL = eligible). No vector math here.
# Used for the "Eligible: X of Y" count and for --show-excluded.
ELIGIBILITY_SQL = (
    CHECKED_SQL
    + """
SELECT name, reason
FROM checked
ORDER BY __TIE__
"""
)

# The ranked results. A second CTE, "scored", builds on "checked".
RANKED_SQL = (
    CHECKED_SQL
    + """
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
SELECT __COLUMNS__, notes, locality, similarity, boost,
       similarity + boost AS score
FROM scored
-- __ORDER__ comes from the fixed ORDERS dict below: best score first ("relevance"),
-- or soonest deadline first ("deadline"). The key (or id) always breaks exact ties,
-- so the order never changes between runs.
ORDER BY __ORDER__
-- Only the top results.
LIMIT %(top_k)s
"""
)


# What differs between the two tables. Fixed strings only: they are pasted into the
# SQL, so they must never come from user input.
TABLES = {
    # Real records (load_clean.py). Hidden: rows that vanished from the clean file
    # (inactive) and awards whose deadline has passed. An unknown deadline is kept.
    "real": {
        "table": "scholarships",
        "visible": "s.active AND (s.deadline IS NULL OR s.deadline >= %(today)s::date)",
        "tie": "key",
        "columns": (
            "key, name, url, apply_url, amount, amount_text, deadline, citizenship, schools, "
            "schools_source, level, majors, min_gpa, state, county, city, requirements"
        ),
    },
    # The placeholder demo (load_scholarships.py, data/scholarships.json).
    "sample": {
        "table": "sample_scholarships",
        "visible": "true",
        "tie": "id",
        "columns": "id, name, eligibility",
    },
}


# How results are ordered. Fixed strings only, like TABLES. "NULLS LAST" puts awards
# with an unknown deadline after every dated one.
ORDERS = {
    "relevance": "score DESC, __TIE__",
    "deadline": "deadline ASC NULLS LAST, score DESC, __TIE__",
}


def build_sql(kind, sort="relevance"):
    """(eligibility SQL, ranked SQL) for "real" or "sample", ordered by `sort` (see ORDERS).
    The sample table has no deadlines, so it only sorts by relevance.
    `sort` only selects one of the fixed ORDERS strings; its own text never reaches the SQL."""
    if sort not in ORDERS:
        raise ValueError(f"sort must be one of {sorted(ORDERS)}")
    if kind == "sample" and sort != "relevance":
        raise ValueError("the sample table can only be sorted by relevance")
    t = TABLES[kind]

    def fill(sql):
        return (
            sql.replace("__ORDER__", ORDERS[sort])
            .replace("__TABLE__", t["table"])
            .replace("__VISIBLE__", t["visible"])
            .replace("__TIE__", t["tie"])
            .replace("__COLUMNS__", t["columns"])
        )

    return fill(ELIGIBILITY_SQL), fill(RANKED_SQL)


def embed(model, texts):
    """Embed texts with model (fastembed's TextEmbedding or embedder.OnnxEmbedder); rows are
    L2-normalized."""
    vectors = np.array(list(model.embed(texts)))
    # Normalize so a plain dot product equals cosine similarity
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def to_vector_literal(vector):
    """A vector as pgvector's text form."""
    # pgvector accepts vectors written as text, like '[0.1, -0.2, ...]'
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


# ---------------------------------------------------------------------------
# The student side: normalize, describe, search, explain.
# ---------------------------------------------------------------------------


def normalize_school(name):
    """A student's school in the canonical form scholarships use ("UH" -> "University of
    Houston"), as written if unknown, or None for a blank or generic word ("University")."""
    if not name or not name.strip() or school_key(name) in GENERIC_SCHOOL_KEYS:
        return None
    found = canonical_schools(name)
    return found[0] if found and len(found) == 1 else name.strip()


def normalize_student(student):
    """A copy of the student with names in the same forms validation gives scholarships
    (validation/normalize.py), so "UH" and "CS" match "University of Houston" and
    "computer science". Blank text becomes None; majors are always a list."""
    out = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in student.items()}
    out["school"] = normalize_school(out.get("school"))
    out["majors"] = normalize_majors(out.get("majors") or [])
    if out.get("county"):
        out["county"] = normalize_county(out["county"]) or None
    if out.get("state"):
        out["state"] = out["state"].upper()
    return out


def profile_text(student):
    """The text to embed: the student's own "about", or one built from their fields."""
    if student.get("about"):
        return student["about"]
    who = " ".join(filter(None, [student.get("level"), ", ".join(student.get("majors") or []), "student"]))
    if student.get("school"):
        who += f" at {student['school']}"
    place = ", ".join(filter(None, [student.get("city"), student.get("state")]))
    if place:
        who += f" in {place}"
    return who


def search(
    conn, profile, student, model, top_k=5, kind="real", today=None, query_vector=None, sort="relevance"
):
    """Returns (results, eligibility).

    student:     a normalized student dict (see normalize_student)
    kind:        "real" (the scholarships table) or "sample" (sample_scholarships)
    today:       the date deadlines are judged against (default: today)
    sort:        "relevance" or "deadline" (see ORDERS)
    results:     dicts with TABLES[kind]["columns"] plus notes, locality, similarity, boost, score
    eligibility: (name, reason) for every visible scholarship; reason is None if eligible
    query_vector: callers that embed the profile themselves (the API, tests) pass it here
    """
    if query_vector is None:
        query_vector = embed(model, [profile])[0]
    eligibility_sql, ranked_sql = build_sql(kind, sort)

    # Only boost a locality if the student filled in that same field, so we
    # know the match is real (a blank field never filters anything out).
    boosts = {place: (boost if student.get(place) else 0.0) for place, boost in LOCAL_BOOST.items()}

    params = {
        "level": student.get("level"),
        "majors": student.get("majors") or [],
        "school": student.get("school"),
        "gpa": student.get("gpa"),
        "state": student.get("state"),
        "county": student.get("county"),
        "city": student.get("city"),
        "student": json.dumps(student),
        "query": to_vector_literal(query_vector),
        "boosts": json.dumps(boosts),
        "top_k": top_k,
        "today": today or date.today(),
    }

    with conn.cursor(row_factory=dict_row) as cur:
        results = cur.execute(ranked_sql, params).fetchall()
        eligibility = [(r["name"], r["reason"]) for r in cur.execute(eligibility_sql, params).fetchall()]
    return results, eligibility


def _same(a, b):
    return a.strip().lower() == b.strip().lower()


def why_it_matches(row, student):
    """Plain-language reasons a real result fits the student. Only facts the student
    confirmed: a restriction counts only if they filled in that field and it matched."""
    reasons = []
    school = student.get("school")
    if row["schools"] and school and any(_same(school, s) for s in row["schools"]):
        inferred = " (inferred from where it's listed)" if row.get("schools_source") == "source" else ""
        reasons.append(f"for students at your school, {school}{inferred}")
    shared = [m for m in student.get("majors") or [] if any(_same(m, v) for v in row["majors"])]
    if shared:
        reasons.append(f"for {', '.join(shared)} majors")
    if row["level"] and student.get("level") and any(_same(student["level"], v) for v in row["level"]):
        reasons.append(f"open to {student['level']} students")
    if row["min_gpa"] is not None and student.get("gpa") is not None:
        reasons.append(f"your GPA meets the {row['min_gpa']:g} minimum")
    for field, label in (("city", "your city"), ("county", "your county"), ("state", "your state")):
        if row[field] and student.get(field):
            reasons.append(f"in {label}: {row[field]}")
    for key, value in (row.get("requirements") or {}).items():
        if key != "other" and student.get(key) is not None:
            reasons.append("for first-generation students" if key == "first_gen" else f"for {value} students")
    if not reasons:
        reasons.append("no school, major or location limits; ranked by how well it fits your profile")
    return reasons


def check_notes(row):
    """What the student should check themselves: citizenship first (shown, never matched),
    then requirements they left blank and free-text conditions ("also requires: ...").
    search.py prints these exactly as it did before the API existed; keep the wording."""
    citizenship = [f"citizenship {row['citizenship']}"] if row.get("citizenship") else []
    return citizenship + list(row.get("notes") or [])
