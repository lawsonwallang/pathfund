"""Extract structured eligibility fields from a fixed sample of scraped scholarships.

Usage:
    python extract.py            # the 20-record sample
    python extract.py --limit 1  # only the first record of the sample (quick check)
    python extract.py --model gemini-3.5-flash-lite   # a different model from extract_config.json
    python extract.py --sample holdout_15             # the 15-record holdout (only once labeled)
    python extract.py --all --dry-run                 # full run: what would run, and how many days
    python extract.py --all                           # full run: every open/no-status record,
                                                      #   a daily budget at a time
    python extract.py --batch 5                       # 5 records per request (works with --sample and --all)
    python extract.py --all --refresh uhd,tsu         # re-run those sources on the current prompt
                                                      #   (no v3 reuse)

A sample run reads the frozen sample data/eval/samples/<sample>.json and writes (all git-ignored, local only):
    data/extracted/<sample>.<model>.<prompt version>.json   the model's answers + validation flags
    data/labels/<sample>_labels.json   the same records with every field "TODO",
                                       for you to fill in by hand (never overwritten)
Answers are cached in data/llm_cache/, so a rerun makes no API calls.

--all reads every data/scraped/<id>.json listed in data/sources.json (Houston-area
sources first), skips ended records and empty descriptions, and writes
data/extracted/all.<model>.<prompt version>.json. It sends at most a safety share of
the model's daily limit per Pacific day (tracked in data/extracted/usage.json), then
stops; rerun the next day and it continues where it stopped.

--batch N sends N records per request (wrapper prompt in extraction/batch.py) and
writes <sample>.<model>.<prompt version>.batchN-<batch version>.json, e.g.
sample_20.gemini-3.5-flash-lite.v3.batch5-b1.json. A batch whose answer doesn't
line up with its records falls back to one request per record.
"""

import argparse
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from extraction import CONFIG_PATH, extractor_settings, load_extractor
from extraction.base import (
    FIELDS,
    FIELDS_V3,
    PREVIOUS_VERSION,
    PROMPT_VERSION,
    REQUIREMENT_KEYS,
    SCHEMA_V3,
    DailyQuotaExceeded,
    ExtractionFailed,
    record_text,
)
from extraction.batch import (
    BATCH_PROMPT,
    BATCH_SCHEMA,
    BatchMismatch,
    batch_ids,
    batch_text,
    batch_version,
    make_batches,
    parse_batch,
    run_name_version,
)
from extraction.cache import Cache, cache_key
from extraction.validate import validate
from score import find_todo

DATA = Path(__file__).resolve().parent / "data"

# Named samples. Each is frozen in data/eval/samples/<name>.json: the exact
# input records, so results and labels stay comparable even if a source is
# removed or re-scraped. A holdout is for honest measurement: the prompt was
# never tuned on it, and extract.py refuses to run the model on it until its
# labels are done.
SAMPLES = {
    "sample_20": {"holdout": False},
    "holdout_15": {"holdout": True},
    # utexas/uhd/tsu (no scraped deadline field), drawn with a fixed seed (stored in the
    # frozen file). Labeled and scored on deadline only.
    "deadline_15": {"holdout": True, "fields": ["deadline"]},
}
DEFAULT_SAMPLE = "sample_20"

TODO = "TODO"  # "not labeled yet"; null in a label means "the text doesn't say"


def record_key(source, record):
    return f"{source}:{record['url']}"


def calls_made(extractor, stats):
    """API requests sent so far, retries included (the real extractor counts them)."""
    return getattr(extractor, "api_calls", stats["api"] + stats["failed"])


