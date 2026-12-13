# Plan: major groups (for the Dec 22 validate + load re-run)

Not started. Written 2026-12-12 so it can be done together with the next
`validate_clean.py` + `load_clean.py` run.

## The problem

The majors rule (`matching.py`, `CHECKED_SQL`) excludes a scholarship when it lists
majors and none of them equals one of the student's majors (case and spaces ignored).
So exact names decide everything:

- A "mechanical engineering" student is excluded from awards listed only for
  "engineering" (40 active awards list "engineering"; 8 list "mechanical engineering").
- Awards whose majors were written as abbreviations or typos never match a canonical
  name: "bscj", "mscj", "baas-cj" (criminal justice), "misy", "politic science",
  "ms data analytics", "ms artificial intelligence", "arts & science" / "arts & sciences".

The website's major picker (GET /majors) now offers only canonical names, which makes
both cases easier to hit.

## Two changes, both in `validation/normalize.py`

1. **More aliases** in `MAJOR_ALIASES` for the variants above (e.g.
   `"criminal justice": ["bscj", "mscj", "baas-cj"]`, `"political science": [..., "politic science"]`).
   This changes validation output, so it belongs with the re-run.
2. **`MAJOR_GROUPS`**: a broad canonical major mapped to the narrower ones it covers,
   for example:

   ```python
   MAJOR_GROUPS = {
       "engineering": [
           "mechanical engineering",
           "chemical engineering",
           "civil engineering",
           "electrical engineering",
           "computer engineering",
           "engineering technology",
       ],
       "business": ["accounting", "finance", "marketing", "management", "business administration"],
       "education": ["special education"],
   }
   ```

   Every name in it must be a key of `MAJOR_ALIASES` (a test checks this). Leave out
   vague labels ("science", "stem", "humanities and social sciences") until there's a
   decision on what they include.

## How matching uses the groups (one direction only)

- A student's major also matches an award listed for its **broader** group: mechanical
  engineering -> "engineering" awards. The other direction doesn't apply: a student who
  picked "engineering" isn't matched to an award only for chemical engineering, because
  that would show awards they likely can't get.
- Where: `matching.normalize_student` adds a `match_majors` list (the student's majors
  plus their groups), and the SQL's `%(majors)s` parameter takes `match_majors`. The SQL
  itself doesn't change. `majors` stays as the student entered it, for `profile_text`.
- `why_it_matches`: "for engineering majors (includes mechanical engineering)" when a
  match came through a group.
- `GET /majors` doesn't change (groups and their members are all canonical keys).

## Tests

- `tests/test_validation.py`: the new aliases; every `MAJOR_GROUPS` name is canonical.
- `tests/test_matching.py`: `match_majors` for a member, a group name and an unknown major; the
  why-it-matches wording.
- `tests/test_api_db.py`: a "mechanical engineering" student is eligible for an
  "engineering" award but not for a "chemical engineering" one.

## On Dec 22

1. Before changing anything, save today's results for comparison:
   `python search.py --student ... --top 50 --show-excluded` for the Houston CS and
   PVAMU CS profiles (as in the milestone 5 proof), plus a mechanical engineering profile.
2. Make the changes above; run ruff + pytest.
3. `python validate_clean.py`: the report counts the majors that changed. Check them
   before loading.
4. `python load_clean.py`: majors are part of `embedding_text`, so records whose majors
   changed are re-embedded automatically (their content hash changes). No version bump is needed.
5. Rerun the saved searches and compare: differences should be only awards that
   newly match through an alias or a group. Spot-check a few by hand.
6. Update CLAUDE.md (normalize and matching sections) and the README.

## Open questions

- Which vague labels, if any, get a group ("stem", "science", "humanities and social sciences")?
- Should a group match show a "check eligibility" note ("listed for engineering
  majors; confirm yours counts")? It would move those awards to "Check first" on the site.
