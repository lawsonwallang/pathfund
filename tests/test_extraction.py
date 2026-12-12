"""Tests for LLM extraction: validation, caching, retries, frozen samples and
the labels file. All offline: a FakeExtractor stands in for the model, and a
fake Gemini client stands in for Google's API. Records are made-up Sample: data.
"""

import json
from argparse import Namespace
from datetime import datetime

import httpx
import httpx2
import pytest
from google.genai import errors, types

import extract
import extraction
from extraction import extractor_settings, gemini
from extraction.base import (
    AUDIENCES,
    DEADLINE_RULE,
    FIELDS,
    FIELDS_V3,
    PREVIOUS_VERSION,
    PROMPT,
    PROMPT_V3,
    PROMPT_VERSION,
    REQUIREMENT_KEYS,
    SCHEMA,
    SCHEMA_V3,
    DailyQuotaExceeded,
    ExtractionFailed,
    record_text,
)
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
        "deadline": None,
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
    answer = good_answer(
        requirements={"first_gen": "yes", "gender": None, "citizenship": None, "veteran": True}
    )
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
    body = {
        "error": {
            "code": 429,
            "status": "RESOURCE_EXHAUSTED",
            "message": "slow down",
            "details": list(details),
        }
    }
    return errors.ClientError(429, body)


RETRY_INFO = {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "37s"}
DAILY = {
    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
    "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}],
}


def make_gemini(outcomes, rpm=5):
    sleeps = []
    clock = {"now": 0.0}

    def sleep(seconds):
        sleeps.append(seconds)
        clock["now"] += seconds

    extractor = GeminiExtractor(
        "gemini-test",
        requests_per_minute=rpm,
        client=FakeClient(outcomes),
        sleep=sleep,
        clock=lambda: clock["now"],
    )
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


def test_default_gemini_request_is_the_eligibility_prompt_and_schema_unchanged():
    # The prompt/schema options must not change what extraction sends: exactly
    # PROMPT + text, and a config with only these three settings.
    extractor, _ = make_gemini(['{"ok": true}'])
    extractor.extract("Sample text.")
    call = extractor.client.models.calls[0]
    assert call["contents"] == PROMPT + "Sample text."
    expected = types.GenerateContentConfig(
        temperature=0, response_mime_type="application/json", response_json_schema=SCHEMA
    )
    assert call["config"].model_dump(exclude_none=True) == expected.model_dump(exclude_none=True)
    assert set(call["config"].model_dump(exclude_none=True)) == {
        "temperature",
        "response_mime_type",
        "response_json_schema",
    }


def test_gemini_can_send_another_prompt_and_schema():
    other_schema = {"type": "object", "properties": {"x": {"type": "string"}}}
    extractor = GeminiExtractor(
        "gemini-test",
        client=FakeClient(['{"x": "y"}']),
        sleep=lambda s: None,
        prompt="Sample: other task.\n",
        schema=other_schema,
    )
    extractor.extract("text")
    call = extractor.client.models.calls[0]
    assert call["contents"] == "Sample: other task.\ntext"
    assert call["config"].response_json_schema == other_schema


def test_load_extractor_passes_overrides_through(monkeypatch, tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps(CONFIG))
    seen = {}

    class Recorder:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.setitem(extraction.PROVIDERS, "gemini", Recorder)
    extraction.load_extractor(config_path=config, prompt="P", schema={"s": 1})
    assert seen["prompt"] == "P" and seen["schema"] == {"s": 1}
    seen.clear()
    extraction.load_extractor(config_path=config)
    assert "prompt" not in seen and "schema" not in seen  # defaults: the eligibility extractor


def test_cache_file_labels_the_prompt_version(tmp_path):
    cache = Cache(tmp_path)
    cache.put("k1", "{}", "fake:model")
    cache.put("k2", "{}", "fake:model", prompt_version="s1")
    assert json.loads(cache.path("k1").read_text())["prompt_version"] == PROMPT_VERSION
    assert json.loads(cache.path("k2").read_text())["prompt_version"] == "s1"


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
    extractor, sleeps = make_gemini(["{}", "{}"], rpm=5)
    extractor.extract("a")
    extractor.extract("b")
    assert sleeps == [12.0]  # 60s / 5 requests per minute


