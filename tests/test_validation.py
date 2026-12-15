"""Validation slice: drop rules, deadline order, normalization, dedupe, report.
Offline: Sample: records written to tmp_path, never real scraped data."""

import json
from collections import Counter
from datetime import date

import pytest

import validate_clean
from validation.normalize import (
    UH_SYSTEM,
    canonical_schools,
    normalize_citizenship,
    normalize_county,
    normalize_eligibility,
    normalize_majors,
    normalize_schools,
)
from validation.rules import (
    SOURCE_SCHOOLS,
    audience_reason,
    cross_source_key,
    dedupe,
    drop_reason,
    level_reason,
    name_key,
    resolve_deadline,
    source_schools,
    study_at_schools,
)

TODAY = date(2026, 12, 11)


def eligibility(**overrides):
    answer = {
        "level": ["undergraduate"],
        "majors": None,
        "min_gpa": None,
        "state": None,
        "county": None,
        "city": None,
        "schools": None,
        "requirements": {"first_gen": None, "gender": None, "citizenship": None, "other": None},
        "amount": None,
        "essay_required": None,
        "audience": ["current_student"],
    }
    answer.update(overrides)
    return answer


def scraped(n, source="pvamu", name=None, **overrides):
    record = {
        "name": name or f"Sample: Award {n}",
        "url": f"https://{source}.example.com/opportunities/{n}",
        "section": "main",
        "description": f"Sample: description {n}.",
        "summary": None,
        "amount": None,
        "amount_text": None,
        "deadline": None,
        "deadline_text": None,
        "listing_status": "open",
        "extra_fields": {},
    }
    record.update(overrides)
    return record


def extracted(source, record, output="default", flags=()):
    return {
        "key": f"{source}:{record['url']}",
        "source": source,
        "name": record["name"],
        "url": record["url"],
        "output": eligibility() if output == "default" else output,
        "flags": list(flags),
    }


def run_clean(pairs, order=("pvamu", "tsu", "tmcf", "shsu")):
    """pairs: (source, scraped record, output or "default", flags)."""
    results, by_key = [], {}
    for source, record, output, flags in pairs:
        result = extracted(source, record, output, flags)
        results.append(result)
        by_key[result["key"]] = record
    return validate_clean.clean(results, by_key, TODAY, list(order))


def one(record, output="default", flags=(), source="pvamu"):
    return run_clean([(source, record, output, flags)])


# --- drop rules ----------------------------------------------------------------------


def test_failed_extraction_is_dropped():
    kept, dropped, _ = one(scraped(1), output=None, flags=["extraction_failed: 503"])
    assert not kept and dropped[0]["reason"] == "extraction_failed"
    assert dropped[0]["flags"] == ["extraction_failed: 503"]


@pytest.mark.parametrize(
    "audience",
    [
        ["high_school_senior"],
        ["incoming_freshman"],
        ["high_school_senior", "incoming_freshman"],
        ["faculty_staff"],
    ],
)
def test_not_current_students_is_dropped(audience):
    assert audience_reason(eligibility(audience=audience)) == "not_current_students"


@pytest.mark.parametrize(
    "audience",
    [
        None,
        [],
        ["current_student"],
        ["current_student", "incoming_freshman"],
        ["current_student", "faculty_staff"],
    ],
)
def test_current_or_unknown_audience_is_kept(audience):
    assert audience_reason(eligibility(audience=audience)) is None


def test_community_college_only_is_dropped_but_mixed_or_unknown_level_kept():
    assert level_reason(eligibility(level=["community_college"])) == "community_college_only"
    assert level_reason(eligibility(level=["community_college", "undergraduate"])) is None
    assert level_reason(eligibility(level=None)) is None


def test_deadline_passed_today_future_and_unknown():
    def reason(deadline):
        return drop_reason({}, eligibility(), deadline, TODAY)

    assert reason(date(2026, 12, 10)) == "deadline_passed"
    assert reason(TODAY) is None  # due today is still open
    assert reason(date(2027, 1, 1)) is None
    assert reason(None) is None  # unknown deadlines are kept


