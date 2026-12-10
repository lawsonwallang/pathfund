"""Tests for LLM extraction: validation, caching, retries, sample selection and
the labels file. All offline: a FakeExtractor stands in for the model, and a
fake Gemini client stands in for Google's API. Records are made-up Sample: data.
"""

import json

import httpx
import pytest
from google.genai import errors

import extract
from extraction import extractor_settings, gemini
from extraction.base import AUDIENCES, FIELDS, PROMPT_VERSION, REQUIREMENT_KEYS, DailyQuotaExceeded, ExtractionFailed, record_text
from extraction.cache import Cache, cache_key
from extraction.gemini import GeminiExtractor, MissingAPIKey
from extraction.validate import validate

SAMPLE_TEXT = (
    "Name: Sample: Bayou Nursing Award\n\nAward: $1,500.00\n\n"
    "Description:\nOpen to current nursing students with a 2.75 GPA. Must be a Texas resident."
)


def good_answer(**overrides):
    answer = {
        "level": ["community_college"],
        "majors": ["Nursing"],
        "min_gpa": 2.75,
        "state": "TX",
        "county": None,
        "city": None,
        "schools": None,
        "requirements": {"first_gen": None, "gender": None, "citizenship": None, "other": None},
        "amount": 1500,
        "essay_required": None,
        "audience": ["current_student"],
    }
    answer.update(overrides)
    return answer


class FakeExtractor:
    """Returns a canned answer and counts how often it was asked."""

    def __init__(self, answer=None, name="fake:model"):
        self.name = name
        self.answer = answer if answer is not None else good_answer()
        self.calls = 0

    def extract(self, text):
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer if isinstance(self.answer, str) else json.dumps(self.answer)


def record(n, section="main", description="Sample text."):
    return {
        "name": f"Sample: Award {n}",
        "url": f"https://sample.academicworks.com/opportunities/{n}",
        "section": section,
        "amount_text": "$1,500.00",
        "description": description,
        "extra_fields": {"Supplemental Questions": "Sample: Tell us about yourself."},
    }


# --- validation: one rule per test --------------------------------------------

def test_valid_answer_has_no_flags():
    data, flags = validate(json.dumps(good_answer()), SAMPLE_TEXT)
    assert flags == []
    assert data == good_answer()


def test_invalid_json_is_flagged():
    assert validate("{not json", SAMPLE_TEXT) == (None, ["not valid JSON"])
    assert validate("[1, 2]", SAMPLE_TEXT) == (None, ["answer is not a JSON object"])


def test_missing_and_extra_fields_are_flagged():
    answer = good_answer(bonus="x")
    del answer["city"]
    _, flags = validate(json.dumps(answer), SAMPLE_TEXT)
    assert "missing fields: city" in flags
    assert "unexpected fields: bonus" in flags


def test_level_and_audience_must_be_allowed_values():
    answer = good_answer(level=["four_year"], audience=["alumni"])
    data, flags = validate(json.dumps(answer), SAMPLE_TEXT)
    assert any(f.startswith("level: not allowed: four_year") for f in flags)
    assert any(f.startswith("audience: not allowed: alumni") for f in flags)
    # Flag, never fix: the bad values are still there, unchanged.
    assert data["level"] == ["four_year"]


def test_state_must_be_two_capital_letters():
    _, flags = validate(json.dumps(good_answer(state="Texas")), SAMPLE_TEXT)
    assert flags == ["state: expected a two-letter code like TX, got 'Texas'"]


def test_gpa_out_of_range_and_not_in_text():
    _, flags = validate(json.dumps(good_answer(min_gpa=7)), SAMPLE_TEXT)
    assert "min_gpa: 7 is outside 0-5" in flags
    assert "min_gpa: 7 not found in text" in flags


def test_amount_must_be_positive_and_in_text():
    _, flags = validate(json.dumps(good_answer(amount=2000)), SAMPLE_TEXT)
    assert flags == ["amount: 2000 not found in text"]
    _, flags = validate(json.dumps(good_answer(amount=0)), SAMPLE_TEXT)
    assert "amount: 0 is not positive" in flags


def test_amount_with_comma_and_cents_counts_as_in_text():
    # "$1,500.00" in the text matches 1500.
    _, flags = validate(json.dumps(good_answer(amount=1500.0)), SAMPLE_TEXT)
    assert flags == []


def test_wrong_types_are_flagged():
    answer = good_answer(majors="Nursing", essay_required="yes", min_gpa="2.75")
    _, flags = validate(json.dumps(answer), SAMPLE_TEXT)
    assert "majors: expected a list of strings or null, got 'Nursing'" in flags
    assert "essay_required: expected true/false or null, got 'yes'" in flags
    assert "min_gpa: expected a number or null, got '2.75'" in flags