def test_gemini_retries_after_timeout():
    extractor, sleeps = make_gemini([httpx.ReadTimeout("stuck"), '{"ok": true}'])
    assert extractor.extract("hello") == '{"ok": true}'
    assert 15 in sleeps


def test_gemini_retries_after_httpx2_timeout_and_network_errors():
    # The SDK raises httpx2 errors, which are not subclasses of httpx's.
    for error in [httpx2.ReadTimeout("stuck"), httpx2.ConnectError("no route"), httpx2.ReadError("reset")]:
        extractor, sleeps = make_gemini([error, '{"ok": true}'])
        assert extractor.extract("hello") == '{"ok": true}'
        assert sleeps == [15] and extractor.api_calls == 2


def test_gemini_gives_up_after_repeated_httpx2_timeouts():
    extractor, _ = make_gemini([httpx2.ReadTimeout("stuck")] * 4)
    with pytest.raises(ExtractionFailed, match="ReadTimeout"):
        extractor.extract("hello")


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
    extractor, sleeps = make_gemini(["{}", "{}"], rpm=extractor_settings(CONFIG)["requests_per_minute"])
    extractor.extract("a")
    extractor.extract("b")
    assert sleeps == [15.0]  # 5 RPM * 0.8 = 4 per minute = one every 15s


def test_one_retry_on_low_quota_models():
    extractor = GeminiExtractor(
        "big-model",
        max_attempts=extractor_settings(CONFIG)["max_attempts"],
        client=FakeClient([errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}})] * 2),
        sleep=lambda s: None,
    )
    with pytest.raises(ExtractionFailed, match="503"):
        extractor.extract("hello")
    assert extractor.api_calls == 2  # the first try plus exactly one retry


def test_output_file_is_named_after_the_model():
    assert (
        extract.output_path("gemini-3.5-flash-lite", "v2").name == "sample_20.gemini-3.5-flash-lite.v2.json"
    )
    assert extract.output_path("m").name == f"sample_20.m.{PROMPT_VERSION}.json"


# --- frozen samples and labels -------------------------------------------------


def frozen_sample(n=15, source="uhf"):
    """A made-up frozen sample: (source, record) pairs as load_sample returns them."""
    return [(source, record(i)) for i in range(1, n + 1)]


def write_frozen(path, sample, name="holdout_15"):
    path.parent.mkdir(parents=True, exist_ok=True)
    records = [{"source": source, "record": r} for source, r in sample]
    path.write_text(
        json.dumps({"sample": name, "frozen_at": "2026-12-10T00:00:00+00:00", "records": records})
    )


def test_load_sample_keeps_records_and_order(tmp_path):
    sample = [("pvamu", record(3)), ("uhf", record(1)), ("sjcd", record(2))]
    path = tmp_path / "sample.json"
    write_frozen(path, sample)
    assert extract.load_sample("sample_20", path) == sample


def test_load_sample_reads_the_named_file(tmp_path, monkeypatch):
    monkeypatch.setattr(extract, "DATA", tmp_path)
    write_frozen(tmp_path / "eval" / "samples" / "holdout_15.json", frozen_sample(2))
    assert [r["url"] for _, r in extract.load_sample("holdout_15")] == [r["url"] for _, r in frozen_sample(2)]


def test_missing_frozen_sample_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(extract, "DATA", tmp_path)
    with pytest.raises(SystemExit, match="No frozen sample"):
        extract.load_sample("sample_20")


def test_holdout_refuses_while_labels_have_todo(tmp_path):
    path = tmp_path / "holdout_labels.json"
    extract.write_labels(path, frozen_sample(15))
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
    write_frozen(tmp_path / "eval" / "samples" / "holdout_15.json", frozen_sample(15))

    def no_extractor(*args, **kwargs):
        raise AssertionError("extractor must not be created for an unlabeled holdout")

    monkeypatch.setattr(extract, "load_extractor", no_extractor)
    monkeypatch.setattr("sys.argv", ["extract.py", "--sample", "holdout_15"])
    with pytest.raises(SystemExit, match="holdout"):
        extract.main()
    assert (tmp_path / "labels" / "holdout_15_labels.json").exists()