def test_ended_listing_is_dropped():
    _, dropped, _ = one(scraped(1, listing_status="ended"))
    assert dropped[0]["reason"] == "ended"


@pytest.mark.parametrize(
    "name",
    [
        "Bold.org Undergraduate Scholarships",
        "Fastweb",
        "Scholarships.com",
        "CareerOneStop Scholarship Finder",
        "College Greenlight",
        "StudentScholarships.Org",
        "StudentScholarshipSearch",
        "Peterson’s College Prep Scholarships",  # curly apostrophe
        "Best Colleges - Sample: Scholarships for Students",
        "Study.com - Sample: Scholarships",
        "Access Scholarships",
    ],
)
def test_scholarship_directories_are_dropped(name):
    kept, dropped, stats = one(scraped(1, name=name, section="external"))
    assert not kept and dropped[0]["reason"] == "directory_not_scholarship"
    assert stats["reasons"]["directory_not_scholarship"] == 1


@pytest.mark.parametrize("name", ["Sample: Student Scholarship Award", "Sample: Best College Essay Prize"])
def test_award_names_that_only_look_like_directories_are_kept(name):
    kept, _, _ = one(scraped(1, name=name))
    assert len(kept) == 1


def test_first_matching_reason_wins():
    record = scraped(1, deadline="2020-01-01")
    _, dropped, _ = one(record, output=eligibility(audience=["high_school_senior"]))
    assert dropped[0]["reason"] == "not_current_students"


# --- deadline order ----------------------------------------------------------------------


def test_deadline_order_scraped_then_extracted_then_text():
    text = {"description": "Sample: Deadline: March 8, 2024"}
    assert resolve_deadline({"deadline": "2027-02-01", **text}, eligibility(deadline="2027-03-01")) == (
        date(2027, 2, 1),
        "scraped",
        None,
    )
    assert resolve_deadline(text, eligibility(deadline="2027-03-01")) == (date(2027, 3, 1), "extracted", None)
    assert resolve_deadline(text, eligibility()) == (date(2024, 3, 8), "text", None)
    assert resolve_deadline({"description": "Sample: no date here"}, eligibility()) == (None, None, None)


def test_text_deadline_formats_and_deadline_text_field():
    found = resolve_deadline({"description": "Sample: Award $1,000. Deadline: May 1, 2027, 11:59 p.m."}, None)
    assert found[:2] == (date(2027, 5, 1), "text")
    found = resolve_deadline({"deadline_text": "Sample: deadline - Jan. 5, 2027"}, None)
    assert found[:2] == (date(2027, 1, 5), "text")


def test_several_text_deadlines_are_not_guessed():
    deadline, source, note = resolve_deadline(
        {"description": "Sample: Deadline: March 8, 2027. Second round deadline: April 9, 2027."}, None
    )
    assert deadline is None and source is None and "2027-03-08, 2027-04-09" in note


def test_text_deadline_drops_a_stale_one_liner_and_records_the_source():
    record = scraped(
        1, source="tsu", description="Sample: TMCF | Award (Undergraduate) – Deadline: March 8, 2024"
    )
    _, dropped, stats = one(record, source="tsu")
    assert dropped[0]["reason"] == "deadline_passed"
    assert dropped[0]["deadline"] == "2024-03-08" and dropped[0]["deadline_source"] == "text"
    assert stats["deadline_sources"]["text"] == 1


# --- normalization ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "written", ["UH", "Univ. of Houston", "university of houston", "U of H", "The University of Houston"]
)
def test_school_aliases(written):
    assert canonical_schools(written) == ["University of Houston"]


def test_school_aliases_keep_campuses_apart():
    assert canonical_schools("UH-Downtown") == ["University of Houston-Downtown"]
    assert canonical_schools("Prairie View A and M") == ["Prairie View A&M University"]


@pytest.mark.parametrize("written", ["TMCF member school", "TMCF member schools", "a TMCF-member school"])
def test_tmcf_member_schools_map_to_both(written):
    assert canonical_schools(written) == ["Prairie View A&M University", "Texas Southern University"]


