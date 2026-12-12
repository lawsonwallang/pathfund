"""Batch mode (--batch N): wrapper prompt, answer shape checks, fallback, cache and budget.
All offline: a fake extractor or a fake Gemini client, never the API."""

import json
import re
from argparse import Namespace

import pytest
from test_extraction import (
    fixed_day,
    full_run,
    good_answer,
    make_gemini,
    record,
    status_record,
    write_all_data,
)

import extract
from extraction.base import PROMPT, PROMPT_VERSION, ExtractionFailed, record_text
from extraction.batch import (
    BATCH_PROMPT,
    BATCH_SCHEMA,
    BatchMismatch,
    batch_ids,
    batch_text,
    batch_version,
    make_batches,
    parse_batch,
)
from extraction.cache import Cache, cache_key

ID_RE = re.compile(r"^### Listing ID: (R\d+)$", re.MULTILINE)


class BatchFake:
    """A fake extractor that understands batch calls: it answers every listing ID
    it finds. `bad` maps a batch call number (1, 2, ...) to what to return instead
    (a raw string or an exception). Single calls return a good answer."""

    def __init__(self, bad=None, name="gemini:gemini-3.5-flash-lite", max_attempts=2):
        self.name = name
        self.model = name.split(":", 1)[1]
        self.max_attempts = max_attempts
        self.bad = bad or {}
        self.api_calls = 0
        self.batch_calls = 0
        self.single_calls = 0

    def extract(self, text, prompt=None, schema=None):
        self.api_calls += 1
        if prompt is None:
            self.single_calls += 1
            return json.dumps(good_answer())
        assert prompt == BATCH_PROMPT and schema == BATCH_SCHEMA
        self.batch_calls += 1
        if self.batch_calls in self.bad:
            outcome = self.bad[self.batch_calls]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        return json.dumps([{"id": i, "answer": good_answer()} for i in ID_RE.findall(text)])


def sample_of(n):
    return [("uhf", record(i)) for i in range(1, n + 1)]


# --- the wrapper prompt and the answer shape --------------------------------------


def test_batch_prompt_contains_the_single_prompt_unchanged():
    assert BATCH_PROMPT.endswith(PROMPT)
    assert BATCH_SCHEMA["items"]["properties"]["answer"]["required"][0] == "level"


def test_batch_text_marks_each_record_with_a_short_id():
    text = batch_text([record(1), record(2)])
    assert ID_RE.findall(text) == ["R1", "R2"]
    assert record_text(record(1)) in text and record_text(record(2)) in text


def test_parse_batch_returns_answers_in_order():
    raw = json.dumps([{"id": "R1", "answer": {"a": 1}}, {"id": "R2", "answer": {"a": 2}}])
    assert [json.loads(a) for a in parse_batch(raw, ["R1", "R2"])] == [{"a": 1}, {"a": 2}]


@pytest.mark.parametrize(
    "raw, reason",
    [
        ("not json", "not valid JSON"),
        (json.dumps({"id": "R1", "answer": {}}), "not a JSON array"),
        (json.dumps([{"id": "R1", "answer": {}}]), "expected 2 items, got 1"),
        (json.dumps([{"id": "R1", "answer": {}}] * 3), "expected 2 items, got 3"),
        (json.dumps([{"id": "R2", "answer": {}}, {"id": "R1", "answer": {}}]), "don't match"),
        (json.dumps([{"id": "R1", "answer": {}}, {"id": "R7", "answer": {}}]), "don't match"),
        (json.dumps([{"id": "R1", "answer": {}}, {"id": "R2"}]), "no answer"),
    ],
)
def test_parse_batch_rejects_answers_that_dont_line_up(raw, reason):
    with pytest.raises(BatchMismatch, match=reason):
        parse_batch(raw, ["R1", "R2"])