def test_requirements_shape_is_checked():
    answer = good_answer(requirements={"first_gen": "yes", "gender": None, "citizenship": None, "veteran": True})
    _, flags = validate(json.dumps(answer), SAMPLE_TEXT)
    assert "requirements: missing fields: other" in flags
    assert "requirements: unexpected fields: veteran" in flags
    assert "requirements.first_gen: expected true/false or null, got 'yes'" in flags


def test_all_nulls_is_valid():
    answer = {field: None for field in FIELDS}
    answer["requirements"] = {key: None for key in REQUIREMENT_KEYS}
    assert validate(json.dumps(answer), SAMPLE_TEXT)[1] == []


# --- record text ----------------------------------------------------------------

def test_record_text_includes_award_description_and_extra_fields():
    text = record_text(record(1, description="Sample: For welders."))
    assert "Name: Sample: Award 1" in text
    assert "Award: $1,500.00" in text
    assert "Sample: For welders." in text
    assert "Supplemental Questions:\nSample: Tell us about yourself." in text


# --- cache ----------------------------------------------------------------------

def test_rerun_uses_cache_and_makes_no_calls(tmp_path):
    fake = FakeExtractor()
    sample = [("sjcd", record(1)), ("uhf", record(2))]
    _, stats = extract.run_extraction(sample, fake, Cache(tmp_path))
    assert fake.calls == 2 and stats["api"] == 2
    results, stats = extract.run_extraction(sample, fake, Cache(tmp_path))
    assert fake.calls == 2  # unchanged: second run is all cache
    assert stats["cached"] == 2
    assert all(r["from_cache"] for r in results)


def test_cache_key_changes_with_model_prompt_and_text():
    base = cache_key("gemini:a", "text")
    assert base == cache_key("gemini:a", "text")
    assert base != cache_key("gemini:b", "text")
    assert base != cache_key("gemini:a", "text", prompt_version="v999")
    assert base != cache_key("gemini:a", "other text")


def test_failures_are_flagged_and_not_cached(tmp_path):
    fake = FakeExtractor(answer=ExtractionFailed("503 UNAVAILABLE"))
    results, stats = extract.run_extraction([("sjcd", record(1))], fake, Cache(tmp_path))
    assert results[0]["flags"] == ["extraction_failed: 503 UNAVAILABLE"]
    assert results[0]["output"] is None
    assert stats["failed"] == 1
    assert list(tmp_path.iterdir()) == []


def test_daily_quota_stops_the_run(tmp_path):
    fake = FakeExtractor(answer=DailyQuotaExceeded("per day"))
    results, stats = extract.run_extraction([("sjcd", record(1)), ("sjcd", record(2))], fake, Cache(tmp_path))
    assert results == []
    assert fake.calls == 1  # stopped after the first, didn't try the second
    assert stats["stopped_on_daily_quota"] == 1


def test_invalid_answer_keeps_raw_text(tmp_path):
    results, _ = extract.run_extraction([("sjcd", record(1))], FakeExtractor(answer="oops"), Cache(tmp_path))
    assert results[0]["flags"] == ["not valid JSON"]
    assert results[0]["raw"] == "oops"


# --- Gemini retries (fake client, fake sleep) -----------------------------------

class Response:
    def __init__(self, text):
        self.text = text


class FakeModels:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return Response(outcome)


class FakeClient:
    def __init__(self, outcomes):
        self.models = FakeModels(outcomes)


def rate_limited(details=()):
    body = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "slow down", "details": list(details)}}
    return errors.ClientError(429, body)


