"""Which records to drop, each record's deadline, and duplicate removal.

Every rule reads the extracted values as the model gave them; nothing here fixes a
value. A dropped record always carries its reason.
"""

import re
from collections import defaultdict
from datetime import date, datetime

from validation.normalize import TMCF_MEMBER_SCHOOLS, UH_SYSTEM

# --- drop rules ----------------------------------------------------------------------

# Reasons, in the order they are checked (the first that applies is the reason).
REASONS = [
    "no_scraped_record",  # an extracted record whose scraped record is gone
    "extraction_failed",  # no answer from the model
    "ended",  # the listing itself says ended
    "directory_not_scholarship",  # a scholarship search site, not one award (DIRECTORY_NAMES)
    "not_current_students",  # only for high school seniors / incoming freshmen, or for faculty/staff
    "community_college_only",  # Pathfund focuses on university students
    "deadline_passed",
    "duplicate",  # set by dedupe, not by drop_reason
]

NOT_YET_ENROLLED = {"high_school_senior", "incoming_freshman"}

# Scholarship search sites and directories that schools list next to real awards (UTSA's
# external section has many). Each is a lowercase piece of the listing's name, compared
# with name_key(), so "Peterson’s College Prep Scholarships" matches "peterson's".
DIRECTORY_NAMES = [
    "bold.org",
    "fastweb",
    "scholarships.com",
    "careeronestop",
    "college greenlight",
    "studentscholarships.org",
    "studentscholarshipsearch",
    "peterson's",
    "best colleges",
    "study.com",
    "access scholarships",
]


def directory_reason(scraped):
    """directory_not_scholarship when the listing's name names a search site, else None."""
    key = name_key(scraped.get("name"))
    return "directory_not_scholarship" if any(d in key for d in DIRECTORY_NAMES) else None


def audience_reason(eligibility):
    """not_current_students, or None. An empty or missing audience is kept: unknown isn't "no"."""
    audience = eligibility.get("audience")
    if not isinstance(audience, list) or not audience:
        return None
    groups = set(audience)
    if groups <= NOT_YET_ENROLLED:
        return "not_current_students"
    if "faculty_staff" in groups and "current_student" not in groups:
        return "not_current_students"
    return None


def level_reason(eligibility):
    """community_college_only when community college is the only level stated."""
    return "community_college_only" if eligibility.get("level") == ["community_college"] else None


# --- deadline ----------------------------------------------------------------------------

# "Deadline: March 8, 2024", "Deadline - May 1, 2027, 11:59 p.m." (the time is ignored)
TEXT_DEADLINE = re.compile(r"deadline\s*[:\-–—]?\s*([A-Za-z]{3,9}\.?\s+\d{1,2},\s*\d{4})", re.IGNORECASE)


def parse_month_date(text):
    """date for "March 8, 2024" or "Mar. 8, 2024", else None."""
    cleaned = re.sub(r"\s+", " ", text.replace(".", "")).strip()
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            pass
    return None


def parse_iso(value):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def resolve_deadline(scraped, eligibility, flags=()):
    """(deadline as date or None, where it came from or None, note or None).

    Order, first one found wins:
      1. "scraped": the scraped record's deadline field (the site's own structured date)
      2. "extracted": the model's deadline (prompt v4+; v3 answers have none), unless
         validate.py flagged it (bad format, or its year/day isn't in the text): a
         flagged value is never used to drop a record, only noted
      3. "text": exactly one "Deadline: <Month D, YYYY>" in the description or deadline text.
         Several different dates -> unknown, with a note (we don't guess which applies)."""
    found = parse_iso(scraped.get("deadline"))
    if found:
        return found, "scraped", None
    model_deadline = (eligibility or {}).get("deadline")
    flagged_note = None
    if model_deadline is not None and any(f.startswith("deadline:") for f in flags):
        flagged_note = f"model deadline {model_deadline!r} not used: flagged"
    else:
        found = parse_iso(model_deadline)
        if found:
            return found, "extracted", None
    deadline, source, note = _text_deadline(scraped)
    return deadline, source, "; ".join(n for n in (flagged_note, note) if n) or None