def test_unknown_school_kept_as_written_and_counted_and_repeats_removed():
    unknown = Counter()
    out = normalize_schools(
        ["Sample Institute ", "PVAMU", "Prairie View A&M University", "TMCF member schools"], unknown
    )
    assert out == ["Sample Institute", "Prairie View A&M University", "Texas Southern University"]
    assert unknown == Counter({"Sample Institute": 1})


def test_major_aliases_and_prefixes():
    assert normalize_majors(
        ["CS", "Comp Sci", "College of Pharmacy", "Nursing majors", "Sample Studies"]
    ) == ["computer science", "pharmacy", "nursing", "sample studies"]


@pytest.mark.parametrize(
    "text, value",
    [
        ("U.S. citizen", "us_citizen"),
        ("Must be a United States citizen", "us_citizen"),
        ("U.S. citizen or permanent resident", "us_citizen_or_permanent_resident"),
        ("US citizen or eligible non-citizen", "us_citizen_or_eligible_noncitizen"),
        ("Must be eligible to file a FAFSA", "us_citizen_or_eligible_noncitizen"),
        ("Texas resident", "texas_resident"),
        ("Texas resident (TASFA eligible)", "texas_resident"),
        ("International students only", "international"),
        ("Sample: citizen of another planet", "other"),
        ("us_citizen", "us_citizen"),
    ],
)
def test_citizenship_fixed_set(text, value):
    assert normalize_citizenship(text) == value


def test_normalize_keeps_originals_and_skips_flagged_fields():
    elig = eligibility(
        schools=["UH"],
        majors=["CS"],
        requirements={"first_gen": None, "gender": None, "citizenship": "U.S. citizen", "other": None},
    )
    out, original = normalize_eligibility(elig, flags=["majors: Sample flag"])
    assert out["schools"] == ["University of Houston"] and out["majors"] == ["CS"]  # flagged: untouched
    assert out["requirements"]["citizenship"] == "us_citizen"
    assert original == {"schools": ["UH"], "requirements.citizenship": "U.S. citizen"}
    assert elig["schools"] == ["UH"]  # the input isn't changed


def test_normalize_leaves_a_malformed_requirements_alone():
    out, original = normalize_eligibility(
        eligibility(requirements="Sample text"), flags=["requirements: expected an object, got 'Sample text'"]
    )
    assert out["requirements"] == "Sample text" and original == {}


def test_kept_records_keep_their_flags():
    kept, _, stats = one(
        scraped(1),
        output=eligibility(state="Texas", schools=["UH"]),
        flags=["state: expected a two-letter code like TX, got 'Texas'"],
    )
    assert kept[0]["eligibility"]["state"] == "Texas" and kept[0]["flags"]
    assert stats["normalized"]["schools"] == 1


# --- dedupe ----------------------------------------------------------------------------


def test_name_keys():
    assert name_key("2027-2028 TMCF | McDonald’s Award") == "tmcf | mcdonald's award"
    assert cross_source_key("TMCF | McDonald's Award (Undergraduate and MBA)") == "tmcf | mcdonald's award"
    assert cross_source_key("Sample: Award (3 iterations)") == "sample: award (3 iterations)"


def test_within_source_duplicate_keeps_the_more_complete_record():
    thin = scraped(1, name="Sample: Transfer Award")
    full = scraped(2, name="Sample: transfer  award", deadline="2027-03-01", amount=1000)
    kept, dropped, stats = run_clean([("pvamu", thin, "default", []), ("pvamu", full, "default", [])])
    assert [r["url"] for r in kept] == [full["url"]]
    assert kept[0]["duplicates_dropped"] == [f"pvamu:{thin['url']}"]
    assert dropped[0]["reason"] == "duplicate" and dropped[0]["duplicate_of"] == f"pvamu:{full['url']}"
    assert stats["duplicates"]["within_source"] == 1