def run_extraction(sample, extractor, cache, budget=None, show_cached=True, reuse_previous=False, refresh=()):
    """Extract (or read from cache) and validate each record. Returns (results, stats).

    budget: the most API requests this run may send (retries count). Before each
    uncached record the run stops if a full set of attempts might not fit, so it
    never goes over. None (the sample runs) means no limit.
    show_cached=False prints a line only for records that go to the API.
    reuse_previous=True (the full run): a record with no current answer but a cached
    PREVIOUS_VERSION (v3) answer uses that one, marked with its version, instead of
    paying again. Sources in `refresh` skip that reuse and get current answers."""
    results = []
    stats = Counter()
    start_calls = calls_made(extractor, stats)
    for i, (source, record) in enumerate(sample, 1):
        text = record_text(record)
        key, version, fields = cache_key(extractor.name, text), PROMPT_VERSION, FIELDS
        raw = cache.get(key)
        if raw is None and reuse_previous and source not in refresh:
            old_key = cache_key(extractor.name, text, PREVIOUS_VERSION, SCHEMA_V3)
            old = cache.get(old_key)
            if old is not None:
                raw, key, version, fields = old, old_key, PREVIOUS_VERSION, FIELDS_V3
                stats["reused_previous"] += 1
        result = {
            "key": record_key(source, record),
            "source": source,
            "section": record.get("section"),
            "name": record.get("name"),
            "url": record.get("url"),
            "extractor": extractor.name,
            "prompt_version": version,
            "cache_key": key,
        }
        result["from_cache"] = raw is not None
        if raw is None and budget is not None:
            used = calls_made(extractor, stats) - start_calls
            if used + getattr(extractor, "max_attempts", 1) > budget:
                print(
                    f"Daily budget reached ({used}/{budget} requests): stopping. "
                    f"Rerun tomorrow; finished records are cached."
                )
                stats["stopped_on_budget"] = 1
                break
        if raw is None or show_cached:
            print(f"[{i}/{len(sample)}] {source}/{record.get('section')}: {record.get('name')}")
        if raw is None:
            try:
                raw = extractor.extract(text)
            except ExtractionFailed as error:
                stats["failed"] += 1
                results.append({**result, "output": None, "flags": [f"extraction_failed: {error}"]})
                continue
            except DailyQuotaExceeded:
                print("Daily quota used up: stopping. Rerun tomorrow; finished records are cached.")
                stats["stopped_on_daily_quota"] = 1
                break
            cache.put(key, raw, extractor.name)
            stats["api"] += 1
        else:
            stats["cached"] += 1
        data, flags = validate(raw, text, fields)
        result["output"] = data
        if data is None:
            result["raw"] = raw  # keep what the model said when it isn't even JSON
        result["flags"] = flags
        results.append(result)
    return results, stats


