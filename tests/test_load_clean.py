"""Offline tests for loading real records: record -> row mapping, embedding text,
content hash, migration file rules and the search SQL builder. No database."""

import pytest

import load_clean
import migrate
import search


def clean_record(**eligibility_overrides):
    eligibility = {
        "level": ["undergraduate"],
        "majors": ["computer science"],
        "min_gpa": 3.0,
        "state": "TX",
        "county": None,
        "city": "Houston",
        "schools": ["University of Houston"],
        "requirements": {
            "first_gen": True,
            "gender": None,
            "citizenship": "us_citizen",
            "other": ["Sample: enrolled in 12 hours"],
        },
        "amount": 1000,
        "essay_required": None,
        "audience": ["current_student"],
        "deadline": None,
    }
    eligibility.update(eligibility_overrides)
    return {
        "key": "uhf:https://sample.example.com/opportunities/1",
        "source": "uhf",
        "name": "Sample: Award 1",
        "url": "https://sample.example.com/opportunities/1",
        "description": "Sample: for computer science students.",
        "amount": None,
        "amount_text": "$1,000",
        "deadline": "2027-03-01",
        "deadline_source": "scraped",
        "listing_status": "open",
        "extra_fields": {"apply_url": "https://sample.example.com/apply/1"},
        "eligibility": eligibility,
        "flags": [],
    }


# --- record -> row ----------------------------------------------------------------


def test_record_to_row_maps_every_column():
    row = load_clean.record_to_row(clean_record())
    assert set(row) == set(load_clean.COLUMNS)
    assert row["apply_url"] == "https://sample.example.com/apply/1"
    assert row["deadline"] == "2027-03-01" and row["deadline_source"] == "scraped"
    assert row["level"] == ["undergraduate"] and row["schools"] == ["University of Houston"]
    assert row["audience"] == ["current_student"] and row["citizenship"] == "us_citizen"
    assert row["min_gpa"] == 3.0 and row["state"] == "TX" and row["county"] is None


def test_requirements_keep_only_stated_values():
    row = load_clean.record_to_row(clean_record())
    # gender is null ("not stated"), so it's left out; citizenship has its own column.
    assert row["requirements"] == {"first_gen": True, "other": ["Sample: enrolled in 12 hours"]}


def test_nulls_and_missing_lists_mean_no_restriction():
    row = load_clean.record_to_row(
        clean_record(
            level=None,
            majors=[],
            schools=None,
            audience=None,
            requirements={"first_gen": None, "gender": None, "citizenship": None, "other": None},
        )
    )
    assert row["level"] == row["majors"] == row["schools"] == row["audience"] == []
    assert row["requirements"] == {} and row["citizenship"] is None


def test_amount_prefers_the_listing_then_the_model():
    assert load_clean.record_to_row({**clean_record(), "amount": 2500})["amount"] == 2500
    assert load_clean.record_to_row(clean_record())["amount"] == 1000  # the model's, unflagged
    assert load_clean.record_to_row(clean_record(amount=None))["amount"] is None


def test_flagged_values_are_not_used_but_flags_are_kept():
    record = {
        **clean_record(state="Texas", min_gpa=3.9, amount=5000),
        "flags": [
            "state: expected a two-letter code like TX, got 'Texas'",
            "min_gpa: 3.9 not found in text",
            "amount: 5000 not found in text",
        ],
    }
    row = load_clean.record_to_row(record)
    assert row["state"] is None and row["min_gpa"] is None and row["amount"] is None
    assert row["flags"] == record["flags"]
    assert row["city"] == "Houston"  # unflagged fields are untouched


def test_malformed_values_load_as_no_restriction():
    row = load_clean.record_to_row(clean_record(level="undergraduate", min_gpa="3.0", requirements="Sample"))
    assert row["level"] == [] and row["min_gpa"] is None and row["requirements"] == {}


# --- embedding text and hash ------------------------------------------------------------


def test_embedding_text_has_name_description_and_who_its_for():
    text = load_clean.embedding_text(load_clean.record_to_row(clean_record()))
    assert text == (
        "Sample: Award 1. Sample: for computer science students. Levels: undergraduate. "
        "Majors: computer science. Schools: University of Houston."
    )
    bare = load_clean.embedding_text(
        load_clean.record_to_row(clean_record(level=None, majors=None, schools=None))
    )
    assert bare == "Sample: Award 1. Sample: for computer science students."