def test_school_one_liner_and_national_listing_merge_across_sources():
    one_liner = scraped(
        1,
        source="tsu",
        name="TMCF | Sample Award (Undergraduate)",
        description="TMCF | Sample Award (Undergraduate)",
    )
    national = scraped(
        2,
        source="tmcf",
        name="2027-2028 TMCF | Sample Award",
        deadline="2027-04-23",
        description="Sample: the full listing with requirements and dates.",
    )
    kept, dropped, stats = run_clean([("tsu", one_liner, "default", []), ("tmcf", national, "default", [])])
    assert [r["source"] for r in kept] == ["tmcf"]
    assert dropped[0]["source"] == "tsu" and dropped[0]["duplicate_scope"] == "across_sources"
    assert stats["duplicates"]["across_sources"] == 1


def test_same_name_at_two_universities_is_two_awards():
    a = scraped(1, source="pvamu", name="Sample: Chemistry Scholarship")
    b = scraped(2, source="shsu", name="Sample: Chemistry Scholarship")
    kept, dropped, _ = run_clean([("pvamu", a, "default", []), ("shsu", b, "default", [])])
    assert len(kept) == 2 and not dropped


def test_national_listing_not_merged_when_two_schools_share_the_name():
    records = [
        (s, scraped(i, source=s, name="Sample: Shared Award"), "default", [])
        for i, s in enumerate(["pvamu", "shsu", "tmcf"])
    ]
    kept, dropped, _ = run_clean(records)
    assert len(kept) == 3 and not dropped


def test_unlisted_source_is_never_merged_with_a_school():
    kept, _ = dedupe(
        [
            {"key": "a", "source": "newschool", "name": "Sample: X", "description": ""},
            {"key": "b", "source": "pvamu", "name": "Sample: X", "description": ""},
        ],
        ["pvamu"],
    )
    assert len(kept) == 2


# --- the run: files and report -----------------------------------------------------------


def write_data(tmp_path, scraped_by_source, results):
    (tmp_path / "scraped").mkdir()
    (tmp_path / "sources.json").write_text(json.dumps([{"id": s} for s in scraped_by_source]))
    for source, records in scraped_by_source.items():
        (tmp_path / "scraped" / f"{source}.json").write_text(json.dumps({"scholarships": records}))
    path = tmp_path / "all.json"
    path.write_text(json.dumps({"records": results}))
    return path


def test_run_writes_files_and_reports_per_source_and_reason(tmp_path, capsys):
    pv = [scraped(1), scraped(2), scraped(3), scraped(4)]
    tsu = [scraped(5, source="tsu", description="Sample: Deadline: March 8, 2024")]
    results = [
        extracted("pvamu", pv[0]),
        extracted("pvamu", pv[1], output=eligibility(level=["community_college"])),
        extracted("pvamu", pv[2], output=None, flags=["extraction_failed: 503"]),
        extracted("tsu", tsu[0]),
    ]
    path = write_data(tmp_path, {"pvamu": pv, "tsu": tsu}, results)
    kept, dropped, _ = validate_clean.run(path, data_dir=tmp_path, today=TODAY)

    clean = json.loads((tmp_path / "clean" / "scholarships.json").read_text())
    assert [r["key"] for r in clean["records"]] == [f"pvamu:{pv[0]['url']}"] and clean[
        "run_date"
    ] == "2026-12-11"
    reasons = {
        r["key"].split("/")[-1]: r["reason"]
        for r in json.loads((tmp_path / "clean" / "dropped.json").read_text())["records"]
    }
    assert reasons == {"2": "community_college_only", "3": "extraction_failed", "5": "deadline_passed"}
    report = (tmp_path / "clean" / "report.txt").read_text()
    assert report.strip() in capsys.readouterr().out
    pvamu_row = next(line.split() for line in report.splitlines() if line.strip().startswith("pvamu"))
    assert pvamu_row[1:4] == ["3", "1", "2"]  # extracted, kept, dropped
    assert pvamu_row[-1] == "1"  # record 4: not extracted yet
    assert "Deadlines from: scraped field 0, extraction 0, text 1, unknown 3" in report