def run_batch_extraction(sample, extractor, cache, size, budget=None, show_cached=True, reuse_single=False):
    """Like run_extraction, but uncached records go up to `size` at a time in one
    request, and a batch never mixes sources (make_batches).

    Answers are cached per record under the batch version (batch_version(size)),
    so they never mix with single-mode answers. reuse_single=True (the full run)
    also takes a record's single-mode cached answer when there is no batch answer,
    so nothing is paid for twice; sample runs leave it off, because they exist to
    measure batch answers. A batch whose answer doesn't line
    up (failed request, not an array, wrong count, wrong or out-of-order IDs) is
    never cached: its records fall back to run_extraction, i.e. plain single mode
    with the single-mode cache. The budget is checked before every batch and,
    inside run_extraction, before every fallback record. Returns (results, stats)
    in sample order."""
    version = batch_version(size)
    results = [None] * len(sample)
    stats = Counter()
    start_calls = calls_made(extractor, stats)
    attempts = getattr(extractor, "max_attempts", 1)

    def result_for(i, key, raw, from_cache, mode="batch"):
        source, record = sample[i]
        text = record_text(record)
        result = {
            "key": record_key(source, record),
            "source": source,
            "section": record.get("section"),
            "name": record.get("name"),
            "url": record.get("url"),
            "extractor": extractor.name,
            "prompt_version": PROMPT_VERSION if mode == "single_cached" else version,
            "cache_key": key,
            "from_cache": from_cache,
            "mode": mode,
        }
        data, flags = validate(raw, text)
        result["output"] = data
        if data is None:
            result["raw"] = raw
        result["flags"] = flags
        return result

    # Cached records cost nothing; only the rest are grouped into batches.
    todo = []
    for i, (source, record) in enumerate(sample):
        text = record_text(record)
        key, mode = cache_key(extractor.name, text, prompt_version=version), "batch"
        raw = cache.get(key)
        if raw is None and reuse_single:
            # Already answered in single mode: use that, don't pay again.
            key, mode = cache_key(extractor.name, text), "single_cached"
            raw = cache.get(key)
        if raw is None:
            todo.append(i)
            continue
        stats["cached"] += 1
        stats["single_cached"] += mode == "single_cached"
        if show_cached:
            print(f"[{i + 1}/{len(sample)}] {source}/{record.get('section')}: {record.get('name')} (cached)")
        results[i] = result_for(i, key, raw, from_cache=True, mode=mode)

    groups = [[todo[p] for p in batch] for batch in make_batches([sample[i][0] for i in todo], size)]
    for group in groups:
        used = calls_made(extractor, stats) - start_calls
        if budget is not None and used + attempts > budget:
            print(
                f"Daily budget reached ({used}/{budget} requests): stopping. "
                f"Rerun tomorrow; finished records are cached."
            )
            stats["stopped_on_budget"] = 1
            break
        records = [sample[i][1] for i in group]
        ids = batch_ids(len(group))
        print(f"batch of {len(group)} (records {', '.join(str(i + 1) for i in group)} of {len(sample)}):")
        for rid, i in zip(ids, group, strict=True):
            print(f"  {rid} {sample[i][0]}/{sample[i][1].get('section')}: {sample[i][1].get('name')}")
        try:
            raw = extractor.extract(batch_text(records), prompt=BATCH_PROMPT, schema=BATCH_SCHEMA)
            answers = parse_batch(raw, ids)
        except DailyQuotaExceeded:
            print("Daily quota used up: stopping. Rerun tomorrow; finished records are cached.")
            stats["stopped_on_daily_quota"] = 1
            break
        except (ExtractionFailed, BatchMismatch) as error:
            stats["batches_failed"] += 1
            print(f"  batch failed ({error}); falling back to single mode for these {len(group)} records")
            left = None if budget is None else budget - (calls_made(extractor, stats) - start_calls)
            sub_results, sub_stats = run_extraction([sample[i] for i in group], extractor, cache, budget=left)
            # Shorter on purpose when the fallback stopped on the budget or daily quota: the
            # records after the stop stay unanswered (None) and are retried on the next run.
            for i, r in zip(group, sub_results, strict=False):
                results[i] = {**r, "mode": "single_fallback", "fallback_reason": str(error)}
            stats["fallback_api"] += sub_stats["api"]
            stats["fallback_cached"] += sub_stats["cached"]
            stats["failed"] += sub_stats["failed"]
            if sub_stats["stopped_on_budget"] or sub_stats["stopped_on_daily_quota"]:
                stats["stopped_on_budget"] |= sub_stats["stopped_on_budget"]
                stats["stopped_on_daily_quota"] |= sub_stats["stopped_on_daily_quota"]
                break
            continue
        stats["batches"] += 1
        for i, answer in zip(group, answers, strict=True):
            key = cache_key(extractor.name, record_text(sample[i][1]), prompt_version=version)
            cache.put(key, answer, extractor.name, prompt_version=version)
            stats["api"] += 1
            results[i] = result_for(i, key, answer, from_cache=False)
    return [r for r in results if r is not None], stats


def extract_records(
    sample,
    extractor,
    cache,
    batch=None,
    budget=None,
    show_cached=True,
    reuse_single=False,
    reuse_previous=False,
    refresh=(),
):
    """Single mode by default; batch mode when batch (a size >= 2) is given.
    reuse_previous/refresh (v3 reuse) apply to single mode only."""
    if batch:
        return run_batch_extraction(
            sample, extractor, cache, batch, budget=budget, show_cached=show_cached, reuse_single=reuse_single
        )
    return run_extraction(
        sample,
        extractor,
        cache,
        budget=budget,
        show_cached=show_cached,
        reuse_previous=reuse_previous,
        refresh=refresh,
    )


def version_label(batch=None):
    """The prompt version in output file names: "v3", or "v3.batch5-b1" in batch mode."""
    return run_name_version(batch) if batch else PROMPT_VERSION


