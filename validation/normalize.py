"""One spelling per school, major and citizenship status, so filters match.

Each normalize_* function returns the new value; the caller keeps the original
when it changed. Unknown schools and majors are kept (schools as written, majors
lowercased): a missing alias means "add it to the table", never "drop it".
"""

import re

# --- schools ----------------------------------------------------------------------

# canonical name -> other ways it is written. Matching uses school_key(), so case,
# punctuation, "&" vs "and", "Univ." and a leading "The" don't matter.
SCHOOL_ALIASES = {
    "University of Houston": [
        "UH",
        "U of H",
        "Univ. of Houston",
        "University of Houston Main Campus",
        "University of Houston-Main",
    ],
    "University of Houston-Downtown": ["UHD", "UH-Downtown", "UH Downtown"],
    "University of Houston-Clear Lake": ["UHCL", "UH-Clear Lake"],
    "University of Houston-Victoria": ["UHV", "UH-Victoria"],
    "Prairie View A&M University": ["PVAMU", "Prairie View A&M", "Prairie View"],
    "Texas Southern University": ["TSU", "Texas Southern"],
    "Texas State University": [
        "Texas State",
        "TXST",
        "Texas State University-San Marcos",
        "Southwest Texas State University",  # its name until 2003
    ],
    "The University of Texas at San Antonio": ["UTSA", "UT San Antonio"],
    "Sam Houston State University": ["SHSU", "Sam Houston State", "Sam Houston"],
    "Texas Woman's University": ["TWU", "Texas Woman's"],
    "The University of Texas at Austin": ["UT Austin", "UT-Austin"],
    "Texas A&M University": ["TAMU", "Texas A&M"],
    "Rice University": ["Rice"],
    "San Jacinto College": ["San Jac", "San Jacinto Community College", "San Jacinto College District"],
    "Houston Community College": ["HCC"],
    "Lone Star College": ["LSC", "Lone Star College System"],
}

# "TMCF member school(s)" means the TMCF member schools Pathfund covers.
TMCF_MEMBER_SCHOOLS = ["Prairie View A&M University", "Texas Southern University"]

# The UH System campuses: the UH Foundation (source uhf) funds students at all of them.
UH_SYSTEM = [
    "University of Houston",
    "University of Houston-Downtown",
    "University of Houston-Clear Lake",
    "University of Houston-Victoria",
]

# Words that aren't a school by themselves ("any major offered by the University").
# They're dropped from schools and counted in the report; the record may then get its
# source's school (validation/rules.py source_schools).
GENERIC_SCHOOL_KEYS = {"university", "college", "school", "institution", "campus"}


def school_key(name):
    """A loose form for matching: "Univ. of Houston" and "university of houston" agree."""
    key = name.lower().replace("&", " and ")
    key = re.sub(r"\buniv\b\.?", "university", key)
    key = re.sub(r"[-–—/]", " ", key)  # dashes and slashes separate words
    key = re.sub(r"[^\w\s]", "", key)  # drop other punctuation ("woman's" -> "womans")
    key = re.sub(r"\s+", " ", key).strip()
    return re.sub(r"^the ", "", key)


_SCHOOL_LOOKUP = {
    school_key(alias): canonical
    for canonical, aliases in SCHOOL_ALIASES.items()
    for alias in [canonical, *aliases]
}


def canonical_schools(name):
    """The canonical name(s) for one written school name, or None if it isn't in the table."""
    key = school_key(name)
    if "tmcf" in key and "member" in key:
        return list(TMCF_MEMBER_SCHOOLS)
    canonical = _SCHOOL_LOOKUP.get(key)
    return [canonical] if canonical else None


def normalize_schools(schools, unrecognized=None, generic=None):
    """Canonical names, in order, without repeats. Unknown names are kept as written
    (trimmed) and added to `unrecognized` (a Counter) when given. A bare generic word
    like "University" is not a school: it is dropped and added to `generic`."""
    out = []
    for name in schools:
        if school_key(name) in GENERIC_SCHOOL_KEYS:
            if generic is not None:
                generic[name.strip()] += 1
            continue
        found = canonical_schools(name)
        if found is None:
            found = [name.strip()]
            if unrecognized is not None:
                unrecognized[name.strip()] += 1
        out.extend(n for n in found if n not in out)
    return out


# --- majors -----------------------------------------------------------------------