def test_extracted_record_without_scraped_record_is_dropped_not_guessed(tmp_path):
    gone = scraped(9)
    path = write_data(tmp_path, {"pvamu": []}, [extracted("pvamu", gone)])
    kept, dropped, _ = validate_clean.run(path, data_dir=tmp_path, today=TODAY)
    assert not kept and dropped[0]["reason"] == "no_scraped_record"


def test_missing_extraction_file_is_a_clear_error_and_writes_nothing(tmp_path):
    with pytest.raises(SystemExit, match="extract.py --all"):
        validate_clean.run(tmp_path / "nope.json", data_dir=tmp_path, today=TODAY)
    assert not (tmp_path / "clean").exists()


# --- the model's deadline (prompt v4) ------------------------------------------------


def test_model_deadline_is_used_after_the_scraped_field_and_before_text():
    text = {"description": "Sample: Deadline: March 8, 2027"}
    assert resolve_deadline({"deadline": "2027-02-01", **text}, eligibility(deadline="2027-03-08"))[:2] == (
        date(2027, 2, 1),
        "scraped",
    )
    assert resolve_deadline(text, eligibility(deadline="2027-03-09"))[:2] == (date(2027, 3, 9), "extracted")


def test_flagged_model_deadline_is_not_used_and_is_noted():
    text = {"description": "Sample: Deadline: March 8, 2027"}
    flags = ["deadline: 2026-01-09 year and day not found in text"]
    deadline, source, note = resolve_deadline(text, eligibility(deadline="2026-01-09"), flags)
    assert (deadline, source) == (date(2027, 3, 8), "text")  # falls through to the text
    assert "model deadline '2026-01-09' not used: flagged" in note


def test_flagged_model_deadline_never_drops_a_record():
    record = scraped(1, description="Sample: no dates.")
    kept, _, _ = one(
        record,
        output=eligibility(deadline="2020-01-01"),
        flags=["deadline: 2020-01-01 year and day not found in text"],
    )
    assert kept and kept[0]["deadline"] is None


# --- implicit source schools, county, generic school names --------------------------------


def test_county_suffix_is_stripped():
    assert normalize_county("Bexar County") == "Bexar"
    assert normalize_county("Fort Bend county ") == "Fort Bend"
    assert normalize_county("Harris") == "Harris"
    assert normalize_county("County") == "County"  # nothing left to strip to


def test_county_normalized_with_original_kept_unless_flagged():
    out, original = normalize_eligibility(eligibility(county="Bexar County"), flags=[])
    assert out["county"] == "Bexar" and original["county"] == "Bexar County"
    out, original = normalize_eligibility(eligibility(county="Bexar County"), flags=["county: Sample flag"])
    assert out["county"] == "Bexar County" and "county" not in original


def test_bare_university_is_not_a_school():
    generic, unknown = Counter(), Counter()
    assert normalize_schools(["University", "the University", "UH"], unknown, generic) == [
        "University of Houston"
    ]
    assert generic == Counter({"University": 1, "the University": 1}) and not unknown


@pytest.mark.parametrize(
    "source, expected",
    [
        ("pvamu", ["Prairie View A&M University"]),
        ("tsu", ["Texas Southern University"]),
        ("uhd", ["University of Houston-Downtown"]),
        ("utexas", ["The University of Texas at Austin"]),
        ("uhf", UH_SYSTEM),
        ("tmcf", ["Prairie View A&M University", "Texas Southern University"]),
    ],
)
def test_source_school_is_inferred_when_the_text_names_none(source, expected):
    assert source_schools(source, "main", eligibility(schools=None)) == expected
    assert source_schools(source, "flexible", eligibility(schools=[])) == expected


def test_uhf_covers_the_whole_uh_system():
    assert SOURCE_SCHOOLS["uhf"] == [
        "University of Houston",
        "University of Houston-Downtown",
        "University of Houston-Clear Lake",
        "University of Houston-Victoria",
    ]