def test_labels_file_is_all_todo_and_never_overwritten(tmp_path):
    sample = frozen_sample(20)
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


# --- full run (--all) ----------------------------------------------------------------


ALL_CONFIG = {
    "provider": "gemini",
    "model": "gemini-big",
    "rpm_safety": 0.8,
    "rpd_safety": 0.9,
    "models": {
        "gemini-big": {"rpm": 5, "rpd": 20, "max_retries": 1},
        "gemini-3.5-flash-lite": {"rpm": 15, "rpd": 10, "max_retries": 1},
    },
}


class CountingExtractor(FakeExtractor):
    """A fake with the real extractor's counters: api_calls (retries included) and max_attempts."""

    def __init__(
        self, answer=None, name="gemini:gemini-3.5-flash-lite", model="gemini-3.5-flash-lite", max_attempts=2
    ):
        super().__init__(answer, name)
        self.model = model
        self.max_attempts = max_attempts
        self.api_calls = 0

    def extract(self, text):
        self.api_calls += 1
        return super().extract(text)


def write_all_data(tmp_path, scraped, listed=None):
    """sources.json + data/scraped/<id>.json under tmp_path, like the real data folder."""
    (tmp_path / "scraped").mkdir(parents=True, exist_ok=True)
    ids = listed if listed is not None else list(scraped)
    (tmp_path / "sources.json").write_text(json.dumps([{"id": i} for i in ids]))
    for source, records in scraped.items():
        (tmp_path / "scraped" / f"{source}.json").write_text(json.dumps({"scholarships": records}))
    config = tmp_path / "config.json"
    config.write_text(json.dumps(ALL_CONFIG))
    return config


def status_record(n, status=None, description="Sample text."):
    return {**record(n), "listing_status": status, "description": description}


def fixed_day(day):
    return lambda: datetime(2026, 12, day, 12, 0, tzinfo=extract.PACIFIC)


def full_run(tmp_path, monkeypatch, extractor, day=10, **args):
    config = tmp_path / "config.json"
    monkeypatch.setattr(extract, "DATA", tmp_path)
    monkeypatch.setattr(extract, "load_extractor", lambda *a, **k: extractor)
    ledger = extract.UsageLedger(tmp_path / "extracted" / "usage.json", now=fixed_day(day))
    namespace = Namespace(model=None, limit=None, dry_run=False, **args)
    extract.run_all(namespace, cache=Cache(tmp_path / "llm_cache"), ledger=ledger, config_path=config)
    return ledger


def test_houston_sources_first_then_the_rest_in_listed_order():
    assert extract.source_order(["txstate", "pvamu", "utexas", "uhf", "tsu"]) == [
        "uhf",
        "tsu",
        "pvamu",
        "txstate",
        "utexas",
    ]


def test_all_records_skips_ended_and_empty_and_unlisted_sources(tmp_path):
    write_all_data(
        tmp_path,
        {
            "txstate": [status_record(1, "open"), status_record(2, "ended")],
            "uhd": [status_record(3), status_record(4, description="  "), status_record(5, description=None)],
            "sjcd": [status_record(6, "open")],  # scraped but no longer in sources.json
        },
        listed=["txstate", "uhd"],
    )
    sample, counts = extract.all_records(tmp_path)
    assert [(s, r["url"].rsplit("/", 1)[1]) for s, r in sample] == [("uhd", "3"), ("txstate", "1")]
    assert counts == {
        "uhd": {"total": 3, "ended": 0, "empty": 2, "eligible": 1},
        "txstate": {"total": 2, "ended": 1, "empty": 0, "eligible": 1},
    }


def test_daily_budget_is_the_safety_share_of_rpd():
    assert extract.daily_budget(ALL_CONFIG, "gemini-3.5-flash-lite") == 9
    assert extract.daily_budget({"rpd_safety": 0.9, "models": {"m": {"rpd": 500}}}, "m") == 450


def test_days_needed_uses_todays_leftover_first():
    assert extract.days_needed(0, 450, 450) == 0
    assert extract.days_needed(4789, 450, 450) == 11
    assert extract.days_needed(100, 50, 450) == 2  # 50 today, 50 tomorrow
    assert extract.days_needed(100, 0, 450) == 1  # nothing left today: starts tomorrow


