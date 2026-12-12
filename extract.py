"""Extract structured eligibility fields from a fixed sample of scraped scholarships.

Usage:
    python extract.py            # the 20-record sample
    python extract.py --limit 1  # only the first record of the sample (quick check)
    python extract.py --model gemini-3.5-flash-lite   # a different model from extract_config.json
    python extract.py --sample holdout_15             # the 15-record holdout (only once labeled)
    python extract.py --all --dry-run                 # full run: what would run, and how many days
    python extract.py --all                           # full run: every open/no-status record, a daily budget at a time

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
"""

import argparse
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from extraction import CONFIG_PATH, extractor_settings, load_extractor
from extraction.base import FIELDS, PROMPT_VERSION, REQUIREMENT_KEYS, DailyQuotaExceeded, ExtractionFailed, record_text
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
}
DEFAULT_SAMPLE = "sample_20"

TODO = "TODO"  # "not labeled yet"; null in a label means "the text doesn't say"


def record_key(source, record):
    return f"{source}:{record['url']}"


def calls_made(extractor, stats):
    """API requests sent so far, retries included (the real extractor counts them)."""
    return getattr(extractor, "api_calls", stats["api"] + stats["failed"])


def run_extraction(sample, extractor, cache, budget=None, show_cached=True):
    """Extract (or read from cache) and validate each record. Returns (results, stats).

    budget: the most API requests this run may send (retries count). Before each
    uncached record the run stops if a full set of attempts might not fit, so it
    never goes over. None (the sample runs) means no limit.
    show_cached=False prints a line only for records that go to the API."""
    results = []
    stats = Counter()
    start_calls = calls_made(extractor, stats)
    for i, (source, record) in enumerate(sample, 1):
        text = record_text(record)
        key = cache_key(extractor.name, text)
        result = {
            "key": record_key(source, record),
            "source": source,
            "section": record.get("section"),
            "name": record.get("name"),
            "url": record.get("url"),
            "extractor": extractor.name,
            "prompt_version": PROMPT_VERSION,
            "cache_key": key,
        }
        raw = cache.get(key)
        result["from_cache"] = raw is not None
        if raw is None and budget is not None:
            used = calls_made(extractor, stats) - start_calls
            if used + getattr(extractor, "max_attempts", 1) > budget:
                print(f"Daily budget reached ({used}/{budget} requests): stopping. "
                      f"Rerun tomorrow; finished records are cached.")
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
        data, flags = validate(raw, text)
        result["output"] = data
        if data is None:
            result["raw"] = raw  # keep what the model said when it isn't even JSON
        result["flags"] = flags
        results.append(result)
    return results, stats


def blank_labels():
    labels = {field: TODO for field in FIELDS}
    labels["requirements"] = {key: TODO for key in REQUIREMENT_KEYS}
    return labels


def labels_file(sample):
    return {
        "instructions": (
            "Fill in each record's 'labels' by reading its text. Replace every \"TODO\" with the "
            "correct answer, or with null if the text doesn't state it. Use the same values the "
            "model may use: level from community_college / undergraduate / graduate; audience from "
            "current_student / high_school_senior / incoming_freshman / faculty_staff; state as a "
            "two-letter code. Lists are JSON lists, e.g. [\"undergraduate\"]."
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
                "labels": blank_labels(),
            }
            for source, r in sample
        ],
    }


def write_labels(path, sample):
    """Write the blank labels file, unless one exists: never overwrite hand work."""
    path = Path(path)
    if path.exists():
        print(f"labels: {path} already exists, left untouched")
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(labels_file(sample), indent=2, ensure_ascii=False), encoding="utf-8")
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
        return (f"{name} is a holdout: the model won't run on it until every label is filled in. "
                f"{left} record(s) in {path} still contain \"TODO\".")
    return None


def sample_path(sample_name):
    return DATA / "eval" / "samples" / f"{sample_name}.json"


def load_sample(sample_name, path=None):
    """The frozen sample as a list of (source, record) pairs, in saved order."""
    path = Path(path) if path else sample_path(sample_name)
    if not path.exists():
        raise SystemExit(f"No frozen sample at {path}. Samples are not re-drawn from data/scraped/; "
                         f"restore that file to run {sample_name}.")
    data = json.loads(path.read_text(encoding="utf-8"))
    return [(entry["source"], entry["record"]) for entry in data["records"]]


# --- full run (--all) ------------------------------------------------------------

ALL_NAME = "all"
# Full runs use flash-lite (500 requests/day), not the config default (20/day).
ALL_MODEL = "gemini-3.5-flash-lite"
# Houston-area sources go first, so they are done even if the run isn't finished.
HOUSTON_FIRST = ["uhf", "uhd", "tsu", "pvamu", "tmcf"]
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
        counts[source] = {"total": len(records), "ended": reasons["ended"], "empty": reasons["empty"],
                          "eligible": reasons[None]}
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


def plan_all(sample, extractor_name, cache):
    """Per-source counts of records already cached and still to run."""
    plan = {}
    for source, record in sample:
        row = plan.setdefault(source, {"cached": 0, "to_run": 0})
        cached = cache.get(cache_key(extractor_name, record_text(record))) is not None
        row["cached" if cached else "to_run"] += 1
    return plan