# canonical (lowercase) -> other ways it is written (compared lowercase).
# Every key is a canonical major; GET /majors lists them as the website's choices, so
# add a new major here (with [] if it has no aliases). Only aliases change normalization.
MAJOR_ALIASES = {
    "computer science": ["cs", "comp sci", "compsci", "computer sciences", "computer sci"],
    "mathematics": ["math", "maths"],
    "business administration": ["business admin", "bba"],
    "information technology": ["it", "info tech"],
    "accounting": ["accountancy"],
    "pharmacy": ["pharmd", "pharm.d."],
    "agriculture": [],
    "applied statistics": [],
    "architecture": [],
    "art": [],
    "biology": [],
    "biotechnology": [],
    "business": [],
    "chemical engineering": [],
    "chemistry": [],
    "civil engineering": [],
    "communication studies": [],
    "computer engineering": [],
    "criminal justice": [],
    "data analytics": [],
    "data science": [],
    "economics": [],
    "education": [],
    "electrical engineering": [],
    "engineering": [],
    "engineering technology": [],
    "english": [],
    "finance": [],
    "fine arts": [],
    "geosciences": [],
    "health": [],
    "history": [],
    "interdisciplinary studies": [],
    "kinesiology": [],
    "law": [],
    "management": [],
    "marketing": [],
    "mechanical engineering": [],
    "music": [],
    "nursing": [],
    "physics": [],
    "political science": [],
    "psychology": [],
    "public health": [],
    "social work": [],
    "sociology": [],
    "special education": [],
    "technical communication": [],
    "theatre": [],
}
_MAJOR_LOOKUP = {alias: canonical for canonical, aliases in MAJOR_ALIASES.items() for alias in aliases}
# "College of Pharmacy" -> "pharmacy"; "nursing majors" -> "nursing"
_MAJOR_PREFIX = re.compile(r"^(?:the )?(?:college|school|department|dept\.?) of (?:the )?")
_MAJOR_SUFFIX = re.compile(r" (?:majors?|degrees?|programs?)$")


def normalize_major(major):
    m = re.sub(r"\s+", " ", major.strip().lower())
    m = _MAJOR_SUFFIX.sub("", _MAJOR_PREFIX.sub("", m))
    return _MAJOR_LOOKUP.get(m, m)


def canonical_majors():
    """Every canonical major (the keys of MAJOR_ALIASES), sorted A-Z."""
    return sorted(MAJOR_ALIASES)


def normalize_majors(majors):
    out = []
    for major in majors:
        m = normalize_major(major)
        if m and m not in out:
            out.append(m)
    return out


# --- citizenship --------------------------------------------------------------------

CITIZENSHIP_VALUES = [
    "us_citizen",
    "us_citizen_or_permanent_resident",
    "us_citizen_or_eligible_noncitizen",
    "texas_resident",
    "international",
    "other",
]
_US = re.compile(r"\bu\.?\s?s\.?(?:a\.?)?\b|united states|american")


def normalize_citizenship(text):
    """One of CITIZENSHIP_VALUES. Rules run in order; the first that matches wins.
    A value already in the set is returned unchanged."""
    if text in CITIZENSHIP_VALUES:
        return text
    t = text.lower()
    if "international" in t or re.search(r"\bnon[- ]?u\.?\s?s\b", t) or re.search(r"\bf-?1\b", t):
        return "international"
    if re.search(r"eligible non[- ]?citizen", t) or "fafsa" in t:
        return "us_citizen_or_eligible_noncitizen"
    if "permanent resident" in t or "green card" in t:
        return "us_citizen_or_permanent_resident"
    if "citizen" in t and _US.search(t):
        return "us_citizen"
    if re.search(r"texas resident|resident of texas|tasfa|hb ?1403|daca", t):
        return "texas_resident"
    return "other"


# --- counties -----------------------------------------------------------------------


def normalize_county(county):
    """ "Bexar County" -> "Bexar", so it matches a student who types "Bexar"."""
    return re.sub(r"\s+county$", "", county.strip(), flags=re.IGNORECASE)


# --- one record --------------------------------------------------------------------


def is_flagged(flags, field):
    """True if an extraction flag is about this field (e.g. "schools: expected a list ...")."""
    return any(f.startswith(f"{field}:") for f in flags)


def normalize_eligibility(eligibility, flags, unrecognized=None, generic=None):
    """Return (new eligibility, original values of the fields that changed).
    A flagged field is left exactly as the model gave it (flag, never fix)."""
    out = dict(eligibility)
    requirements = eligibility.get("requirements")
    if isinstance(requirements, dict):
        out["requirements"] = dict(requirements)  # a copy, so the input isn't changed
    original = {}

    def is_str_list(v):
        return isinstance(v, list) and all(isinstance(x, str) for x in v)

    county = eligibility.get("county")
    if isinstance(county, str) and not is_flagged(flags, "county"):
        new = normalize_county(county)
        if new != county:
            out["county"], original["county"] = new, county
    for field, fn in (
        ("schools", lambda v: normalize_schools(v, unrecognized, generic)),
        ("majors", normalize_majors),
    ):
        value = eligibility.get(field)
        if is_str_list(value) and not is_flagged(flags, field):
            new = fn(value)
            if new != value:
                out[field], original[field] = new, value
    citizenship = requirements.get("citizenship") if isinstance(requirements, dict) else None
    if isinstance(citizenship, str) and not is_flagged(flags, "requirements.citizenship"):
        new = normalize_citizenship(citizenship)
        if new != citizenship:
            out["requirements"]["citizenship"], original["requirements.citizenship"] = new, citizenship
    return out, original