def test_budget_stops_before_a_record_whose_retries_might_not_fit(tmp_path):
    sample = [("uhf", record(i)) for i in range(1, 6)]
    extractor = CountingExtractor(max_attempts=2)
    results, stats = extract.run_extraction(sample, extractor, Cache(tmp_path), budget=5)
    # After 4 records 4 requests are used; one more record could need 2: 6 > 5, so stop.
    assert len(results) == 4 and extractor.api_calls == 4
    assert stats["stopped_on_budget"] == 1


def test_cached_records_cost_no_budget(tmp_path):
    sample = [("uhf", record(i)) for i in range(1, 4)]
    cache = Cache(tmp_path)
    extract.run_extraction(sample, CountingExtractor(), cache)  # fill the cache
    again = CountingExtractor()
    results, stats = extract.run_extraction(sample, again, cache, budget=0)
    assert len(results) == 3 and again.api_calls == 0 and stats["cached"] == 3
    assert not stats["stopped_on_budget"]


def test_no_budget_keeps_the_old_behaviour(tmp_path):
    sample = [("uhf", record(i)) for i in range(1, 30)]
    results, stats = extract.run_extraction(sample, CountingExtractor(max_attempts=4), Cache(tmp_path))
    assert len(results) == 29 and not stats["stopped_on_budget"]


def test_ledger_carries_usage_within_a_pacific_day_and_resets_on_the_next(tmp_path):
    path = tmp_path / "usage.json"
    extract.UsageLedger(path, now=fixed_day(10)).add(7)
    extract.UsageLedger(path, now=fixed_day(10)).add(2)
    assert extract.UsageLedger(path, now=fixed_day(10)).used_today() == 9
    assert extract.UsageLedger(path, now=fixed_day(11)).used_today() == 0
    # 07:30 UTC on Dec 11 is still Dec 10 in Pacific time
    utc_morning = lambda: datetime.fromisoformat("2026-12-11T07:30:00+00:00")  # noqa: E731
    assert extract.UsageLedger(path, now=utc_morning).used_today() == 9


def test_full_run_writes_all_file_with_flags_and_never_touches_samples(tmp_path, monkeypatch, capsys):
    write_all_data(tmp_path, {"uhf": [status_record(1)], "txstate": [status_record(2, "open")]})
    extractor = CountingExtractor(answer=good_answer(state="Texas"))  # a bad state: flagged, not fixed
    full_run(tmp_path, monkeypatch, extractor)
    out = json.loads(
        (tmp_path / "extracted" / f"all.gemini-3.5-flash-lite.{PROMPT_VERSION}.json").read_text()
    )
    assert [r["source"] for r in out["records"]] == ["uhf", "txstate"]
    assert all(any(f.startswith("state") for f in r["flags"]) for r in out["records"])
    assert sorted(p.name for p in (tmp_path / "extracted").iterdir()) == [
        f"all.gemini-3.5-flash-lite.{PROMPT_VERSION}.json",
        "usage.json",
    ]
    assert not (tmp_path / "labels").exists() and not (tmp_path / "eval").exists()
    assert "stopped: finished" in capsys.readouterr().out


def test_full_run_stops_at_the_budget_and_continues_the_next_day(tmp_path, monkeypatch, capsys):
    write_all_data(tmp_path, {"uhf": [status_record(i) for i in range(1, 15)]})
    first = CountingExtractor(max_attempts=2)
    ledger = full_run(tmp_path, monkeypatch, first, day=10)
    assert first.api_calls == 8  # budget 9: an 9th+10th request might not fit
    assert ledger.used_today() == 8
    assert "stopped: daily budget reached" in capsys.readouterr().out

    same_day = CountingExtractor(max_attempts=2)
    full_run(tmp_path, monkeypatch, same_day, day=10)
    assert same_day.api_calls == 0  # only 1 left today, a record might need 2

    next_day = CountingExtractor(max_attempts=2)
    full_run(tmp_path, monkeypatch, next_day, day=11)
    assert next_day.api_calls == 6  # the cache answers the first 8
    out = json.loads(
        (tmp_path / "extracted" / f"all.gemini-3.5-flash-lite.{PROMPT_VERSION}.json").read_text()
    )
    assert len(out["records"]) == 14
    assert "stopped: finished" in capsys.readouterr().out


