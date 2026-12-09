"""Extract structured eligibility fields from a fixed sample of scraped scholarships.

Usage:
    python extract.py            # the 20-record sample
    python extract.py --limit 1  # only the first record of the sample (quick check)
    python extract.py --model gemini-3.5-flash-lite   # a different model from extract_config.json

Reads data/scraped/<source>.json and writes (all git-ignored, local only):
    data/extracted/sample_20.<model>.<prompt version>.json   the model's answers + validation flags
    data/labels/sample_20_labels.json  the same 20 records with every field "TODO",
                                       for you to fill in by hand (never overwritten)
Answers are cached in data/llm_cache/, so a rerun makes no API calls.
"""

import argparse
import json
import random
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from extraction import load_extractor
from extraction.base import FIELDS, PROMPT_VERSION, REQUIREMENT_KEYS, DailyQuotaExceeded, ExtractionFailed, record_text
from extraction.cache import Cache, cache_key
from extraction.validate import validate

DATA = Path(__file__).resolve().parent / "data"
SAMPLE_NAME = "sample_20"
SEED = 20261209  # fixed, so the sample is the same 20 records every run

# How many records to draw from each source and section (20 in total).
SAMPLE_PLAN = {
    "sjcd": {"main": 6, "flexible": 2},
    "uhf": {"main": 4, "flexible": 1},
    "pvamu": {"main": 4, "external": 3},
}

TODO = "TODO"  # "not labeled yet"; null in a label means "the text doesn't say"


def record_key(source, record):
    return f"{source}:{record['url']}"


def pick_spread(records, n, rng):
    """Pick n records spread across description lengths: sort by length, cut
    into n bands, pick one at random from each band. So the sample isn't all
    one-liners or all essays."""
    usable = sorted(
        (r for r in records if (r.get("description") or "").strip()),
        key=lambda r: (len(r["description"]), r["url"]),
    )
    if len(usable) <= n:
        return usable
    picks = []
    for i in range(n):
        band = usable[i * len(usable) // n:(i + 1) * len(usable) // n]
        picks.append(rng.choice(band))
    return picks


def select_sample(records_by_source, plan=SAMPLE_PLAN, seed=SEED):
    """The sample as a list of (source, record) pairs, in plan order."""
    rng = random.Random(seed)
    sample = []
    for source, sections in plan.items():
        for section, n in sections.items():
            group = [r for r in records_by_source[source] if r.get("section") == section]
            picked = pick_spread(group, n, rng)
            if len(picked) < n:
                print(f"note: {source}/{section} has only {len(picked)} usable records (wanted {n})")
            sample.extend((source, r) for r in picked)
    return sample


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


def output_path(model, prompt_version=PROMPT_VERSION):
    """One results file per model and prompt version, so comparing either never overwrites anything."""
    return DATA / "extracted" / f"{SAMPLE_NAME}.{model}.{prompt_version}.json"


def load_scraped(sources):
    return {s: json.loads((DATA / "scraped" / f"{s}.json").read_text(encoding="utf-8"))["scholarships"]
            for s in sources}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, help="only extract the first N records of the sample")
    parser.add_argument("--model", help="model to use instead of the default in extract_config.json")
    args = parser.parse_args()

    extractor = load_extractor(args.model)  # first, so an unknown --model fails before anything else
    sample = select_sample(load_scraped(SAMPLE_PLAN))
    write_labels(DATA / "labels" / f"{SAMPLE_NAME}_labels.json", sample)

    todo = sample[: args.limit] if args.limit else sample
    results, stats = run_extraction(todo, extractor, Cache())

    out_path = output_path(extractor.model)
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
