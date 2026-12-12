"""Check one raw LLM answer against the schema and our allowed values.

The rule: flag, never fix. The answer is returned exactly as the model gave it,
with a list of human-readable flags describing every problem found. An empty
list means the answer passed every check (not that it is correct; accuracy is
measured against your hand labels).
"""

import contextlib
import json
import re
from datetime import date

from extraction.base import AUDIENCES, FIELDS, LEVELS, REQUIREMENT_KEYS

MIN_GPA_RANGE = (0, 5)  # some schools use a 5-point scale, so don't reject 4.x-5.0
NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers_in(text):
    """Every number written in the text, commas removed: "$1,500.00 and 2.8" -> {1500.0, 2.8}."""
    found = set()
    for match in NUMBER_RE.findall(text):
        with contextlib.suppress(ValueError):
            found.add(float(match.replace(",", "")))
    return found


def is_number(value):
    # bool is a subclass of int in Python, so True would otherwise pass as 1.
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_string_list(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def check_keys(obj, expected, where, flags):
    missing = [k for k in expected if k not in obj]
    extra = [k for k in obj if k not in expected]
    if missing:
        flags.append(f"{where}missing fields: {', '.join(missing)}")
    if extra:
        flags.append(f"{where}unexpected fields: {', '.join(extra)}")


def check_enum_list(data, field, allowed, flags):
    value = data.get(field)
    if value is None:
        return
    if not is_string_list(value):
        flags.append(f"{field}: expected a list of strings or null, got {value!r}")
        return
    bad = [v for v in value if v not in allowed]
    if bad:
        flags.append(f"{field}: not allowed: {', '.join(bad)} (allowed: {', '.join(allowed)})")


def check_type(data, field, ok, description, flags, prefix=""):
    value = data.get(field)
    if value is not None and not ok(value):
        flags.append(f"{prefix}{field}: expected {description} or null, got {value!r}")
        return False
    return True


ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

# Dates written in the text, for the deadline check.
# Numeric, month first or day first, 2- or 4-digit year: "10/1/26", "10/01/2026", "31.01.2027".
NUMERIC_DATE_RE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})\b")
# ISO, as some pages write it: "2027-01-31".
ISO_IN_TEXT_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
# A month name with a two-digit year: "October 1, '26", "Oct. 1 26". (With a four-digit
# year the year/day number check below already passes.)
MONTHS = {
    m: i
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ],
        1,
    )
    for m in names
}
MONTH_NAME_SHORT_YEAR_RE = re.compile(
    r"\b("
    + "|".join(sorted(MONTHS, key=len, reverse=True))
    + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+'?(\d{2})\b",
    re.IGNORECASE,
)


def _full_year(text):
    """ "26" -> 2026; four digits stay as they are."""
    return int(text) + 2000 if len(text) == 2 else int(text)


def _safe_date(year, month, day):
    try:
        return date(year, month, day)
    except ValueError:
        return None


def dates_in(text):
    """Every date the text writes in numbers (both readings of an ambiguous "10/1/26"),
    plus month-name dates with a two-digit year."""
    found = set()
    for a, b, y in NUMERIC_DATE_RE.findall(text):
        year = _full_year(y)
        found.add(_safe_date(year, int(a), int(b)))  # month first (US): 10/1/26 = Oct 1
        found.add(_safe_date(year, int(b), int(a)))  # day first: 31/01/2027 = Jan 31
    for y, m, d in ISO_IN_TEXT_RE.findall(text):
        found.add(_safe_date(int(y), int(m), int(d)))
    for month, d, y in MONTH_NAME_SHORT_YEAR_RE.findall(text):
        found.add(_safe_date(_full_year(y), MONTHS[month.lower()], int(d)))
    found.discard(None)
    return found