def test_failed_records_are_kept_flagged_and_retried_next_run(tmp_path, monkeypatch):
    write_all_data(tmp_path, {"uhf": [status_record(1)]})
    full_run(tmp_path, monkeypatch, CountingExtractor(answer=ExtractionFailed("503 UNAVAILABLE")))
    out = json.loads(
        (tmp_path / "extracted" / f"all.gemini-3.5-flash-lite.{PROMPT_VERSION}.json").read_text()
    )
    assert out["records"][0]["output"] is None and "extraction_failed" in out["records"][0]["flags"][0]
    retry = CountingExtractor()
    full_run(tmp_path, monkeypatch, retry, day=11)
    assert retry.api_calls == 1  # failures are not cached


def test_dry_run_never_builds_an_extractor(tmp_path, monkeypatch, capsys):
    write_all_data(
        tmp_path,
        {
            "uhf": [status_record(1), status_record(2, "ended")],
            "txstate": [status_record(i, "open") for i in range(3, 25)],
        },
    )
    Cache(tmp_path / "llm_cache").put(  # one record already answered
        cache_key("gemini:gemini-3.5-flash-lite", record_text(status_record(1))), "{}", "x"
    )
    monkeypatch.setattr(extract, "DATA", tmp_path)

    def no_extractor(*args, **kwargs):
        raise AssertionError("a dry run must not build an extractor")

    monkeypatch.setattr(extract, "load_extractor", no_extractor)
    ledger = extract.UsageLedger(tmp_path / "extracted" / "usage.json", now=fixed_day(10))
    extract.run_all(
        Namespace(model=None, limit=None, dry_run=True),
        cache=Cache(tmp_path / "llm_cache"),
        ledger=ledger,
        config_path=tmp_path / "config.json",
    )
    out = capsys.readouterr().out
    assert "* uhf" in out and "txstate" in out
    lines = {
        line.split()[1] if line.startswith("*") else line.split()[0]: line.split()
        for line in out.splitlines()
        if line.strip()
    }
    assert lines["uhf"][-3:] == ["1", "0", "0"]  # 1 cached, 0 v3 reuse, 0 to run
    assert lines["txstate"][-3:] == ["0", "0", "22"]  # 22 to run
    assert "Estimated days: 3 for everything" in out  # 22 at 9 a day
    assert not (tmp_path / "extracted").exists()  # nothing written, no usage recorded


def test_dry_run_and_all_flags_are_checked(monkeypatch):
    monkeypatch.setattr("sys.argv", ["extract.py", "--dry-run"])
    with pytest.raises(SystemExit):
        extract.main()
    monkeypatch.setattr("sys.argv", ["extract.py", "--all", "--sample", "sample_20"])
    with pytest.raises(SystemExit):
        extract.main()


# --- prompt v4: deadline, v3 reuse, --refresh ---------------------------------------------

V3_KEY_OF_PINNED_TEXT = "59b57997cd22ab7c17a4f50df2cef239e9b5967630ff42ac3091f3fcc8c88e76"


def test_v3_cache_key_is_unchanged():
    # Computed with the committed v3 code before v4 existed. If this fails, every v3
    # answer in data/llm_cache/ would be lost to the full run's reuse.
    assert (
        cache_key("gemini:gemini-3.5-flash-lite", "Name: Sample: Pinned Award", PREVIOUS_VERSION, SCHEMA_V3)
        == V3_KEY_OF_PINNED_TEXT
    )


def test_v4_is_v3_plus_deadline():
    assert PROMPT_VERSION == "v4" and PREVIOUS_VERSION == "v3"
    assert FIELDS == FIELDS_V3 + ["deadline"] and "deadline" not in SCHEMA_V3["properties"]
    assert SCHEMA["properties"]["deadline"] == {"type": ["string", "null"]}
    assert PROMPT_V3.replace("\nScholarship listing:\n", DEADLINE_RULE + "\nScholarship listing:\n") == PROMPT
    assert cache_key("m", "t") != cache_key("m", "t", PREVIOUS_VERSION, SCHEMA_V3)


