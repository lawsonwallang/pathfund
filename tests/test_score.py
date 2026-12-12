"""Tests for score.py: comparison rules, scoring math and the report. Offline,
with made-up Sample: records; no files from data/ are read."""

import json

import pytest

import score


def labels_for(**overrides):
    labels = {
        "level": ["community_college"],
        "majors": ["Nursing", "Biology"],
        "min_gpa": 2.5,
        "state": "TX",
        "county": None,
        "city": "Houston",
        "schools": None,
        "requirements": {"first_gen": None, "gender": None, "citizenship": None, "other": ["financial need"]},
        "amount": 1000,
        "essay_required": False,
        "audience": ["current_student"],
    }
    labels.update(overrides)
    return labels


def labeled(n, **overrides):
    return {
        "key": f"sjcd:https://sample.academicworks.com/opportunities/{n}",
        "name": f"Sample: Award {n}",
        "url": f"https://sample.academicworks.com/opportunities/{n}",
        "amount_text": "$1,000",
        "description": f"Sample: description of award {n}.",
        "extra_fields": {},
        "labels": labels_for(**overrides),
    }


def answer(**overrides):
    a = json.loads(json.dumps(labels_for()))  # deep copy of the correct answer
    a.update(overrides)
    return a


def by_key(*records):
    return {r["key"]: r for r in records}


# --- comparison rules ------------------------------------------------------------


def test_lists_compare_as_sets_ignoring_order_and_case():
    assert score.compare_field(["Nursing", "Biology"], ["biology ", "NURSING"]) is None


def test_empty_list_equals_null():
    assert score.compare_field(None, []) is None
    assert score.compare_field([], None) is None


def test_text_is_case_insensitive():
    assert score.compare_field("Houston", " houston") is None


def test_numbers_compare_by_value():
    assert score.compare_field(1000, 1000.0) is None
    assert score.compare_field(2.5, 2.75) == "different"


def test_false_is_not_null_and_true_is_not_one():
    assert score.compare_field(False, None) == "miss"
    assert score.compare_field(None, False) == "guess"
    assert score.compare_field(True, 1) == "different"


def test_guess_miss_and_different():
    assert score.compare_field(None, ["undergraduate"]) == "guess"
    assert score.compare_field(["undergraduate"], None) == "miss"
    assert score.compare_field(["undergraduate"], ["graduate"]) == "different"


def test_requirements_fields_are_read_from_nested_object():
    assert score.get_field({"requirements": {"gender": "female"}}, "requirements.gender") == "female"
    assert score.get_field({"requirements": None}, "requirements.gender") is None


# --- scoring ---------------------------------------------------------------------


def test_perfect_answer_scores_100_percent():
    labels = by_key(labeled(1))
    result = score.score_model(labels, {labeled(1)["key"]: answer()})
    assert score.overall(result["fields"]) == (13, 13)
    assert result["disagreements"] == []


def test_per_field_and_overall_math():
    labels = by_key(labeled(1), labeled(2))
    answers = {
        labeled(1)["key"]: answer(state=None, amount=1500),  # 1 miss, 1 different
        labeled(2)["key"]: answer(county="Harris"),  # 1 guess
    }
    result = score.score_model(labels, answers)
    fields = result["fields"]
    assert fields["state"] == {"total": 2, "correct": 1, "miss": 1}
    assert fields["amount"]["different"] == 1
    assert fields["county"]["guess"] == 1
    assert score.overall(fields) == (23, 26)


def test_unanswered_records_are_skipped_not_counted_wrong():
    labels = by_key(labeled(1), labeled(2))
    result = score.score_model(labels, {labeled(1)["key"]: answer()})
    assert result["skipped"] == ["Sample: Award 2"]
    assert score.overall(result["fields"]) == (13, 13)


def test_requirements_other_is_not_scored_but_shown():
    labels = by_key(labeled(1))
    result = score.score_model(
        labels,
        {
            labeled(1)["key"]: answer(
                requirements={"first_gen": None, "gender": None, "citizenship": None, "other": ["need based"]}
            )
        },
    )
    assert "requirements.other" not in result["fields"]
    assert result["disagreements"] == []
    assert result["others"][0]["label"] == ["financial need"]
    assert result["others"][0]["model"] == ["need based"]


def test_disagreement_includes_source_text_and_values():
    labels = by_key(labeled(1))
    result = score.score_model(labels, {labeled(1)["key"]: answer(min_gpa=3.0)})
    d = result["disagreements"][0]
    assert "Sample: description of award 1." in d["text"]
    assert d["diffs"] == [{"field": "min_gpa", "label": 2.5, "model": 3.0, "kind": "different"}]
    report = score.format_report("fake-model", result)
    assert "min_gpa (different): label=2.5  model=3.0" in report
    assert "Sample: description of award 1." in report