def test_gemini_batch_call_sends_the_batch_prompt_and_schema_once():
    extractor, _ = make_gemini(["[]", "{}"])
    extractor.extract("listings", prompt=BATCH_PROMPT, schema=BATCH_SCHEMA)
    extractor.extract("single")  # the next plain call is back to the eligibility prompt
    first, second = extractor.client.models.calls
    assert first["contents"] == BATCH_PROMPT + "listings"
    assert first["config"].response_json_schema == BATCH_SCHEMA
    assert second["contents"] == PROMPT + "single"
    assert extractor.api_calls == 2


# --- the batch run -------------------------------------------------------------


def test_batch_run_sends_one_request_per_batch_and_keeps_order(tmp_path):
    extractor = BatchFake()
    results, stats = extract.run_batch_extraction(sample_of(12), extractor, Cache(tmp_path), 5)
    assert extractor.batch_calls == 3 and extractor.single_calls == 0  # 5 + 5 + 2
    assert [r["url"] for r in results] == [r["url"] for _, r in sample_of(12)]
    assert all(r["mode"] == "batch" and r["output"] == good_answer() for r in results)
    assert all(r["prompt_version"] == batch_version(5) for r in results)
    assert stats["batches"] == 3 and stats["api"] == 12


def test_failed_batch_falls_back_to_single_mode_only_for_that_batch(tmp_path):
    bad = {2: json.dumps([{"id": "R1", "answer": good_answer()}])}  # 2nd batch: 1 item instead of 5
    extractor = BatchFake(bad=bad)
    results, stats = extract.run_batch_extraction(sample_of(10), extractor, Cache(tmp_path), 5)
    assert extractor.batch_calls == 2 and extractor.single_calls == 5
    assert [r["mode"] for r in results] == ["batch"] * 5 + ["single_fallback"] * 5
    assert "expected 5 items, got 1" in results[-1]["fallback_reason"]
    assert stats["batches"] == 1 and stats["batches_failed"] == 1 and stats["fallback_api"] == 5


def test_api_failure_of_a_batch_also_falls_back(tmp_path):
    extractor = BatchFake(bad={1: ExtractionFailed("503 UNAVAILABLE")})
    results, _ = extract.run_batch_extraction(sample_of(3), extractor, Cache(tmp_path), 5)
    assert extractor.single_calls == 3 and all(r["output"] is not None for r in results)


def test_failed_batch_is_not_cached_but_fallback_uses_the_single_cache(tmp_path):
    cache = Cache(tmp_path)
    extract.run_batch_extraction(sample_of(2), BatchFake(bad={1: "oops"}), cache, 5)
    for _, r in sample_of(2):
        assert cache.get(cache_key("gemini:gemini-3.5-flash-lite", record_text(r))) is not None
        assert (
            cache.get(
                cache_key("gemini:gemini-3.5-flash-lite", record_text(r), prompt_version=batch_version(5))
            )
            is None
        )


def test_batch_answers_are_cached_apart_from_single_and_other_sizes(tmp_path):
    cache = Cache(tmp_path)
    extract.run_batch_extraction(sample_of(5), BatchFake(), cache, 5)
    rerun = BatchFake()
    results, stats = extract.run_batch_extraction(sample_of(5), rerun, cache, 5)
    assert rerun.api_calls == 0 and stats["cached"] == 5 and all(r["from_cache"] for r in results)
    # Single mode and batch 3 don't see the batch-5 answers.
    single = BatchFake()
    extract.run_extraction(sample_of(5), single, cache)
    assert single.single_calls == 5
    other_size = BatchFake()
    extract.run_batch_extraction(sample_of(5), other_size, cache, 3)  # reuse_single is off by default
    assert other_size.batch_calls == 2
    assert batch_version(5) == f"{PROMPT_VERSION}+batch5.b2"


# --- b2: a batch never mixes sources --------------------------------------------


