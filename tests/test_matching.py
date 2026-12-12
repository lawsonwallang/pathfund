"""Offline tests for matching.py (the search logic shared by search.py and the API) and
for search.py's printed lines: SQL building, student normalization, profile text,
"why it matches" reasons and "check eligibility" notes. No database."""

from datetime import date

import pytest

import matching
import search

# --- SQL ------------------------------------------------------------------------------


def test_real_search_hides_inactive_and_expired_rows_sample_doesnt():
    real_elig, real_ranked = matching.build_sql("real")
    sample_elig, sample_ranked = matching.build_sql("sample")
    for sql in (real_elig, real_ranked):
        assert "FROM scholarships AS s" in sql
        assert "s.active AND (s.deadline IS NULL OR s.deadline >= %(today)s::date)" in sql
    for sql in (sample_elig, sample_ranked):
        assert "FROM sample_scholarships AS s" in sql and "WHERE true" in sql
    assert "__" not in real_ranked + sample_ranked  # every placeholder filled
    assert "ORDER BY score DESC, key" in real_ranked and "ORDER BY score DESC, id" in sample_ranked


def test_deadline_sort_puts_unknown_deadlines_last():
    _, ranked = matching.build_sql("real", sort="deadline")
    assert "ORDER BY deadline ASC NULLS LAST, score DESC, key" in ranked


@pytest.mark.parametrize("sort", ["amount", "score DESC; DROP TABLE scholarships", "deadline ", "", None])
def test_sort_outside_the_fixed_choices_is_refused(sort):
    with pytest.raises(ValueError, match="sort must be one of"):
        matching.build_sql("real", sort=sort)


def test_every_sort_choice_builds_from_fixed_text_only():
    for sort in matching.ORDERS:
        _, ranked = matching.build_sql("real", sort=sort)
        assert f"ORDER BY {matching.ORDERS[sort].replace('__TIE__', 'key')}" in ranked


def test_sample_table_sorts_only_by_relevance():
    with pytest.raises(ValueError, match="only be sorted by relevance"):
        matching.build_sql("sample", sort="deadline")


def test_majors_rule_takes_a_list():
    _, ranked = matching.build_sql("real")
    assert "cardinality(%(majors)s::text[]) > 0" in ranked and "%(major)s" not in ranked


# --- normalizing the student ------------------------------------------------------------


def test_student_names_use_the_same_aliases_as_scholarships():
    student = matching.normalize_student(
        {"school": "UH", "majors": ["CS", "Math", "cs"], "county": "Harris County", "state": "tx"}
    )
    assert student["school"] == "University of Houston"
    assert student["majors"] == ["computer science", "mathematics"]  # aliases, no repeats
    assert student["county"] == "Harris" and student["state"] == "TX"


def test_unknown_school_kept_generic_or_blank_school_dropped():
    assert matching.normalize_school(" Sample: Some College of Testing ") == "Sample: Some College of Testing"
    assert matching.normalize_school("University") is None
    assert matching.normalize_school("  ") is None and matching.normalize_school(None) is None
    # "TMCF member schools" names two schools, not one: kept as written.
    assert matching.normalize_school("TMCF member schools") == "TMCF member schools"


def test_blank_text_becomes_none_and_input_is_not_changed():
    raw = {"city": "  ", "majors": None, "about": "Sample: about me"}
    student = matching.normalize_student(raw)
    assert student["city"] is None and student["majors"] == [] and student["school"] is None
    assert raw == {"city": "  ", "majors": None, "about": "Sample: about me"}


# --- profile text -------------------------------------------------------------------------


def test_profile_text_prefers_about_then_builds_from_fields():
    assert matching.profile_text({"about": "Sample: first gen coder"}) == "Sample: first gen coder"
    built = matching.profile_text(
        {
            "level": "undergraduate",
            "majors": ["computer science"],
            "school": "University of Houston",
            "city": "Houston",
            "state": "TX",
        }
    )
    assert built == "undergraduate computer science student at University of Houston in Houston, TX"
    assert matching.profile_text({}) == "student"


# --- why it matches / check eligibility ----------------------------------------------------


def row(**overrides):
    base = {
        "schools": [],
        "schools_source": None,
        "majors": [],
        "level": [],
        "min_gpa": None,
        "city": None,
        "county": None,
        "state": None,
        "requirements": {},
        "notes": [],
        "citizenship": None,
    }
    return {**base, **overrides}


STUDENT = {
    "school": "University of Houston",
    "majors": ["computer science"],
    "level": "undergraduate",
    "gpa": 3.1,
    "city": "Houston",
    "county": "Harris",
    "state": "TX",
    "first_gen": True,
}


def test_why_lists_each_confirmed_match():
    r = row(
        schools=["University of Houston"],
        schools_source="source",
        majors=["computer science", "math"],
        level=["undergraduate"],
        min_gpa=3.0,
        city="Houston",
        state="TX",
        requirements={"first_gen": True, "other": ["Sample: 12 hours"]},
    )
    assert matching.why_it_matches(r, STUDENT) == [
        "for students at your school, University of Houston (inferred from where it's listed)",
        "for computer science majors",
        "open to undergraduate students",
        "your GPA meets the 3 minimum",
        "in your city: Houston",
        "in your state: TX",
        "for first-generation students",
    ]


def test_why_skips_restrictions_the_student_left_blank():
    r = row(min_gpa=3.0, city="Houston", requirements={"gender": "female"})
    assert matching.why_it_matches(r, {}) == [
        "no school, major or location limits; ranked by how well it fits your profile"
    ]
    assert matching.why_it_matches(r, {"gender": "female"}) == ["for female students"]


def test_check_notes_puts_citizenship_first_in_the_original_wording():
    r = row(notes=['requires gender = "female"', "also requires: Sample: 12 hours"], citizenship="us_citizen")
    assert matching.check_notes(r) == [
        "citizenship us_citizen",
        'requires gender = "female"',
        "also requires: Sample: 12 hours",
    ]
    assert matching.check_notes(row()) == []


# --- search.py printed lines ---------------------------------------------------------------


def test_describe_real_and_sample_results():
    real = {
        "amount_text": "$1,000",
        "deadline": date(2027, 3, 1),
        "apply_url": None,
        "url": "https://sample.example.com/1",
        "schools": [],
    }
    assert search.describe(real) == ["$1,000 | 2027-03-01 | https://sample.example.com/1"]
    assert search.describe({"eligibility": "Sample: text"}) == ["Sample: text"]


def test_describe_says_when_schools_were_inferred():
    r = {
        "amount_text": None,
        "deadline": None,
        "apply_url": None,
        "url": "https://sample.example.com/1",
        "schools": ["Prairie View A&M University"],
        "schools_source": "source",
    }
    assert (
        search.describe(r)[1]
        == "for students at: Prairie View A&M University (inferred from where it's listed)"
    )
    assert (
        search.describe({**r, "schools_source": "text"})[1] == "for students at: Prairie View A&M University"
    )