def _text_deadline(scraped):
    """Step 3 of resolve_deadline: (date, "text", None), or (None, None, note or None)."""
    text = "\n".join(t for t in (scraped.get("description"), scraped.get("deadline_text")) if t)
    dates = sorted({d for d in (parse_month_date(m) for m in TEXT_DEADLINE.findall(text)) if d})
    if len(dates) == 1:
        return dates[0], "text", None
    if len(dates) > 1:
        return None, None, f"several deadlines in text, none used: {', '.join(d.isoformat() for d in dates)}"
    return None, None, None


def drop_reason(scraped, eligibility, deadline, today):
    """The first reason to drop this record, or None to keep it.
    eligibility is the model's answer (None if extraction failed)."""
    if eligibility is None:
        return "extraction_failed"
    if scraped.get("listing_status") == "ended":
        return "ended"
    reason = directory_reason(scraped) or audience_reason(eligibility) or level_reason(eligibility)
    if reason:
        return reason
    if deadline is not None and deadline < today:  # due today is still open
        return "deadline_passed"
    return None


# --- dedupe ----------------------------------------------------------------------------

# The school each source belongs to. None = a national/regional source (not one school),
# whose listings may be republished by a school's own pages.
HOME_SCHOOL = {
    "uhf": "University of Houston",
    "uh": "University of Houston",
    "uh-cs": "University of Houston",
    "uhd": "University of Houston-Downtown",
    "tsu": "Texas Southern University",
    "pvamu": "Prairie View A&M University",
    "txstate": "Texas State University",
    "utsa": "The University of Texas at San Antonio",
    "shsu": "Sam Houston State University",
    "twu": "Texas Woman's University",
    "utexas": "The University of Texas at Austin",
    "tmcf": None,
    "ghcf": None,
    "rodeohouston": None,
    "thecb": None,
}

# --- implicit schools from the source ----------------------------------------------------
#
# A university's own scholarship site lists awards for its own students, even when the
# listing text never names the school. Without this, a PVAMU award with no school in its
# text would be shown to a UH student as if it were open to anyone.
# Separate from HOME_SCHOOL (used by dedupe): uhf funds the whole UH System and TMCF's
# listings are mapped to the TMCF member schools Pathfund covers.
SOURCE_SCHOOLS = {
    **{source: [school] for source, school in HOME_SCHOOL.items() if school},
    "uhf": UH_SYSTEM,
    "tmcf": TMCF_MEMBER_SCHOOLS,
}
# A source's "external" section lists outside awards (open beyond the school): no restriction.
OUTSIDE_AWARD_SECTIONS = {"external"}


def source_schools(source, section, eligibility, flags=()):
    """The schools to add as an implicit restriction, or None to leave the record as is.

    Only when the extracted schools are empty: explicitly extracted schools always win.
    Never for the external section, a source with no school (ghcf, thecb, ...), a
    flagged schools value, or a malformed one (flag, never fix)."""
    if section in OUTSIDE_AWARD_SECTIONS or source not in SOURCE_SCHOOLS:
        return None
    schools = eligibility.get("schools")
    if schools not in (None, []) or any(f.startswith("schools:") for f in flags):
        return None
    return list(SOURCE_SCHOOLS[source])


def study_at_schools(source, section, eligibility, flags=()):
    """The schools that are where the winner goes to study, or None (a real restriction).

    A university lists outside awards in its external section for its own students. When
    such an award names only other schools (Gates Cambridge -> University of Cambridge,
    Knight-Hennessy -> Stanford), those schools are the destination, not where the student
    must be enrolled now. Kept as a restriction: a value that names the listing's own
    school, a non-university source, and a flagged or malformed schools value."""
    if section not in OUTSIDE_AWARD_SECTIONS or source not in SOURCE_SCHOOLS:
        return None
    schools = eligibility.get("schools")
    if not isinstance(schools, list) or not schools or any(f.startswith("schools:") for f in flags):
        return None
    if set(schools) & set(SOURCE_SCHOOLS[source]):
        return None
    return list(schools)


