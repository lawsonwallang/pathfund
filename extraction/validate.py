"""Check one raw LLM answer against the schema and our allowed values.

The rule: flag, never fix. The answer is returned exactly as the model gave it,
with a list of human-readable flags describing every problem found. An empty
list means the answer passed every check (not that it is correct; accuracy is
measured against your hand labels).
"""

import json
import re

from extraction.base import AUDIENCES, FIELDS, LEVELS, REQUIREMENT_KEYS

MIN_GPA_RANGE = (0, 5)  # some schools use a 5-point scale, so don't reject 4.x-5.0
NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers_in(text):
    """Every number written in the text, commas removed: "$1,500.00 and 2.8" -> {1500.0, 2.8}."""
    found = set()
    for match in NUMBER_RE.findall(text):
        try:
            found.add(float(match.replace(",", "")))
        except ValueError:
            pass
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


def validate(raw, source_text):
    """Return (data, flags). data is the parsed answer (unchanged) or None if
    it isn't a JSON object at all."""
    flags = []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None, ["not valid JSON"]
    if not isinstance(data, dict):
        return None, ["answer is not a JSON object"]

    check_keys(data, FIELDS, "", flags)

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