def test_head_to_head_uses_only_records_every_model_answered():
    labels = by_key(labeled(1), labeled(2))
    k1, k2 = labeled(1)["key"], labeled(2)["key"]
    report = score.head_to_head(
        labels,
        {
            "model-a": {k1: answer(), k2: answer()},
            "model-b": {k1: answer()},
        },
    )
    assert "on the 1 records every model answered" in report


def test_load_answers_reads_run_file_and_skips_failed(tmp_path):
    key1, key2 = labeled(1)["key"], labeled(2)["key"]
    (tmp_path / "sample_20.fake-model.v2.json").write_text(
        json.dumps(
            {
                "records": [
                    {"key": key1, "output": answer()},
                    {"key": key2, "output": None},  # extraction failed
                ]
            }
        )
    )
    answers = score.load_answers("fake-model.v2", tmp_path)
    assert list(answers) == [key1]
    (tmp_path / "holdout_15.fake-model.v2.json").write_text(
        json.dumps({"records": [{"key": key2, "output": answer()}]})
    )
    assert list(score.load_answers("fake-model.v2", tmp_path, sample="holdout_15")) == [key2]
    with pytest.raises(SystemExit, match="No results for fake-model.v9"):
        score.load_answers("fake-model.v9", tmp_path)


def test_todo_labels_are_refused(tmp_path):
    record = labeled(1, state="TODO")
    path = tmp_path / "labels.json"
    path.write_text(json.dumps({"records": [record]}))
    with pytest.raises(SystemExit, match="TODO"):
        score.load_labels(path)


# --- deadline (prompt v4) ----------------------------------------------------------


def test_deadline_is_scored_when_the_answer_has_it():
    labels = by_key(labeled(1, deadline="2027-03-08"), labeled(2, deadline=None))
    answers = {k: answer(deadline=d) for k, d in zip(labels, ["2027-03-08", "2027-04-01"], strict=True)}
    result = score.score_model(labels, answers)
    assert result["fields"]["deadline"] == {"total": 2, "correct": 1, "guess": 1}


def test_runs_without_a_deadline_key_are_not_scored_on_it():
    labels = by_key(labeled(1, deadline="2027-03-08"))
    result = score.score_model(labels, {k: answer() for k in labels})  # a v3 answer: no deadline key
    assert result["fields"]["deadline"]["total"] == 0
    assert score.overall(result["fields"]) == (13, 13)


def test_head_to_head_adds_a_shared_fields_row_when_a_run_lacks_deadline():
    labels = by_key(labeled(1, deadline="2027-03-08"))
    table = score.head_to_head(
        labels,
        {"v3": {k: answer() for k in labels}, "v4": {k: answer(deadline="2027-03-09") for k in labels}},
    )
    shared = next(line for line in table.splitlines() if "OVERALL (13 shared)" in line)
    assert shared.split()[-2:] == ["100.0%", "100.0%"]
    overall_row = next(
        line for line in table.splitlines() if line.strip().startswith("OVERALL ") and "shared" not in line
    )
    assert overall_row.split()[-1] == "92.9%"  # v4: 13 of 14


def test_drafted_note_counts_ai_drafted_labels(tmp_path):
    path = tmp_path / "labels.json"
    path.write_text(json.dumps({"records": [{**labeled(1), "ai_drafted": ["deadline"]}, labeled(2)]}))
    assert "deadline on 1 records" in score.drafted_note(path)
    path.write_text(json.dumps({"records": [labeled(1)]}))
    assert score.drafted_note(path) is None


def test_deadline_only_labels_are_scored_on_deadline_alone():
    deadline_only = [{**labeled(n), "labels": {"deadline": d}} for n, d in ((1, "2027-03-08"), (2, None))]
    labels = by_key(*deadline_only)
    answers = {
        k: answer(deadline=d, level=["graduate"]) for k, d in zip(labels, ["2027-03-08", None], strict=True)
    }
    result = score.score_model(labels, answers)
    assert {f: c["total"] for f, c in result["fields"].items() if c["total"]} == {"deadline": 2}
    assert score.overall(result["fields"]) == (2, 2)  # the wrong level isn't labeled, so not counted
    assert result["scored"] == 2 and result["others"] == []
    report = score.format_report("v4", result)
    assert "2 records scored" in report and "requirements.other" not in report and "level" not in report