def test_content_hash_is_stable_and_changes_with_content_model_or_recipe(monkeypatch):
    row = load_clean.record_to_row(clean_record())
    same = load_clean.record_to_row(clean_record())
    assert load_clean.content_hash(row) == load_clean.content_hash(same)
    assert load_clean.content_hash(row) != load_clean.content_hash({**row, "deadline": "2027-04-01"})
    before = load_clean.content_hash(row)
    monkeypatch.setattr(load_clean, "EMBED_TEXT_VERSION", "2")
    assert load_clean.content_hash(row) != before


def test_upsert_sql_casts_and_columns():
    sql = load_clean.UPSERT_SQL
    assert "%(deadline)s::date" in sql and "%(level)s::text[]" in sql and "%(requirements)s::jsonb" in sql
    assert "ON CONFLICT (key) DO UPDATE" in sql and "key = EXCLUDED.key" not in sql


def test_empty_or_missing_clean_file_is_refused(tmp_path):
    with pytest.raises(SystemExit, match="No clean file"):
        load_clean.read_clean(tmp_path / "missing.json")
    empty = tmp_path / "empty.json"
    empty.write_text('{"records": []}')
    with pytest.raises(SystemExit, match="deactivate everything"):
        load_clean.read_clean(empty)


# --- migrations -------------------------------------------------------------------------


def test_migration_files_are_numbered_and_in_order():
    versions = [v for v, _ in migrate.migration_files()]
    assert versions[:2] == ["001", "002"] and versions == sorted(versions)


def test_misnamed_or_repeated_migration_is_refused(tmp_path):
    (tmp_path / "001_a.sql").write_text("SELECT 1;")
    (tmp_path / "001_b.sql").write_text("SELECT 1;")
    with pytest.raises(SystemExit, match="Two migrations numbered 001"):
        migrate.migration_files(tmp_path)
    (tmp_path / "001_b.sql").unlink()
    (tmp_path / "2_bad.sql").write_text("SELECT 1;")
    with pytest.raises(SystemExit, match="Bad migration file name"):
        migrate.migration_files(tmp_path)


# --- search SQL -------------------------------------------------------------------------


def test_real_search_hides_inactive_and_expired_rows_sample_doesnt():
    real_elig, real_ranked = search.build_sql("real")
    sample_elig, sample_ranked = search.build_sql("sample")
    for sql in (real_elig, real_ranked):
        assert "FROM scholarships AS s" in sql
        assert "s.active AND (s.deadline IS NULL OR s.deadline >= %(today)s::date)" in sql
    for sql in (sample_elig, sample_ranked):
        assert "FROM sample_scholarships AS s" in sql and "WHERE true" in sql
    assert "__" not in real_ranked + sample_ranked  # every placeholder filled
    assert "ORDER BY score DESC, key" in real_ranked and "ORDER BY score DESC, id" in sample_ranked


def test_describe_real_and_sample_results():
    from datetime import date

    real = {
        "amount_text": "$1,000",
        "deadline": date(2027, 3, 1),
        "apply_url": None,
        "url": "https://sample.example.com/1",
        "citizenship": "us_citizen",
    }
    assert search.describe(real) == [
        "$1,000 | 2027-03-01 | https://sample.example.com/1",
        "check eligibility: citizenship us_citizen",
    ]
    assert search.describe({"eligibility": "Sample: text"}) == ["Sample: text"]


def test_schools_source_is_loaded_and_cleared_with_an_unusable_school_list():
    row = load_clean.record_to_row({**clean_record(), "schools_source": "source"})
    assert row["schools_source"] == "source"
    flagged = {**clean_record(schools="UH"), "schools_source": "text", "flags": ["schools: expected a list"]}
    row = load_clean.record_to_row(flagged)
    assert row["schools"] == [] and row["schools_source"] is None


def test_describe_says_when_schools_were_inferred():

    r = {
        "amount_text": None,
        "deadline": None,
        "apply_url": None,
        "url": "https://sample.example.com/1",
        "citizenship": None,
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
