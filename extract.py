"""Extract structured eligibility fields from a fixed sample of scraped scholarships.

Usage:
    python extract.py            # the 20-record sample
    python extract.py --limit 1  # only the first record of the sample (quick check)
    python extract.py --model gemini-3.5-flash-lite   # a different model from extract_config.json
    python extract.py --sample holdout_15             # the 15-record holdout (only once labeled)

Reads the frozen sample data/eval/samples/<sample>.json and writes (all git-ignored, local only):
    data/extracted/<sample>.<model>.<prompt version>.json   the model's answers + validation flags
    data/labels/<sample>_labels.json   the same records with every field "TODO",
                                       for you to fill in by hand (never overwritten)
Answers are cached in data/llm_cache/, so a rerun makes no API calls.
"""

import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from extraction import load_extractor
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


def run_extraction(sample, extractor, cache):
    """Extract (or read from cache) and validate each record. Returns (results, stats)."""
    results = []
    stats = Counter()
    for i, (source, record) in enumerate(sample, 1):
        text = record_text(record)
        key = cache_key(extractor.name, text)
        print(f"[{i}/{len(sample)}] {source}/{record.get('section')}: {record.get('name')}")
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


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, help="only extract the first N records of the sample")
    parser.add_argument("--model", help="model to use instead of the default in extract_config.json")
    parser.add_argument("--sample", default=DEFAULT_SAMPLE, choices=SAMPLES, help="which named sample")
    args = parser.parse_args()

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