_YEAR_PREFIX = re.compile(r"^\d{4}\s*[-–]\s*\d{2,4}\s+")
# A trailing "(Undergraduate)", "(Undergraduate and MBA)", "(Undergraduate and Graduate)" ...
_LEVEL_PAREN = re.compile(r"\s*\((?:undergraduate|graduate|mba|masters?|doctoral|phd|and|or|&|,|/|\s)+\)$")


def name_key(name):
    """Same name for dedupe: case, curly quotes, spacing and a leading academic year ignored.
    "2027-2028 TMCF | McDonald’s Award" -> "tmcf | mcdonald's award"."""
    key = (name or "").lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    key = re.sub(r"\s+", " ", key).strip()
    return _YEAR_PREFIX.sub("", key)


def cross_source_key(name):
    """name_key without a trailing level-only parenthetical. Used only across sources:
    within one source "X (Undergraduate)" and "X (Graduate)" may be different awards."""
    return _LEVEL_PAREN.sub("", name_key(name))


def completeness(record):
    """How much a record tells a student: non-null extracted fields (requirements counted
    per key), plus a known deadline and a known amount."""
    elig = record.get("eligibility") or {}
    score = sum(1 for k, v in elig.items() if k != "requirements" and v not in (None, []))
    score += sum(1 for v in (elig.get("requirements") or {}).values() if v not in (None, []))
    score += record.get("deadline") is not None
    score += (record.get("amount") is not None) or (elig.get("amount") is not None)
    return score


def _pick(records, source_rank):
    """The record to keep: most complete, then longer description, then source order."""
    return max(
        records,
        key=lambda r: (
            completeness(r),
            len(r.get("description") or ""),
            -source_rank.get(r["source"], len(source_rank)),
        ),
    )


def _merge(group, source_rank, scope, dropped):
    winner = _pick(group, source_rank)
    for loser in group:
        if loser is winner:
            continue
        winner.setdefault("duplicates_dropped", []).append(loser["key"])
        dropped.append(
            {**loser, "reason": "duplicate", "duplicate_of": winner["key"], "duplicate_scope": scope}
        )
    return winner


def dedupe(records, source_order):
    """Return (kept, dropped duplicates). Two passes:
    1. within a source: same name_key -> one record.
    2. across sources: same cross_source_key, and only when the home schools don't
       conflict (same school, or one side has no home school, e.g. TMCF republished on
       TSU's pages). Records from several different home schools are never merged:
       "Chemistry Scholarship" at two universities is two awards. A group that holds
       two records of one source is left alone (they survived pass 1, so they differ)."""
    source_rank = {s: i for i, s in enumerate(source_order)}
    dropped = []

    by_name = defaultdict(list)
    for r in records:
        by_name[(r["source"], name_key(r["name"]))].append(r)
    survivors = [
        _merge(g, source_rank, "within_source", dropped) if len(g) > 1 else g[0] for g in by_name.values()
    ]

    by_cross = defaultdict(list)
    for r in survivors:
        by_cross[cross_source_key(r["name"])].append(r)
    kept = []
    for group in by_cross.values():
        for cluster in _clusters(group):
            sources = [r["source"] for r in cluster]
            if len(cluster) > 1 and len(set(sources)) == len(sources):
                kept.append(_merge(cluster, source_rank, "across_sources", dropped))
            else:
                kept.extend(cluster)
    order = {id(r): i for i, r in enumerate(records)}
    kept.sort(key=lambda r: order[id(r)])  # input order, so output is stable
    return kept, dropped


def _clusters(group):
    """Split same-name records into groups that may be merged: one per home school.
    Records with no home school join the single home-school group if there is exactly
    one; with several home schools they stay apart (we can't tell which school they mean)."""
    homes = defaultdict(list)
    for r in group:
        # A source missing from HOME_SCHOOL is its own home, so it is never merged with
        # another school's listings by accident; add it to the table to say otherwise.
        homes[HOME_SCHOOL.get(r["source"], f"source:{r['source']}")].append(r)
    national = homes.pop(None, [])
    if len(homes) == 1:
        (only,) = homes.values()
        return [only + national]
    if not homes:
        return [national]
    return list(homes.values()) + [[r] for r in national]
