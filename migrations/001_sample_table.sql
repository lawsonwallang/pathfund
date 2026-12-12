-- Migration 001: the original schema (formerly schema.sql), unchanged.
-- It creates the table for the sample data in data/scholarships.json. Migration 002
-- renames that table to sample_scholarships and creates the real scholarships table.
-- On a database made before migrations existed, this whole file is a no-op
-- (everything is "IF NOT EXISTS"). Never edit an applied migration: add a new one.

-- pgvector adds the "vector" column type and distance operators like <=>.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS scholarships (
    -- Same id as in data/scholarships.json. PRIMARY KEY = unique and required.
    id           integer PRIMARY KEY,

    -- Display text. "text" is a string of any length; NOT NULL means it's required.
    name         text NOT NULL,
    description  text NOT NULL,
    eligibility  text NOT NULL,   -- free-text summary; also part of what gets embedded
    url          text NOT NULL,

    -- text[] is an array (list) of strings. An empty array '{}' means "no restriction".
    level        text[] NOT NULL DEFAULT '{}',   -- community_college, undergraduate (four-year), graduate
    majors       text[] NOT NULL DEFAULT '{}',   -- e.g. {"computer science",nursing}

    -- A number with decimals. NULL (no value) means "no minimum GPA".
    min_gpa      double precision,

    -- Location restrictions. NULL means "anywhere".
    state        text,   -- two-letter code, e.g. TX
    county       text,   -- e.g. Harris
    city         text,   -- e.g. Houston

    -- Schools the student must attend. Empty array means any school.
    schools      text[] NOT NULL DEFAULT '{}',

    -- Other rules, stored as JSON because the keys vary per scholarship,
    -- e.g. {"first_gen": true} or {"gender": "female"}.
    -- jsonb is Postgres's binary JSON type: it can be searched and taken apart in SQL.
    requirements jsonb NOT NULL DEFAULT '{}',

    -- The scholarship's meaning as 384 numbers, from the BAAI/bge-small-en-v1.5 model.
    -- Stored normalized (length 1), computed once by load_scholarships.py.
    embedding    vector(384) NOT NULL
);

-- No vector index (like HNSW) yet: with a few dozen rows, checking every row is
-- instant and gives exact results. Approximate indexes are worth it at thousands of rows.