def blank_labels(fields=None):
    """Every field "TODO"; or only `fields` for a sample labeled on a few fields (deadline_15)."""
    if fields:
        return {field: TODO for field in fields}
    labels = {field: TODO for field in FIELDS}
    labels["requirements"] = {key: TODO for key in REQUIREMENT_KEYS}
    return labels


def labels_file(sample, fields=None):
    return {
        "instructions": (
            "Fill in each record's 'labels' by reading its text. Replace every \"TODO\" with the "
            "correct answer, or with null if the text doesn't state it. Use the same values the "
            "model may use: level from community_college / undergraduate / graduate; audience from "
            "current_student / high_school_senior / incoming_freshman / faculty_staff; state as a "
            "two-letter code; deadline as YYYY-MM-DD, only for an application deadline stated with a "
            'year in the text (null otherwise). Lists are JSON lists, e.g. ["undergraduate"].'
        ),
        "records": [
            {
                "key": record_key(source, r),
                "source": source,
                "section": r.get("section"),
                "name": r.get("name"),
                "url": r.get("url"),
                "amount_text": r.get("amount_text"),
                "description": r.get("description"),
                "extra_fields": r.get("extra_fields") or {},
                "labels": blank_labels(fields),
            }
            for source, r in sample
        ],
    }


def write_labels(path, sample, fields=None):
    """Write the blank labels file, unless one exists: never overwrite hand work."""
    path = Path(path)
    if path.exists():
        print(f"labels: {path} already exists, left untouched")
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(labels_file(sample, fields), indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"labels: wrote {path}")
    return True


def output_path(model, prompt_version=PROMPT_VERSION, sample_name=DEFAULT_SAMPLE):
    """One results file per sample, model and prompt version, so nothing overwrites anything."""
    return DATA / "extracted" / f"{sample_name}.{model}.{prompt_version}.json"


def labels_path(sample_name):
    return DATA / "labels" / f"{sample_name}_labels.json"


def unlabeled_count(path):
    """How many records in a labels file still contain "TODO"."""
    records = json.loads(Path(path).read_text(encoding="utf-8"))["records"]
    return sum(1 for r in records if find_todo(r["labels"]))


def holdout_blocked(name, path):
    """For a holdout sample, the reason the model may not run yet, or None."""
    if not SAMPLES[name]["holdout"]:
        return None
    left = unlabeled_count(path)
    if left:
        return (
            f"{name} is a holdout: the model won't run on it until every label is filled in. "
            f'{left} record(s) in {path} still contain "TODO".'
        )
    return None


def sample_path(sample_name):
    return DATA / "eval" / "samples" / f"{sample_name}.json"