DEADLINE_TEXT = "Name: Sample: Award\n\nDescription:\nSample: Deadline: March 8, 2027."


def deadline_flags(deadline, text=DEADLINE_TEXT):
    return [
        f
        for f in validate(json.dumps(good_answer(min_gpa=None, amount=None, deadline=deadline)), text)[1]
        if f.startswith("deadline")
    ]


def test_deadline_in_text_has_no_flag():
    assert deadline_flags("2027-03-08") == [] and deadline_flags(None) == []


@pytest.mark.parametrize("bad", ["March 8, 2027", "2027-3-8", "2027-02-30", "08/03/2027", 20270308])
def test_deadline_must_be_a_real_iso_date(bad):
    assert deadline_flags(bad) and (
        "YYYY-MM-DD" in deadline_flags(bad)[0] or "a string" in deadline_flags(bad)[0]
    )


def test_deadline_year_and_day_must_appear_in_text():
    assert deadline_flags("2028-03-08") == ["deadline: 2028-03-08 year not found in text"]
    assert deadline_flags("2027-03-09") == ["deadline: 2027-03-09 day not found in text"]
    assert deadline_flags("2026-03-09") == ["deadline: 2026-03-09 year and day not found in text"]
    assert deadline_flags("2027-04-08") == []  # the month isn't checked: it is usually a word


def test_v3_answer_is_checked_against_v3_fields():
    v3_answer = json.dumps({k: v for k, v in good_answer().items() if k != "deadline"})
    assert validate(v3_answer, SAMPLE_TEXT, FIELDS_V3)[1] == []
    assert validate(v3_answer, SAMPLE_TEXT)[1] == ["missing fields: deadline"]


def put_v3_answer(cache, name, record_):
    v3_answer = {k: v for k, v in good_answer().items() if k != "deadline"}
    cache.put(
        cache_key(name, record_text(record_), PREVIOUS_VERSION, SCHEMA_V3),
        json.dumps(v3_answer),
        name,
        prompt_version=PREVIOUS_VERSION,
    )


def test_full_run_reuses_v3_answers_and_sends_the_rest(tmp_path):
    cache, extractor = Cache(tmp_path), CountingExtractor()
    sample = [("uhd", record(1)), ("uhd", record(2))]
    put_v3_answer(cache, extractor.name, record(1))
    results, stats = extract.run_extraction(sample, extractor, cache, reuse_previous=True)
    assert extractor.api_calls == 1 and stats["reused_previous"] == 1
    assert [r["prompt_version"] for r in results] == ["v3", "v4"]
    assert not any(f.startswith("missing") for f in results[0]["flags"])  # judged as a v3 answer


def test_refresh_sources_skip_v3_reuse(tmp_path):
    cache, extractor = Cache(tmp_path), CountingExtractor()
    put_v3_answer(cache, extractor.name, record(1))
    results, stats = extract.run_extraction(
        [("uhd", record(1))], extractor, cache, reuse_previous=True, refresh={"uhd"}
    )
    assert extractor.api_calls == 1 and results[0]["prompt_version"] == "v4" and not stats["reused_previous"]


def test_sample_runs_never_reuse_v3(tmp_path):
    cache, extractor = Cache(tmp_path), CountingExtractor()
    put_v3_answer(cache, extractor.name, record(1))
    extract.run_extraction([("uhf", record(1))], extractor, cache)
    assert extractor.api_calls == 1


