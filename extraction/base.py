"""What every extractor shares: the allowed values, the output schema, the prompt,
and how a scraped record is turned into the text the model reads.

Any provider (Gemini now, maybe Ollama later) gets the same prompt and the same
schema, so their answers can be compared and validated the same way.
"""

import copy
from typing import Protocol

# Bump this whenever PROMPT or SCHEMA changes. It is part of the cache key, so a
# new version means fresh answers instead of old answers to a different question.
# v2: audience enrollment signals, college-only GPA, institutions-only schools.
# v3: GPA is high school only when the text says so; never infer level from the type of school.
# v4: v3 plus a "deadline" field (application deadline as YYYY-MM-DD).
PROMPT_VERSION = "v4"
# The full run reuses v3 answers it already paid for (see extract.py); these rebuild
# their exact cache keys and check them against the v3 field list.
PREVIOUS_VERSION = "v3"

LEVELS = ["community_college", "undergraduate", "graduate"]
AUDIENCES = ["current_student", "high_school_senior", "incoming_freshman", "faculty_staff"]


def _nullable(json_type):
    """A field that is either the given type or null ("not stated")."""
    return {"type": [json_type, "null"]}


def _nullable_list(items):
    return {"type": ["array", "null"], "items": items}


REQUIREMENT_KEYS = ["first_gen", "gender", "citizenship", "other"]

# The fixed shape of one answer, written as JSON Schema. Gemini is told to follow
# it exactly (structured output), and validate.py checks it again afterwards.
# SCHEMA_V3 must never change: it is part of every v3 answer's cache key.
SCHEMA_V3 = {
    "type": "object",
    "properties": {
        "level": _nullable_list({"type": "string", "enum": LEVELS}),
        "majors": _nullable_list({"type": "string"}),
        "min_gpa": _nullable("number"),
        "state": _nullable("string"),
        "county": _nullable("string"),
        "city": _nullable("string"),
        "schools": _nullable_list({"type": "string"}),
        "requirements": {
            "type": "object",
            "properties": {
                "first_gen": _nullable("boolean"),
                "gender": _nullable("string"),
                "citizenship": _nullable("string"),
                "other": _nullable_list({"type": "string"}),
            },
            "required": REQUIREMENT_KEYS,
            "additionalProperties": False,
        },
        "amount": _nullable("number"),
        "essay_required": _nullable("boolean"),
        "audience": _nullable_list({"type": "string", "enum": AUDIENCES}),
    },
    "required": [
        "level",
        "majors",
        "min_gpa",
        "state",
        "county",
        "city",
        "schools",
        "requirements",
        "amount",
        "essay_required",
        "audience",
    ],
    "additionalProperties": False,
}
FIELDS_V3 = list(SCHEMA_V3["required"])

# v4 = v3 plus "deadline", added last so the answer's other fields keep their order.
SCHEMA = copy.deepcopy(SCHEMA_V3)
SCHEMA["properties"]["deadline"] = _nullable("string")
SCHEMA["required"].append("deadline")

FIELDS = SCHEMA["required"]

# PROMPT_V3 must never change either (kept for reference and tests); PROMPT adds the deadline rule.
PROMPT_V3 = """You read the listing text of one scholarship and report its eligibility facts as JSON.

The most important rule: use only what the text states. If something is not stated, return null.
Never guess, and never infer from the scholarship's name, the school hosting the listing, or what is typical.

Fields:
- level: which kinds of college students may apply, from: community_college (two-year college),
  undergraduate (four-year university), graduate. Use only levels the text states (for example
  "undergraduate", "graduate students", "juniors and seniors"). Never infer level from the type of
  school: a college or university being named is not a level. null if not stated.
- majors: required fields of study, as written in the text. null if open to all majors or not stated.
- min_gpa: the minimum GPA required, as a number. Treat a GPA as college GPA unless the text explicitly
  says "high school". Only for an explicit high school GPA, leave min_gpa null and put that requirement
  in requirements.other. null if no GPA is stated.
- state: two-letter US state code if applicants must live in or attend school in that state. null if not stated.
- county, city: required county or city of residence or attendance. null if not stated.
- schools: institutions the applicant must attend or have attended: a university or college as a whole
  (for example "University of Houston" or "San Jacinto College"), not a campus of one, and not a college,
  school or department inside one (such as "College of Pharmacy" or "Moores School of Music"); those go
  in majors if they describe a field of study. null if not stated.
- requirements.first_gen: true only if the applicant must be a first-generation college student. Otherwise null.
- requirements.gender: required gender, if any. Otherwise null.
- requirements.citizenship: required citizenship or residency status (for example "U.S. citizen"). Otherwise null.
- requirements.other: other stated eligibility conditions not covered above, as short phrases
  (for example "enrolled in 12 or more hours", "parent is an alumnus"). null if none.
- amount: the award in US dollars, only if the text clearly states one single amount. null for "varies",
  ranges, or several different amounts.
- essay_required: true if an essay or personal statement is required, false if the text says none is
  required, null if not stated.
- audience: who may apply, any of: current_student (already enrolled in college), high_school_senior,
  incoming_freshman (newly admitted first-year), faculty_staff (employees).
  Clear enrollment signals mean current_student: a minimum credit hour requirement, a college GPA
  requirement, a class standing (freshman, sophomore, junior, senior), or being enrolled at or a student
  of a named school. Use incoming_freshman or high_school_senior only when the text says so.
  A transfer student is not an incoming freshman. null if none of these is stated.

Scholarship listing:
"""  # noqa: E501 - the prompt text must never be rewrapped (cache keys)

DEADLINE_RULE = """- deadline: the application deadline as a date in YYYY-MM-DD form, only if the text states one with a
  year (for example "Deadline: March 8, 2027" -> "2027-03-08"). If the text gives several dates, use the
  application deadline, not award, notification, interview or event dates. null if no application
  deadline with a year is stated.
"""  # noqa: E501 - the prompt text must never be rewrapped (cache keys)

PROMPT = PROMPT_V3.replace("\nScholarship listing:\n", DEADLINE_RULE + "\nScholarship listing:\n")
assert PROMPT != PROMPT_V3  # the replace above must have found its anchor


def record_text(record):
    """The text the model reads for one scraped record: name, award, description,
    and any extra fields (supplemental questions often mention essays)."""
    parts = [f"Name: {record.get('name') or ''}"]
    if record.get("amount_text"):
        parts.append(f"Award: {record['amount_text']}")
    # The listing blurb is a cut-off copy of the description; use it only as a fallback.
    description = record.get("description") or record.get("summary") or ""
    parts.append(f"Description:\n{description}")
    for label, value in (record.get("extra_fields") or {}).items():
        parts.append(f"{label}:\n{value}")
    return "\n\n".join(parts)


class Extractor(Protocol):
    """Anything with a `name` and an `extract` method can be an extractor.

    `name` identifies provider + model (e.g. "gemini:gemini-3.8-flash"); it goes
    into the cache key and the output file. `extract` takes record text and
    returns the model's raw JSON text, unparsed; validate.py does the checking.
    """

    name: str

    def extract(self, text: str) -> str: ...


class ExtractionFailed(Exception):
    """This record could not be extracted (after retries). The run continues."""


class DailyQuotaExceeded(Exception):
    """The provider's daily limit is used up. The run stops; cached work is kept."""