def check_deadline(data, text_numbers, flags, text=""):
    """deadline must be a real YYYY-MM-DD date that is written in the text, either:
    - its year and day both appear as numbers ("March 8, 2027" holds 8 and 2027; the month
      isn't checked, it is often a word), or
    - the same date is written as a date: numeric with a 2- or 4-digit year ("10/1/26",
      "10/01/2026"), ISO, or a month name with a 2-digit year ("October 1, '26").
    A two-digit year only counts inside a written date, never as a stray number
    ("26 credit hours" is not 2026)."""
    if not check_type(data, "deadline", lambda v: isinstance(v, str), "a string", flags):
        return
    deadline = data.get("deadline")
    if deadline is None:
        return
    try:
        if not ISO_DATE_RE.fullmatch(deadline):
            raise ValueError
        parsed = date.fromisoformat(deadline)
    except ValueError:
        flags.append(f"deadline: expected a YYYY-MM-DD date, got {deadline!r}")
        return
    missing = [
        part
        for part, value in (("year", parsed.year), ("day", parsed.day))
        if float(value) not in text_numbers
    ]
    if missing and parsed not in dates_in(text):
        flags.append(f"deadline: {deadline} {' and '.join(missing)} not found in text")


def validate(raw, source_text, fields=FIELDS):
    """Return (data, flags). data is the parsed answer (unchanged) or None if
    it isn't a JSON object at all. fields: the fields this answer's prompt version
    asks for (FIELDS_V3 for a reused v3 answer, which has no deadline)."""
    flags = []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError, TypeError:
        return None, ["not valid JSON"]
    if not isinstance(data, dict):
        return None, ["answer is not a JSON object"]

    check_keys(data, fields, "", flags)

    # Fields with a fixed list of allowed values.
    check_enum_list(data, "level", LEVELS, flags)
    check_enum_list(data, "audience", AUDIENCES, flags)

    # Free-text fields.
    for field in ("majors", "schools"):
        check_type(data, field, is_string_list, "a list of strings", flags)
    for field in ("county", "city"):
        check_type(data, field, lambda v: isinstance(v, str), "a string", flags)
    check_type(data, "essay_required", lambda v: isinstance(v, bool), "true/false", flags)

    # state must look like a postal code: two capital letters.
    if check_type(data, "state", lambda v: isinstance(v, str), "a string", flags):
        state = data.get("state")
        if state is not None and not re.fullmatch(r"[A-Z]{2}", state):
            flags.append(f"state: expected a two-letter code like TX, got {state!r}")

    # Numbers must be plausible, and must actually appear in the text. If the
    # model reports a GPA of 3.0 but no "3.0" (or "3") is written anywhere, it
    # likely made it up. This is a cheap hallucination check.
    text_numbers = numbers_in(source_text)
    if check_type(data, "min_gpa", is_number, "a number", flags):
        gpa = data.get("min_gpa")
        if gpa is not None:
            low, high = MIN_GPA_RANGE
            if not low < gpa <= high:
                flags.append(f"min_gpa: {gpa} is outside {low}-{high}")
            if float(gpa) not in text_numbers:
                flags.append(f"min_gpa: {gpa} not found in text")
    if check_type(data, "amount", is_number, "a number", flags):
        amount = data.get("amount")
        if amount is not None:
            if amount <= 0:
                flags.append(f"amount: {amount} is not positive")
            if float(amount) not in text_numbers:
                flags.append(f"amount: {amount} not found in text")
    if "deadline" in fields:
        check_deadline(data, text_numbers, flags, source_text)

    # requirements: always an object with exactly the fixed keys.
    requirements = data.get("requirements")
    if not isinstance(requirements, dict):
        if "requirements" in data:
            flags.append(f"requirements: expected an object, got {requirements!r}")
    else:
        check_keys(requirements, REQUIREMENT_KEYS, "requirements: ", flags)
        prefix = "requirements."
        check_type(requirements, "first_gen", lambda v: isinstance(v, bool), "true/false", flags, prefix)
        for field in ("gender", "citizenship"):
            check_type(requirements, field, lambda v: isinstance(v, str), "a string", flags, prefix)
        check_type(requirements, "other", is_string_list, "a list of strings", flags, prefix)

    return data, flags