def test_full_run_refresh_and_dry_run_columns(tmp_path, monkeypatch, capsys):
    write_all_data(
        tmp_path, {"uhd": [status_record(1), status_record(2)], "txstate": [status_record(3, "open")]}
    )
    cache = Cache(tmp_path / "llm_cache")
    for n in (1, 3):
        put_v3_answer(cache, "gemini:gemini-3.5-flash-lite", status_record(n, "open" if n == 3 else None))
    monkeypatch.setattr(extract, "DATA", tmp_path)
    ledger = extract.UsageLedger(tmp_path / "extracted" / "usage.json", now=fixed_day(10))

    def dry(refresh):
        extract.run_all(
            Namespace(model=None, limit=None, dry_run=True, refresh=refresh),
            cache=cache,
            ledger=ledger,
            config_path=tmp_path / "config.json",
        )
        out = capsys.readouterr().out
        return {
            line.split()[1] if line.startswith("*") else line.split()[0]: line.split()[-3:]
            for line in out.splitlines()
            if line.strip()
        }

    assert dry(None)["uhd"] == ["0", "1", "1"]  # cached, v3 reuse, to run
    assert dry(["uhd"])["uhd"] == ["0", "0", "2"]  # refreshed: both run on v4
    assert dry(["uhd"])["txstate"] == ["0", "1", "0"]
    with pytest.raises(SystemExit, match="--refresh: no scraped records for nope"):
        dry(["nope"])


def test_refresh_needs_all(monkeypatch):
    monkeypatch.setattr("sys.argv", ["extract.py", "--refresh", "uhd"])
    with pytest.raises(SystemExit):
        extract.main()


def test_deadline_15_is_a_deadline_only_holdout(tmp_path):
    assert extract.SAMPLES["deadline_15"] == {"holdout": True, "fields": ["deadline"]}
    path = tmp_path / "labels.json"
    extract.write_labels(path, frozen_sample(2), ["deadline"])
    records = json.loads(path.read_text())["records"]
    assert [r["labels"] for r in records] == [{"deadline": "TODO"}, {"deadline": "TODO"}]
    assert extract.holdout_blocked("deadline_15", path)  # TODO left: the model won't run yet


# --- deadline check: numeric dates and two-digit years ---------------------------------


def text_with(sentence):
    return f"Name: Sample: Award\n\nDescription:\nSample: {sentence}"


@pytest.mark.parametrize(
    "sentence, deadline",
    [
        ("APPLICATION DEADLINE - 10/1/26 at 11:59pm", "2026-10-01"),  # two-digit year, month first
        ("Deadline: 10/01/2026", "2026-10-01"),  # zero-padded, four-digit year
        ("Deadline: 1/31/27", "2027-01-31"),
        ("Deadline: 31/01/2027", "2027-01-31"),  # day first
        ("Deadline: 10-1-26", "2026-10-01"),  # dashes
        ("Deadline: 10.1.26", "2026-10-01"),  # dots
        ("Deadline: 2027-01-31", "2027-01-31"),  # ISO in the text
        ("Apply by October 1, '26", "2026-10-01"),  # month name, two-digit year
        ("Apply by Oct. 1st 26", "2026-10-01"),
        ("Deadline: March 8, 2027", "2027-03-08"),  # the old rule still works
    ],
)
def test_deadline_written_as_a_date_has_no_flag(sentence, deadline):
    assert deadline_flags(deadline, text_with(sentence)) == []


@pytest.mark.parametrize(
    "sentence, deadline",
    [
        ("APPLICATION DEADLINE - 10/1/26", "2026-10-02"),  # different day
        ("APPLICATION DEADLINE - 10/1/26", "2027-10-01"),  # different year
        ("APPLICATION DEADLINE - 10/1/26", "2026-11-01"),  # different month, day not in text either
        ("Complete 26 credit hours. Deadline: October 1.", "2026-10-01"),  # a stray 26 is not a year
        ("Spring 26 term. Apply early.", "2026-03-26"),  # no date written at all
        ("Deadline: 13/13/26", "2026-01-13"),  # not a real date in either order
    ],
)
def test_deadline_not_written_in_the_text_is_still_flagged(sentence, deadline):
    flags = deadline_flags(deadline, text_with(sentence))
    assert flags and "not found in text" in flags[0]


def test_ambiguous_numeric_date_accepts_both_readings():
    # "10/1/26" is Oct 1 in US order, Jan 10 day first; the check can't tell, so it accepts either.
    assert deadline_flags("2026-01-10", text_with("Deadline: 10/1/26")) == []


def test_the_deadline_15_two_digit_year_case():
    # deadline_15 #2: the correct answer used to be flagged "year not found in text".
    sentence = "SPRING 2027 APPLICATION DEADLINE (fall 2027 abroad) - 10/1/26 at 11:59pm"
    assert deadline_flags("2026-10-01", text_with(sentence)) == []