def test_make_batches_never_mixes_sources_and_keeps_leftovers_small():
    sources = ["sjcd"] * 8 + ["uhf"] * 5 + ["pvamu"] * 7
    batches = make_batches(sources, 5)
    assert [len(b) for b in batches] == [5, 3, 5, 5, 2]
    assert all(len({sources[p] for p in b}) == 1 for b in batches)
    assert sorted(p for b in batches for p in b) == list(range(20))


def test_make_batches_groups_a_source_even_when_its_records_are_apart():
    assert make_batches(["a", "b", "a", "b", "a"], 5) == [[0, 2, 4], [1, 3]]


def test_batch_run_sends_same_source_batches_and_returns_sample_order(tmp_path):
    sample = [("sjcd", record(i)) for i in range(1, 4)] + [("uhf", record(i)) for i in range(4, 7)]
    extractor = BatchFake()
    results, _ = extract.run_batch_extraction(sample, extractor, Cache(tmp_path), 5)
    assert extractor.batch_calls == 2  # sjcd 3, uhf 3: not one batch of 5 + one of 1
    assert [r["url"] for r in results] == [r["url"] for _, r in sample]


# --- reusing single-mode answers ---------------------------------------------------


def test_reuse_single_takes_single_answers_and_sends_only_the_rest(tmp_path):
    cache = Cache(tmp_path)
    extract.run_extraction(sample_of(3), BatchFake(), cache)  # records 1-3 answered in single mode
    extractor = BatchFake()
    results, stats = extract.run_batch_extraction(sample_of(5), extractor, cache, 5, reuse_single=True)
    assert extractor.batch_calls == 1 and extractor.single_calls == 0
    assert [r["mode"] for r in results] == ["single_cached"] * 3 + ["batch"] * 2
    assert results[0]["prompt_version"] == PROMPT_VERSION and results[0]["from_cache"]
    assert stats["single_cached"] == 3 and stats["cached"] == 3 and stats["api"] == 2


def test_batch_answer_wins_over_single_answer_when_both_are_cached(tmp_path):
    cache = Cache(tmp_path)
    extract.run_batch_extraction(sample_of(2), BatchFake(), cache, 5)
    extract.run_extraction(sample_of(2), BatchFake(), cache)
    results, _ = extract.run_batch_extraction(sample_of(2), BatchFake(), cache, 5, reuse_single=True)
    assert [r["mode"] for r in results] == ["batch", "batch"]


def test_sample_runs_do_not_reuse_single_answers(tmp_path):
    cache = Cache(tmp_path)
    extract.run_extraction(sample_of(5), BatchFake(), cache)
    extractor = BatchFake()
    extract.extract_records(sample_of(5), extractor, cache, batch=5)  # the default, as main() uses it
    assert extractor.batch_calls == 1


def test_only_uncached_records_are_batched(tmp_path):
    cache = Cache(tmp_path)
    extract.run_batch_extraction(sample_of(3), BatchFake(), cache, 5)  # records 1-3 cached
    extractor = BatchFake()
    results, stats = extract.run_batch_extraction(sample_of(7), extractor, cache, 5)
    assert extractor.batch_calls == 1 and stats["cached"] == 3 and len(results) == 7


def test_budget_stops_before_a_batch_that_might_not_fit(tmp_path):
    extractor = BatchFake(max_attempts=2)
    results, stats = extract.run_batch_extraction(sample_of(20), extractor, Cache(tmp_path), 5, budget=3)
    # Batch 1: 0 used + 2 attempts fits in 3. Batch 2: 1 + 2 fits. Batch 3: 2 + 2 = 4 > 3, stop.
    assert extractor.batch_calls == 2 and len(results) == 10 and stats["stopped_on_budget"] == 1


def test_fallback_records_also_stay_within_the_budget(tmp_path):
    extractor = BatchFake(bad={1: "oops"}, max_attempts=2)
    results, stats = extract.run_batch_extraction(sample_of(5), extractor, Cache(tmp_path), 5, budget=4)
    # 1 batch request, then single calls while 2 attempts still fit: 1 + 1 + 1 = 3, a 4th would need 5.
    assert extractor.api_calls == 3 and len(results) == 2 and stats["stopped_on_budget"] == 1