def print_dry_run(counts, plan, budget, left_today, model):
    print(f"Dry run: {model}, prompt {PROMPT_VERSION}. No API calls.\n")
    print(f"  {'source':10} {'total':>6} {'ended':>6} {'empty':>6} {'eligible':>9} {'cached':>7} {'to run':>7}")
    totals = Counter()
    for source, c in counts.items():
        p = plan.get(source, {"cached": 0, "to_run": 0})
        mark = "*" if source in HOUSTON_FIRST else " "
        print(f"{mark} {source:10} {c['total']:6} {c['ended']:6} {c['empty']:6} {c['eligible']:9} "
              f"{p['cached']:7} {p['to_run']:7}")
        totals.update({**c, **p})
    print(f"  {'TOTAL':10} {totals['total']:6} {totals['ended']:6} {totals['empty']:6} {totals['eligible']:9} "
          f"{totals['cached']:7} {totals['to_run']:7}")
    houston = sum(plan.get(s, {}).get("to_run", 0) for s in HOUSTON_FIRST)
    print(f"  * Houston-area, run first\n")
    print(f"Daily budget: {budget} requests ({left_today} left today).")
    print(f"Estimated days: {days_needed(totals['to_run'], left_today, budget)} for everything; "
          f"Houston-area done in {days_needed(houston, left_today, budget)} "
          f"(1 request per record; retries would add a little).")


def print_all_summary(results, counts, stats, used, budget, left_after, out_path):
    by_source = {}
    for r in results:
        row = by_source.setdefault(r["source"], Counter())
        row["done"] += r["output"] is not None
        row["failed"] += r["output"] is None
        row["flagged"] += bool(r["flags"]) and r["output"] is not None
    print(f"\nFull run -> {out_path}")
    print(f"  {'source':10} {'eligible':>9} {'done':>6} {'failed':>7} {'flagged':>8} {'remaining':>10}")
    totals = Counter()
    for source, c in counts.items():
        row = by_source.get(source, Counter())
        remaining = c["eligible"] - row["done"]
        print(f"  {source:10} {c['eligible']:9} {row['done']:6} {row['failed']:7} {row['flagged']:8} {remaining:10}")
        totals.update({"eligible": c["eligible"], "remaining": remaining, **row})
    print(f"  {'TOTAL':10} {totals['eligible']:9} {totals['done']:6} {totals['failed']:7} "
          f"{totals['flagged']:8} {totals['remaining']:10}")
    reason = ("daily budget reached" if stats["stopped_on_budget"] else
              "daily quota error from Google" if stats["stopped_on_daily_quota"] else "finished")
    print(f"  this run: {used} API requests ({stats['api']} records answered, {stats['cached']} from cache); "
          f"stopped: {reason}")
    print(f"  today: {budget - left_after}/{budget} requests used; "
          f"estimated days left: {days_needed(totals['remaining'], left_after, budget)}")


def run_all(args, cache=None, ledger=None, config_path=CONFIG_PATH):
    """The full run, or with args.dry_run only its plan. Never touches the eval samples."""
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    model = args.model or ALL_MODEL
    extractor_settings(config, model)  # refuses a model with no limits in the config
    budget = daily_budget(config, model)
    cache = cache or Cache(DATA / "llm_cache")
    ledger = ledger or UsageLedger(DATA / "extracted" / "usage.json")
    left_today = max(0, budget - ledger.used_today())

    sample, counts = all_records()
    if args.limit:
        sample = sample[: args.limit]
    if args.dry_run:
        # No extractor is built, so .env is never read and nothing is sent.
        name = f"{config['provider']}:{model}"
        print_dry_run(counts, plan_all(sample, name, cache), budget, left_today, model)
        return

    extractor = load_extractor(model, config_path=config_path)
    before = calls_made(extractor, Counter())
    try:
        results, stats = run_extraction(sample, extractor, cache, budget=left_today, show_cached=False)
    finally:
        used = calls_made(extractor, Counter()) - before
        ledger.add(used)  # record what was spent even if the run crashed

    out_path = output_path(extractor.model, sample_name=ALL_NAME)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out = {"extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "extractor": extractor.name, "prompt_version": PROMPT_VERSION, "records": results}
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print_all_summary(results, counts, stats, used, budget, max(0, left_today - used), out_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, help="only extract the first N records of the sample")
    parser.add_argument("--model", help="model to use instead of the default in extract_config.json")
    parser.add_argument("--sample", choices=SAMPLES, help=f"which named sample (default {DEFAULT_SAMPLE})")
    parser.add_argument("--all", action="store_true", help="extract every open or no-status scraped record")
    parser.add_argument("--dry-run", action="store_true", help="with --all: show what would run, call nothing")
    args = parser.parse_args()
    if args.all and args.sample:
        parser.error("--all and --sample can't be combined")
    if args.dry_run and not args.all:
        parser.error("--dry-run only works with --all")
    if args.all:
        return run_all(args)
    args.sample = args.sample or DEFAULT_SAMPLE

    sample = load_sample(args.sample)
    write_labels(labels_path(args.sample), sample)

    # The holdout check comes before the extractor exists, so a blocked run
    # never reads the API key or calls the API.
    blocked = holdout_blocked(args.sample, labels_path(args.sample))
    if blocked:
        raise SystemExit(blocked)

    extractor = load_extractor(args.model)
    todo = sample[: args.limit] if args.limit else sample
    results, stats = run_extraction(todo, extractor, Cache())

    out_path = output_path(extractor.model, sample_name=args.sample)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out = {"extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "extractor": extractor.name, "prompt_version": PROMPT_VERSION, "records": results}
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")

    flagged = [r for r in results if r["flags"]]
    flag_kinds = Counter(f.split(":")[0] for r in results for f in r["flags"])
    print(f"\n{extractor.name}: {len(results)}/{len(todo)} records -> {out_path}")
    print(f"  API calls:   {getattr(extractor, 'api_calls', stats['api'])} (records answered by API: {stats['api']})")
    print(f"  cache hits:  {stats['cached']}")
    print(f"  failed:      {stats['failed']}")
    print(f"  flagged:     {len(flagged)}" + (f"  by field: {dict(flag_kinds)}" if flag_kinds else ""))


if __name__ == "__main__":
    main()
