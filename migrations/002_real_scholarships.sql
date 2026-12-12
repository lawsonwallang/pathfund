-- Migration 002: real scholarships.
-- 1. The sample table (data/scholarships.json) is renamed to sample_scholarships.
--    Its rows are kept; load_scholarships.py and `search.py --sample` use it.
-- 2. A new scholarships table holds real records from data/clean/scholarships.json,
--    loaded by load_clean.py.
-- migrate.py runs each migration once, in a transaction: if anything fails, nothing changes.

-- 1. Rename, only if "scholarships" is still the sample table (it has the sample-only
--    "eligibility" column). DO $$ ... $$ runs a small block of procedural code;
--    information_schema.columns lists every column of every table.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = current_schema()
                 AND table_name = 'scholarships' AND column_name = 'eligibility')
       AND NOT EXISTS (SELECT 1 FROM information_schema.tables
                       WHERE table_schema = current_schema() AND table_name = 'sample_scholarships')
    THEN
        ALTER TABLE scholarships RENAME TO sample_scholarships;
        -- The primary key's index keeps its old name; rename it too so it's clear.
        ALTER INDEX IF EXISTS scholarships_pkey RENAME TO sample_scholarships_pkey;
    END IF;
END $$;

-- 2. Real scholarships. Empty arrays and NULLs mean "no restriction stated", as in
--    the sample table, so search.py's eligibility rules work on both.
CREATE TABLE scholarships (
    -- "<source>:<url>", the same key used from scraping through validation.
    -- Stable across runs, so a daily load updates rows instead of duplicating them.
    key             text PRIMARY KEY,
    source          text NOT NULL,          -- e.g. uhf, pvamu, tsu
    name            text NOT NULL,
    url             text NOT NULL,
    apply_url       text,                   -- where to apply, when the listing gives one
    description     text NOT NULL,

    amount          double precision,       -- dollars, only when one single amount is stated
    amount_text     text,                   -- the award as the listing writes it

    deadline        date,                   -- NULL = unknown (search keeps it)
    deadline_source text,                   -- scraped / extracted / text (see validation/rules.py)

    level           text[] NOT NULL DEFAULT '{}',   -- community_college, undergraduate, graduate
    majors          text[] NOT NULL DEFAULT '{}',   -- normalized, lowercase
    schools         text[] NOT NULL DEFAULT '{}',   -- canonical school names
    audience        text[] NOT NULL DEFAULT '{}',   -- current_student, ...

    min_gpa         double precision,
    citizenship     text,                   -- one of validation.normalize.CITIZENSHIP_VALUES
    state           text,
    county          text,
    city            text,

    -- Other stated requirements, only keys with a value: first_gen, gender, other.
    -- search.py matches first_gen/gender against the student; "other" is free text,
    -- shown as notes, never matched.
    requirements    jsonb NOT NULL DEFAULT '{}',

    flags           text[] NOT NULL DEFAULT '{}',   -- extraction validation flags, kept as-is

    embedding       vector(384) NOT NULL,   -- BAAI/bge-small-en-v1.5, normalized

    -- Bookkeeping for daily loads (load_clean.py):
    content_hash    text NOT NULL,          -- hash of the row's content: unchanged hash = no update
    active          boolean NOT NULL DEFAULT true,  -- false once a record vanishes from the clean file
    loaded_at       timestamptz NOT NULL DEFAULT now(),  -- when the row was last inserted or changed
    last_seen_at    timestamptz NOT NULL DEFAULT now()   -- the last load whose clean file had it
);

-- No vector index, on purpose (same as the sample table): an exact scan over a few
-- thousand rows is fast, and an approximate index combined with WHERE filters can
-- return fewer rows than asked for.