# --- --all with --batch ---------------------------------------------------------


def test_full_run_with_batch_counts_requests_not_records(tmp_path, monkeypatch, capsys):
    write_all_data(tmp_path, {"uhf": [status_record(i) for i in range(1, 13)]})
    extractor = BatchFake()
    ledger = full_run(tmp_path, monkeypatch, extractor, batch=5)
    assert extractor.api_calls == 3 and ledger.used_today() == 3
    out = json.loads(
        (tmp_path / "extracted" / f"all.gemini-3.5-flash-lite.{PROMPT_VERSION}.batch5-b2.json").read_text()
    )
    assert len(out["records"]) == 12 and out["prompt_version"] == f"{PROMPT_VERSION}.batch5-b2"
    assert "stopped: finished" in capsys.readouterr().out


def test_full_run_with_batch_never_pays_twice_for_single_answers(tmp_path, monkeypatch):
    records = [status_record(i) for i in range(1, 8)]
    write_all_data(tmp_path, {"uhf": records})
    cache = Cache(tmp_path / "llm_cache")
    extract.run_extraction([("uhf", r) for r in records[:4]], BatchFake(), cache)  # an earlier single run
    extractor = BatchFake()
    ledger = full_run(tmp_path, monkeypatch, extractor, batch=5)
    assert extractor.batch_calls == 1 and extractor.single_calls == 0  # only records 5-7
    assert ledger.used_today() == 1


def test_dry_run_with_batch_estimates_days_in_requests(tmp_path, monkeypatch, capsys):
    write_all_data(tmp_path, {"uhf": [status_record(i) for i in range(1, 51)]})
    monkeypatch.setattr(extract, "DATA", tmp_path)
    monkeypatch.setattr(extract, "load_extractor", lambda *a, **k: pytest.fail("no extractor in a dry run"))
    ledger = extract.UsageLedger(tmp_path / "extracted" / "usage.json", now=fixed_day(10))
    extract.run_all(
        Namespace(model=None, limit=None, dry_run=True, batch=5),
        cache=Cache(tmp_path / "llm_cache"),
        ledger=ledger,
        config_path=tmp_path / "config.json",
    )
    out = capsys.readouterr().out
    assert "Requests needed: 10 (1 request per up to 5 same-source records)" in out
    assert "Estimated days: 2 for everything" in out  # 10 requests at 9 a day


def test_dry_run_counts_batches_per_source_and_single_answers_as_cached(tmp_path, monkeypatch, capsys):
    write_all_data(
        tmp_path,
        {
            "uhf": [status_record(i) for i in range(1, 8)],
            "txstate": [status_record(i, "open") for i in range(8, 11)],
        },
    )
    Cache(tmp_path / "llm_cache").put(  # one uhf record already answered in single mode
        cache_key("gemini:gemini-3.5-flash-lite", record_text(status_record(1))), "{}", "x"
    )
    monkeypatch.setattr(extract, "DATA", tmp_path)
    ledger = extract.UsageLedger(tmp_path / "extracted" / "usage.json", now=fixed_day(10))
    extract.run_all(
        Namespace(model=None, limit=None, dry_run=True, batch=5),
        cache=Cache(tmp_path / "llm_cache"),
        ledger=ledger,
        config_path=tmp_path / "config.json",
    )
    out = capsys.readouterr().out
    # uhf: 6 to run -> 2 batches; txstate: 3 -> 1 batch. 9 records in one pile would be 2.
    assert "Requests needed: 3 " in out


def test_batch_must_be_at_least_two(monkeypatch):
    monkeypatch.setattr("sys.argv", ["extract.py", "--batch", "1"])
    with pytest.raises(SystemExit):
        extract.main()


def test_batch_ids():
    assert batch_ids(3) == ["R1", "R2", "R3"]