RETRY_INFO = {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "37s"}
DAILY = {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
         "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}


def make_gemini(outcomes, rpm=5):
    sleeps = []
    clock = {"now": 0.0}

    def sleep(seconds):
        sleeps.append(seconds)
        clock["now"] += seconds

    extractor = GeminiExtractor("gemini-test", requests_per_minute=rpm, client=FakeClient(outcomes),
                                sleep=sleep, clock=lambda: clock["now"])
    return extractor, sleeps


def test_gemini_sends_schema_and_temperature_zero():
    extractor, _ = make_gemini(['{"ok": true}'])
    assert extractor.extract("hello") == '{"ok": true}'
    call = extractor.client.models.calls[0]
    assert call["model"] == "gemini-test"
    assert call["contents"].endswith("hello")
    assert call["config"].temperature == 0
    assert call["config"].response_mime_type == "application/json"
    assert call["config"].response_json_schema["properties"]["audience"]["items"]["enum"] == AUDIENCES


def test_gemini_retries_after_429_using_suggested_delay():
    extractor, sleeps = make_gemini([rate_limited([RETRY_INFO]), '{"ok": true}'])
    assert extractor.extract("hello") == '{"ok": true}'
    assert 37.0 in sleeps
    assert extractor.api_calls == 2


def test_gemini_backoff_without_suggested_delay_then_gives_up():
    extractor, sleeps = make_gemini([rate_limited()] * 4)
    with pytest.raises(ExtractionFailed, match="429"):
        extractor.extract("hello")
    assert [s for s in sleeps if s in (15, 30, 60)] == [15, 30, 60]
    assert extractor.api_calls == 4


def test_gemini_daily_quota_raises_immediately():
    extractor, sleeps = make_gemini([rate_limited([DAILY])])
    with pytest.raises(DailyQuotaExceeded):
        extractor.extract("hello")
    assert extractor.api_calls == 1 and sleeps == []


def test_gemini_throttles_between_requests():
    extractor, sleeps = make_gemini(['{}', '{}'], rpm=5)
    extractor.extract("a")
    extractor.extract("b")
    assert sleeps == [12.0]  # 60s / 5 requests per minute


def test_gemini_retries_after_timeout():
    extractor, sleeps = make_gemini([httpx.ReadTimeout("stuck"), '{"ok": true}'])
    assert extractor.extract("hello") == '{"ok": true}'
    assert 15 in sleeps


def test_gemini_gives_up_after_repeated_timeouts():
    extractor, _ = make_gemini([httpx.ReadTimeout("stuck")] * 4)
    with pytest.raises(ExtractionFailed, match="ReadTimeout"):
        extractor.extract("hello")


def test_gemini_empty_response_fails():
    extractor, _ = make_gemini([""])
    with pytest.raises(ExtractionFailed, match="empty"):
        extractor.extract("hello")


def test_missing_api_key_gives_clear_error(monkeypatch):
    monkeypatch.setattr(gemini, "load_dotenv", lambda: None)  # don't read the real .env
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(MissingAPIKey, match="GEMINI_API_KEY"):
        GeminiExtractor("gemini-test")


# --- per-model settings (--model) ------------------------------------------------

CONFIG = {
    "provider": "gemini",
    "model": "big-model",
    "rpm_safety": 0.8,
    "models": {
        "big-model": {"rpm": 5, "rpd": 20, "max_retries": 1},
        "lite-model": {"rpm": 15, "rpd": 500, "max_retries": 3},
    },
}


def test_settings_use_config_default_model():
    settings = extractor_settings(CONFIG)
    assert settings == {"model": "big-model", "requests_per_minute": 4.0, "max_attempts": 2}


def test_model_flag_overrides_default():
    settings = extractor_settings(CONFIG, "lite-model")
    assert settings["model"] == "lite-model"
    assert settings["requests_per_minute"] == pytest.approx(12.0)  # 80% of 15
    assert settings["max_attempts"] == 4


def test_unknown_model_is_refused():
    with pytest.raises(SystemExit, match="No limits for model 'mystery-model'"):
        extractor_settings(CONFIG, "mystery-model")


def test_throttle_is_80_percent_of_rpm():
    extractor, sleeps = make_gemini(['{}', '{}'], rpm=extractor_settings(CONFIG)["requests_per_minute"])
    extractor.extract("a")
    extractor.extract("b")
    assert sleeps == [15.0]  # 5 RPM * 0.8 = 4 per minute = one every 15s


def test_one_retry_on_low_quota_models():
    extractor = GeminiExtractor("big-model", max_attempts=extractor_settings(CONFIG)["max_attempts"],
                                client=FakeClient([errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}})] * 2),
                                sleep=lambda s: None)
    with pytest.raises(ExtractionFailed, match="503"):
        extractor.extract("hello")
    assert extractor.api_calls == 2  # the first try plus exactly one retry


def test_output_file_is_named_after_the_model():
    assert extract.output_path("gemini-3.5-flash-lite", "v2").name == "sample_20.gemini-3.5-flash-lite.v2.json"
    assert extract.output_path("m").name == f"sample_20.m.{PROMPT_VERSION}.json"


# --- sample selection and labels -------------------------------------------------

def scraped_sources():
    return {
        "sjcd": [record(i, "main", "x" * i) for i in range(1, 30)]
                + [record(100 + i, "flexible", "y" * i) for i in range(1, 4)],
        "uhf": [record(200 + i, "main", "z" * i) for i in range(1, 10)] + [record(300, "flexible", "w")],
        "pvamu": [record(400 + i, "main", "v" * i) for i in range(1, 10)]
                 + [record(500 + i, "external", "u" * i) for i in range(1, 6)]
                 + [record(600, "external", "")],  # no description: never picked
    }


