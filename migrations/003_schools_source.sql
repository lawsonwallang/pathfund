-- Migration 003: where a scholarship's schools came from.
--   'text'   = extracted from the listing text
--   'source' = inferred from the university site that lists it (no school in the text);
--              see validation/rules.py source_schools
--   NULL     = no school restriction
-- Existing rows get NULL until the next load_clean.py run, whose content hash includes
-- this field and so updates them.
ALTER TABLE scholarships ADD COLUMN IF NOT EXISTS schools_source text;
