"""Request and response shapes for the API. Pydantic checks every request against
these before any code runs, and FastAPI answers 422 with the reason when one fails."""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints


def _blank_to_none(value):
    """ "" or "   " means "not given", like a missing field."""
    return None if isinstance(value, str) and not value.strip() else value


def _text(max_length):
    """An optional trimmed string of at most max_length characters; blank becomes None."""
    # The limits apply to the string only; None (not given) passes as is.
    text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=max_length)]
    return Annotated[text | None, BeforeValidator(_blank_to_none)]


Major = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
StateCode = Annotated[
    Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{2}$")] | None,
    BeforeValidator(_blank_to_none),
]


class StudentProfile(BaseModel):
    """A student's profile. Every field is optional: a blank field never excludes a
    scholarship (see matching.py). Names may be written loosely ("UH", "CS"); they are
    normalized with the same alias tables validation uses for scholarships."""

    model_config = ConfigDict(extra="forbid")  # a typo like "gpaa" is an error, not ignored

    school: _text(200) = None
    level: Literal["undergraduate", "graduate"] | None = None  # current university students only
    majors: list[Major] = Field(default_factory=list, max_length=10)
    gpa: float | None = Field(default=None, ge=0, le=5)  # some schools use a 5-point scale
    city: _text(100) = None
    county: _text(100) = None
    state: StateCode = None  # two letters, e.g. "TX"
    first_gen: bool | None = None
    gender: _text(50) = None
    about: _text(2000) = None  # free text, embedded for ranking


class ScholarshipResult(BaseModel):
    """One ranked match."""

    key: str
    name: str
    amount: float | None
    amount_text: str | None
    deadline: date | None
    url: str
    apply_url: str | None
    score: float  # similarity + local boost; higher ranks first
    similarity: float  # how closely it fits the profile text (cosine similarity)
    locality: Literal["school", "city", "county", "state", "national"]
    why: list[str]  # plain-language reasons it fits
    check_eligibility: list[str]  # what the student should confirm themselves
    open_to_all_majors: bool  # the scholarship lists no major restriction


class Majors(BaseModel):
    """The majors a profile can choose from: the canonical names matching compares against."""

    majors: list[str]


class MatchResponse(BaseModel):
    """Ranked matches, plus how many visible scholarships the student is eligible for."""

    sort: Literal["relevance", "deadline"]
    eligible_count: int
    total_count: int
    results: list[ScholarshipResult]


class ScholarshipDetail(BaseModel):
    """Everything stored about one scholarship (minus its embedding)."""

    key: str
    source: str
    name: str
    description: str
    url: str
    apply_url: str | None
    amount: float | None
    amount_text: str | None
    deadline: date | None
    deadline_source: str | None
    level: list[str]
    majors: list[str]
    schools: list[str]
    schools_source: str | None
    audience: list[str]
    min_gpa: float | None
    citizenship: str | None
    state: str | None
    county: str | None
    city: str | None
    requirements: dict
    active: bool  # False: no longer listed at its source (match never shows it)
    expired: bool  # True: deadline has passed (match never shows it)


class Health(BaseModel):
    """Service status."""

    status: Literal["ok"]
    database: Literal["ok"]
    active_scholarships: int  # live: active, and the deadline is today or later (or unknown)
    sources: int  # sources with at least one live scholarship
    live_by_source: dict[str, int]  # live scholarships per source id; a source with none is absent
    last_updated: datetime | None  # latest last_seen_at (the last load); None if the table is empty
    model: str