def test_no_source_school_for_external_section_or_non_university_source_or_flags():
    assert source_schools("pvamu", "external", eligibility(schools=None)) is None
    assert source_schools("ghcf", "main", eligibility(schools=None)) is None
    assert source_schools("newsource", "main", eligibility(schools=None)) is None
    assert source_schools("pvamu", "main", eligibility(schools=None), ["schools: Sample flag"]) is None


def test_extracted_schools_always_win():
    assert source_schools("pvamu", "main", eligibility(schools=["Texas Southern University"])) is None


def test_clean_marks_where_schools_came_from():
    records = [
        ("pvamu", scraped(1), eligibility(schools=None), []),
        ("pvamu", scraped(2), eligibility(schools=["Rice"]), []),
        ("pvamu", scraped(3, section="external"), eligibility(schools=None), []),
        ("pvamu", scraped(4), eligibility(schools=["University"]), []),
    ]
    kept, _, stats = run_clean(records)
    by_n = {r["url"].rsplit("/", 1)[1]: r for r in kept}
    assert by_n["1"]["eligibility"]["schools"] == ["Prairie View A&M University"]
    assert by_n["1"]["schools_source"] == "source" and "inferred from source pvamu" in by_n["1"]["notes"][0]
    assert (
        by_n["2"]["eligibility"]["schools"] == ["Rice University"] and by_n["2"]["schools_source"] == "text"
    )
    assert by_n["3"]["eligibility"]["schools"] is None and by_n["3"]["schools_source"] is None
    # "University" is dropped as generic, leaving no school, so the source's school applies.
    assert by_n["4"]["eligibility"]["schools"] == ["Prairie View A&M University"]
    assert by_n["4"]["schools_source"] == "source" and by_n["4"]["original"]["schools"] == ["University"]
    assert stats["schools_source"] == Counter({"source": 2, "text": 1, "none": 1})
    assert stats["generic_schools"] == Counter({"University": 1})


def test_old_texas_state_name_is_an_alias():
    assert canonical_schools("Southwest Texas State University") == ["Texas State University"]


def test_outside_award_naming_only_another_school_is_a_destination():
    assert study_at_schools("pvamu", "external", eligibility(schools=["Sample University"])) == [
        "Sample University"
    ]


def test_study_at_leaves_real_restrictions_alone():
    other = eligibility(schools=["Sample University"])
    assert study_at_schools("pvamu", "main", other) is None  # the school's own award
    assert study_at_schools("ghcf", "external", other) is None  # not a university site
    assert study_at_schools("pvamu", "external", other, ["schools: Sample flag"]) is None
    assert study_at_schools("pvamu", "external", eligibility(schools=None)) is None
    own = eligibility(schools=["Prairie View A&M University", "Sample University"])
    assert study_at_schools("pvamu", "external", own) is None  # names the listing's school


def test_clean_moves_the_destination_out_of_schools():
    records = [
        ("pvamu", scraped(1, section="external"), eligibility(schools=["Sample University"]), []),
        ("pvamu", scraped(2, section="external"), eligibility(schools=["PVAMU"]), []),
    ]
    kept, _, stats = run_clean(records)
    by_n = {r["url"].rsplit("/", 1)[1]: r for r in kept}
    assert by_n["1"]["eligibility"]["schools"] == [] and by_n["1"]["schools_source"] is None
    assert by_n["1"]["study_at"] == ["Sample University"]
    assert "Sample University: where the winner studies" in by_n["1"]["notes"][0]
    # Checked after normalizing, so "PVAMU" is recognized as the listing's own school.
    assert by_n["2"]["eligibility"]["schools"] == ["Prairie View A&M University"]
    assert by_n["2"]["study_at"] is None and by_n["2"]["schools_source"] == "text"
    assert stats["study_at"] == 1


def test_report_shows_school_sources_and_generic_names():
    _, _, stats = run_clean([("pvamu", scraped(1), eligibility(schools=["University"]), [])])
    report = validate_clean.format_report(stats, Counter(), "in.json", TODAY, ["pvamu"])
    assert "from the text 0, inferred from the source 1, no restriction 0" in report
    assert "Generic school names dropped (not a real school): University (1)" in report