def load_sample(sample_name, path=None):
    """The frozen sample as a list of (source, record) pairs, in saved order."""
    path = Path(path) if path else sample_path(sample_name)
    if not path.exists():
        raise SystemExit(
            f"No frozen sample at {path}. Samples are not re-drawn from data/scraped/; "
            f"restore that file to run {sample_name}."
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    return [(entry["source"], entry["record"]) for entry in data["records"]]


# --- full run (--all) ------------------------------------------------------------

ALL_NAME = "all"
# Full runs use flash-lite (500 requests/day), not the config default (20/day).
ALL_MODEL = "gemini-3.5-flash-lite"
# Houston-area sources go first, so they are done even if the run isn't finished.
HOUSTON_FIRST = ["uhf", "uh", "uh-cs", "uhd", "tsu", "pvamu", "tmcf"]
PACIFIC = ZoneInfo("America/Los_Angeles")  # the free-tier daily quota resets at midnight Pacific


def source_order(source_ids):
    """Houston-area sources first (in HOUSTON_FIRST order), then the rest as listed."""
    first = [s for s in HOUSTON_FIRST if s in source_ids]
    return first + [s for s in source_ids if s not in HOUSTON_FIRST]


def skip_reason(record):
    """Why a record is left out of the full run, or None to include it."""
    if record.get("listing_status") == "ended":
        return "ended"
    if not (record.get("description") or "").strip():
        return "empty"
    return None


def all_records(data_dir=None):
    """Every record to extract, in run order, plus per-source counts.
    Only sources in sources.json that have a scraped file are read."""
    data_dir = Path(data_dir or DATA)
    listed = [s["id"] for s in json.loads((data_dir / "sources.json").read_text(encoding="utf-8"))]
    sample, counts = [], {}
    for source in source_order(listed):
        path = data_dir / "scraped" / f"{source}.json"
        if not path.exists():
            continue
        records = json.loads(path.read_text(encoding="utf-8"))["scholarships"]
        reasons = Counter(skip_reason(r) for r in records)
        counts[source] = {
            "total": len(records),
            "ended": reasons["ended"],
            "empty": reasons["empty"],
            "eligible": reasons[None],
        }
        sample.extend((source, r) for r in records if skip_reason(r) is None)
    return sample, counts


def daily_budget(config, model):
    """Requests per day for a full run: the model's daily limit times rpd_safety."""
    return int(config["models"][model]["rpd"] * config["rpd_safety"])


class UsageLedger:
    """Requests sent by full runs per Pacific day, so a second run on the same day
    only gets what is left. Calls made outside --all are not counted; the safety
    margin covers them."""

    def __init__(self, path, now=None):
        self.path = Path(path)
        self.now = now or (lambda: datetime.now(PACIFIC))

    def today(self):
        return self.now().astimezone(PACIFIC).date().isoformat()

    def _read(self):
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def used_today(self):
        return self._read().get(self.today(), 0)

    def add(self, calls):
        data = self._read()
        data[self.today()] = data.get(self.today(), 0) + calls
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def days_needed(to_run, left_today, budget):
    """Run days for `to_run` requests: today's leftover first, then a full budget a day
    (assuming one request per record)."""
    if to_run <= 0:
        return 0
    today = min(to_run, left_today)
    later = to_run - today
    return (1 if today else 0) + math.ceil(later / budget)


def requests_for(per_source, batch=None):
    """Requests needed for uncached records, given as a count per source: one per
    record, or in batch mode one per batch, and batches never mix sources
    ({"a": 7, "b": 3} at batch 5 -> 2 + 1 = 3)."""
    return sum(math.ceil(n / batch) if batch else n for n in per_source)


def plan_all(sample, extractor_name, cache, batch=None, refresh=()):
    """Per-source counts: "cached" (a current-version answer), "reused" (a v3 answer
    the full run will reuse; single mode only, and not for sources in `refresh`) and
    "to_run". In batch mode a batch answer or a single-mode answer counts as cached."""
    plan = {}
    for source, record in sample:
        row = plan.setdefault(source, {"cached": 0, "reused": 0, "to_run": 0})
        text = record_text(record)
        cached = cache.get(cache_key(extractor_name, text)) is not None
        if batch and not cached:
            cached = (
                cache.get(cache_key(extractor_name, text, prompt_version=batch_version(batch))) is not None
            )
        if cached:
            row["cached"] += 1
        elif (
            not batch
            and source not in refresh
            and cache.get(cache_key(extractor_name, text, PREVIOUS_VERSION, SCHEMA_V3)) is not None
        ):
            row["reused"] += 1
        else:
            row["to_run"] += 1
    return plan


def print_dry_run(counts, plan, budget, left_today, model, batch=None):
    print(f"Dry run: {model}, prompt {version_label(batch)}. No API calls.\n")
    print(
        f"  {'source':10} {'total':>6} {'ended':>6} {'empty':>6} {'eligible':>9} {'cached':>7} "
        f"{PREVIOUS_VERSION + ' reuse':>9} {'to run':>7}"
    )
    totals = Counter()
    for source, c in counts.items():
        p = plan.get(source, {"cached": 0, "reused": 0, "to_run": 0})
        mark = "*" if source in HOUSTON_FIRST else " "
        print(
            f"{mark} {source:10} {c['total']:6} {c['ended']:6} {c['empty']:6} {c['eligible']:9} "
            f"{p['cached']:7} {p['reused']:9} {p['to_run']:7}"
        )
        totals.update({**c, **p})
    print(
        f"  {'TOTAL':10} {totals['total']:6} {totals['ended']:6} {totals['empty']:6} {totals['eligible']:9} "
        f"{totals['cached']:7} {totals['reused']:9} {totals['to_run']:7}"
    )
    print(
        f"  cached = {PROMPT_VERSION} answer; "
        f"{PREVIOUS_VERSION} reuse = an earlier {PREVIOUS_VERSION} answer is used as is (no deadline field); "
        f"--refresh SOURCES re-runs those on {PROMPT_VERSION}"
    )
    to_run = [p["to_run"] for p in plan.values()]
    houston = [plan[s]["to_run"] for s in HOUSTON_FIRST if s in plan]
    print("  * Houston-area, run first\n")
    print(f"Daily budget: {budget} requests ({left_today} left today).")
    per = f"1 request per up to {batch} same-source records" if batch else "1 request per record"
    print(f"Requests needed: {requests_for(to_run, batch)} ({per}).")
    print(
        f"Estimated days: {days_needed(requests_for(to_run, batch), left_today, budget)} for everything; "
        f"Houston-area done in {days_needed(requests_for(houston, batch), left_today, budget)} "
        f"({per}; retries and failed batches would add a little)."
    )


def print_all_summary(results, counts, stats, used, budget, left_after, out_path, batch=None):
    by_source = {}
    for r in results:
        row = by_source.setdefault(r["source"], Counter())
        row["done"] += r["output"] is not None
        row["failed"] += r["output"] is None
        row["flagged"] += bool(r["flags"]) and r["output"] is not None
    print(f"\nFull run -> {out_path}")
    print(f"  {'source':10} {'eligible':>9} {'done':>6} {'failed':>7} {'flagged':>8} {'remaining':>10}")
    totals = Counter()
    remaining_by_source = []
    for source, c in counts.items():
        row = by_source.get(source, Counter())
        remaining = c["eligible"] - row["done"]
        remaining_by_source.append(remaining)
        print(
            f"  {source:10} {c['eligible']:9} {row['done']:6} {row['failed']:7} "
            f"{row['flagged']:8} {remaining:10}"
        )
        totals.update({"eligible": c["eligible"], "remaining": remaining, **row})
    print(
        f"  {'TOTAL':10} {totals['eligible']:9} {totals['done']:6} {totals['failed']:7} "
        f"{totals['flagged']:8} {totals['remaining']:10}"
    )
    reason = (
        "daily budget reached"
        if stats["stopped_on_budget"]
        else "daily quota error from Google"
        if stats["stopped_on_daily_quota"]
        else "finished"
    )
    print(
        f"  this run: {used} API requests ({stats['api']} records answered, {stats['cached']} from cache, "
        f"{stats['reused_previous']} of them {PREVIOUS_VERSION} answers reused); stopped: {reason}"
    )
    if batch:
        print(
            f"  batches: {stats['batches']} ok, {stats['batches_failed']} fell back to single mode "
            f"({stats['fallback_api']} records answered by single calls, "
            f"{stats['fallback_cached']} from cache); "
            f"{stats['single_cached']} reused single-mode answers"
        )
    print(
        f"  today: {budget - left_after}/{budget} requests used; estimated days left: "
        f"{days_needed(requests_for(remaining_by_source, batch), left_after, budget)}"
    )


def run_all(args, cache=None, ledger=None, config_path=CONFIG_PATH):
    """The full run, or with args.dry_run only its plan. Never touches the eval samples."""
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    model = args.model or ALL_MODEL
    extractor_settings(config, model)  # refuses a model with no limits in the config
    budget = daily_budget(config, model)
    cache = cache or Cache(DATA / "llm_cache")
    ledger = ledger or UsageLedger(DATA / "extracted" / "usage.json")
    left_today = max(0, budget - ledger.used_today())

    batch = getattr(args, "batch", None)
    refresh = set(getattr(args, "refresh", None) or ())
    sample, counts = all_records()
    unknown = refresh - set(counts)
    if unknown:
        raise SystemExit(
            f"--refresh: no scraped records for {', '.join(sorted(unknown))} (sources: {', '.join(counts)})"
        )
    if args.limit:
        sample = sample[: args.limit]
    if args.dry_run:
        # No extractor is built, so .env is never read and nothing is sent.
        name = f"{config['provider']}:{model}"
        print_dry_run(counts, plan_all(sample, name, cache, batch, refresh), budget, left_today, model, batch)
        return

    extractor = load_extractor(model, config_path=config_path)
    before = calls_made(extractor, Counter())
    try:
        # Nothing already paid for is paid for again: reuse_single (batch mode) takes single-mode
        # answers, reuse_previous (single mode) takes v3 answers, except for --refresh sources.
        results, stats = extract_records(
            sample,
            extractor,
            cache,
            batch,
            budget=left_today,
            show_cached=False,
            reuse_single=True,
            reuse_previous=True,
            refresh=refresh,
        )
    finally:
        used = calls_made(extractor, Counter()) - before
        ledger.add(used)  # record what was spent even if the run crashed

    out_path = output_path(extractor.model, prompt_version=version_label(batch), sample_name=ALL_NAME)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out = {
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "extractor": extractor.name,
        "prompt_version": version_label(batch),
        "records": results,
    }
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print_all_summary(results, counts, stats, used, budget, max(0, left_today - used), out_path, batch)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--limit", type=int, help="only extract the first N records of the sample")
    parser.add_argument("--model", help="model to use instead of the default in extract_config.json")
    parser.add_argument("--sample", choices=SAMPLES, help=f"which named sample (default {DEFAULT_SAMPLE})")
    parser.add_argument("--all", action="store_true", help="extract every open or no-status scraped record")
    parser.add_argument(
        "--dry-run", action="store_true", help="with --all: show what would run, call nothing"
    )
    parser.add_argument(
        "--batch",
        type=int,
        metavar="N",
        help="send N records per request (N >= 2); failed batches fall back to single mode",
    )
    parser.add_argument(
        "--refresh",
        type=lambda s: [x.strip() for x in s.split(",") if x.strip()],
        metavar="SOURCES",
        help=f"with --all: re-run these sources (e.g. uhd,tsu) on "
        f"{PROMPT_VERSION} instead of reusing their {PREVIOUS_VERSION} answers",
    )
    args = parser.parse_args()
    if args.refresh and not args.all:
        parser.error("--refresh only works with --all")
    if args.batch is not None and args.batch < 2:
        parser.error("--batch needs N >= 2 (single mode is the default; leave --batch out for it)")
    if args.all and args.sample:
        parser.error("--all and --sample can't be combined")
    if args.dry_run and not args.all:
        parser.error("--dry-run only works with --all")
    if args.all:
        return run_all(args)
    args.sample = args.sample or DEFAULT_SAMPLE

    sample = load_sample(args.sample)
    write_labels(labels_path(args.sample), sample, SAMPLES[args.sample].get("fields"))

    # The holdout check comes before the extractor exists, so a blocked run
    # never reads the API key or calls the API.
    blocked = holdout_blocked(args.sample, labels_path(args.sample))
    if blocked:
        raise SystemExit(blocked)

    extractor = load_extractor(args.model)
    todo = sample[: args.limit] if args.limit else sample
    # Sample runs measure batch answers, so they never reuse single-mode answers.
    results, stats = extract_records(todo, extractor, Cache(), args.batch, reuse_single=False)

    out_path = output_path(extractor.model, prompt_version=version_label(args.batch), sample_name=args.sample)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out = {
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "extractor": extractor.name,
        "prompt_version": version_label(args.batch),
        "records": results,
    }
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")

    flagged = [r for r in results if r["flags"]]
    flag_kinds = Counter(f.split(":")[0] for r in results for f in r["flags"])
    print(f"\n{extractor.name}: {len(results)}/{len(todo)} records -> {out_path}")
    print(
        f"  API calls:   {getattr(extractor, 'api_calls', stats['api'])} "
        f"(records answered by API: {stats['api']})"
    )
    if args.batch:
        print(
            f"  batches:     {stats['batches']} ok, {stats['batches_failed']} fell back to single mode "
            f"({stats['fallback_api']} records by single calls, {stats['fallback_cached']} from single cache)"
        )
    print(f"  cache hits:  {stats['cached']}")
    print(f"  failed:      {stats['failed']}")
    print(f"  flagged:     {len(flagged)}" + (f"  by field: {dict(flag_kinds)}" if flag_kinds else ""))


if __name__ == "__main__":
    main()