def test_sample_is_deterministic_with_the_planned_mix():
    first = extract.select_sample(scraped_sources())
    second = extract.select_sample(scraped_sources())
    assert [r["url"] for _, r in first] == [r["url"] for _, r in second]
    mix = [(source, r["section"]) for source, r in first]
    assert len(first) == 20
    assert mix.count(("sjcd", "main")) == 6 and mix.count(("sjcd", "flexible")) == 2
    assert mix.count(("uhf", "flexible")) == 1 and mix.count(("pvamu", "external")) == 3
    assert len({r["url"] for _, r in first}) == 20  # no record picked twice
    assert all(r["description"] for _, r in first)


def test_sample_spreads_across_description_lengths():
    picks = extract.pick_spread([record(i, description="x" * i) for i in range(1, 61)], 3, extract.random.Random(1))
    lengths = sorted(len(r["description"]) for r in picks)
    assert lengths[0] <= 20 < lengths[1] <= 40 < lengths[2]


def holdout_sources():
    """Enough records per section for sample_20 and holdout_15 to both fill up."""
    sources = scraped_sources()
    sources["sjcd"] += [record(700 + i, "main", "m" * i) for i in range(1, 10)]
    sources["sjcd"] += [record(800 + i, "flexible", "f" * i) for i in range(1, 4)]
    sources["uhf"] += [record(900 + i, "main", "h" * i) for i in range(1, 10)]
    sources["uhf"] += [record(950, "flexible", "only one left")]
    sources["pvamu"] += [record(1000 + i, "external", "e" * i) for i in range(1, 5)]
    return sources


def test_holdout_has_planned_mix_and_no_overlap_with_sample():
    sources = holdout_sources()
    sample = {r["url"] for _, r in extract.build_sample("sample_20", sources)}
    holdout = extract.build_sample("holdout_15", sources)
    assert len(holdout) == 15
    assert not sample & {r["url"] for _, r in holdout}
    mix = [(source, r["section"]) for source, r in holdout]
    assert mix.count(("sjcd", "main")) == 4 and mix.count(("uhf", "flexible")) == 1
    assert mix.count(("pvamu", "external")) == 2
    again = extract.build_sample("holdout_15", sources)
    assert [r["url"] for _, r in again] == [r["url"] for _, r in holdout]


def test_named_sample_20_matches_original_selection():
    # The exclude argument must not change which 20 records sample_20 picks.
    sources = holdout_sources()
    original = extract.select_sample(sources)
    assert [r["url"] for _, r in extract.build_sample("sample_20", sources)] == [r["url"] for _, r in original]


def test_holdout_refuses_while_labels_have_todo(tmp_path):
    sources = holdout_sources()
    path = tmp_path / "holdout_labels.json"
    extract.write_labels(path, extract.build_sample("holdout_15", sources))
    assert "15 record(s)" in extract.holdout_blocked("holdout_15", path)

    content = json.loads(path.read_text())
    for r in content["records"]:  # pretend every label was filled in
        r["labels"] = json.loads(json.dumps(good_answer()))
    path.write_text(json.dumps(content))
    assert extract.holdout_blocked("holdout_15", path) is None


def test_non_holdout_sample_is_never_blocked(tmp_path):
    path = tmp_path / "labels.json"
    extract.write_labels(path, [("sjcd", record(1))])
    assert extract.holdout_blocked("sample_20", path) is None


def test_main_blocks_holdout_before_building_extractor(tmp_path, monkeypatch):
    monkeypatch.setattr(extract, "DATA", tmp_path)
    monkeypatch.setattr(extract, "load_scraped", lambda sources: holdout_sources())

    def no_extractor(*args, **kwargs):
        raise AssertionError("extractor must not be created for an unlabeled holdout")

    monkeypatch.setattr(extract, "load_extractor", no_extractor)
    monkeypatch.setattr("sys.argv", ["extract.py", "--sample", "holdout_15"])
    with pytest.raises(SystemExit, match="holdout"):
        extract.main()
    assert (tmp_path / "labels" / "holdout_15_labels.json").exists()


def test_labels_file_is_all_todo_and_never_overwritten(tmp_path):
    sample = extract.select_sample(scraped_sources())
    path = tmp_path / "labels.json"
    assert extract.write_labels(path, sample) is True
    content = json.loads(path.read_text())
    assert len(content["records"]) == 20
    labels = content["records"][0]["labels"]
    assert set(labels) == set(FIELDS)
    assert all(v == "TODO" for k, v in labels.items() if k != "requirements")
    assert all(v == "TODO" for v in labels["requirements"].values())

    path.write_text("my hand work")
    assert extract.write_labels(path, sample) is False
    assert path.read_text() == "my hand work"
