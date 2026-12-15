"""Clean the full-run extraction: drop what Pathfund doesn't show, normalize values, dedupe.

Usage:
    python validate_clean.py                      # the current full run:
                                                  #   data/extracted/all.gemini-3.5-flash-lite.<prompt>.json
    python validate_clean.py --today 2027-01-15   # judge deadlines as of another date
    python validate_clean.py --extracted data/extracted/all.gemini-3.5-flash-lite.v3.json   # an older run

Reads the extraction file plus data/scraped/<source>.json (joined on "<source>:<url>"),
makes no LLM calls, and writes (all git-ignored, local only):
    data/clean/scholarships.json   kept records: scraped fields + normalized eligibility
    data/clean/dropped.json        dropped records, each with its reason
    data/clean/report.txt          the report printed at the end

Order: drop rules (validation/rules.py) -> normalize kept records (validation/normalize.py)
-> study-at schools (an outside award's destination moves from schools to "study_at")
-> implicit source schools -> dedupe. Each kept record's "schools_source" says where its
schools came from: "text" (extracted), "source" (inferred from the university site that
lists it; see rules.source_schools) or null (no school restriction). Extraction flags stay
on every record; flagged values are never changed.
"""

import argparse
import json
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import extract
from validation.normalize import normalize_eligibility
from validation.rules import (
    REASONS,
    dedupe,
    drop_reason,
    resolve_deadline,
    source_schools,
    study_at_schools,
)

DATA = Path(__file__).resolve().parent / "data"
DEFAULT_EXTRACTED = extract.output_path(extract.ALL_MODEL, sample_name=extract.ALL_NAME)

# Scraped fields copied onto each clean record.
SCRAPED_FIELDS = [
    "name",
    "url",
    "section",
    "description",
    "amount",
    "amount_text",
    "deadline_text",
    "listing_status",
    "extra_fields",
]


def load_extracted(path):
    path = Path(path)
    if not path.exists():
        raise SystemExit(
            f"No extraction file at {path}. Run `python extract.py --all` first "
            f"(it fills that file a daily budget at a time), then rerun this."
        )
    return json.loads(path.read_text(encoding="utf-8"))["records"]


def listed_sources(data_dir):
    return [s["id"] for s in json.loads((Path(data_dir) / "sources.json").read_text(encoding="utf-8"))]


def load_scraped(data_dir, sources):
    """{"<source>:<url>": scraped record} for every source that has a scraped file."""
    by_key = {}
    for source in sources:
        path = Path(data_dir) / "scraped" / f"{source}.json"
        if path.exists():
            for r in json.loads(path.read_text(encoding="utf-8"))["scholarships"]:
                by_key[extract.record_key(source, r)] = r
    return by_key


def base_record(result, scraped):
    """One record in the clean shape, before rules: scraped fields + extraction output."""
    record = {"key": result["key"], "source": result["source"]}
    for field in SCRAPED_FIELDS:
        record[field] = scraped.get(field)
    if not record["description"]:
        record["description"] = scraped.get("summary")
    record.update(
        {
            "eligibility": result.get("output"),
            "flags": list(result.get("flags") or []),
            "deadline": None,
            "deadline_source": None,
            "schools_source": None,
            "study_at": None,
            "notes": [],
            "original": {},
            "duplicates_dropped": [],
        }
    )
    return record


def clean(extracted, scraped_by_key, today, source_order):
    """Return (kept, dropped, stats). Pure: reads nothing, writes nothing."""
    stats = {
        "by_source": defaultdict(Counter),
        "reasons": Counter(),
        "deadline_sources": Counter(),
        "normalized": Counter(),
        "unrecognized_schools": Counter(),
        "generic_schools": Counter(),
        "duplicates": Counter(),
        "schools_source": Counter(),
        "study_at": 0,
    }
    kept, dropped = [], []
    for result in extracted:
        source = result["source"]
        stats["by_source"][source]["extracted"] += 1
        scraped = scraped_by_key.get(result["key"])
        if scraped is None:
            # Not guessed from the extraction file: the scraped record is the source of truth.
            record = {
                "key": result["key"],
                "source": source,
                "name": result.get("name"),
                "url": result.get("url"),
                "eligibility": result.get("output"),
                "flags": list(result.get("flags") or []),
                "reason": "no_scraped_record",
            }
            dropped.append(record)
            continue
        record = base_record(result, scraped)
        deadline, deadline_source, note = resolve_deadline(scraped, record["eligibility"], record["flags"])
        record["deadline"] = deadline.isoformat() if deadline else None
        record["deadline_source"] = deadline_source
        if note:
            record["notes"].append(note)
        stats["deadline_sources"][deadline_source or "unknown"] += 1
        reason = drop_reason(scraped, record["eligibility"], deadline, today)
        if reason:
            dropped.append({**record, "reason": reason})
            continue
        record["eligibility"], record["original"] = normalize_eligibility(
            record["eligibility"], record["flags"], stats["unrecognized_schools"], stats["generic_schools"]
        )
        for field in record["original"]:
            stats["normalized"][field] += 1
        # Gates Cambridge names Cambridge because winners study there: not a restriction.
        study_at = study_at_schools(source, record.get("section"), record["eligibility"], record["flags"])
        if study_at:
            record["eligibility"]["schools"], record["study_at"] = [], study_at
            record["notes"].append(f"{', '.join(study_at)}: where the winner studies, not a requirement")
            stats["study_at"] += 1
        # No school named in the text: the university site it's listed on is the restriction.
        inferred = source_schools(source, record.get("section"), record["eligibility"], record["flags"])
        if inferred:
            record["eligibility"]["schools"] = inferred
            record["schools_source"] = "source"
            record["notes"].append(f"schools inferred from source {source}, not stated in the text")
        elif record["eligibility"].get("schools"):
            record["schools_source"] = "text"
        stats["schools_source"][record["schools_source"] or "none"] += 1
        kept.append(record)

    kept, duplicates = dedupe(kept, source_order)
    dropped.extend(duplicates)
    for d in duplicates:
        stats["duplicates"][d["duplicate_scope"]] += 1
    for d in dropped:
        stats["reasons"][d["reason"]] += 1
        stats["by_source"][d["source"]][d["reason"]] += 1
    for r in kept:
        stats["by_source"][r["source"]]["kept"] += 1
    return kept, dropped, stats


def not_extracted_yet(data_dir, extracted_keys):
    """Per source: records the full run will extract but hasn't yet."""
    sample, _ = extract.all_records(data_dir)
    return Counter(source for source, r in sample if extract.record_key(source, r) not in extracted_keys)


SHORT = {
    "no_scraped_record": "no_scr",
    "extraction_failed": "failed",
    "ended": "ended",
    "directory_not_scholarship": "dir",
    "not_current_students": "not_cur",
    "community_college_only": "cc_only",
    "deadline_passed": "deadline",
    "duplicate": "dup",
}


def format_report(stats, waiting, input_path, today, source_order):
    lines = [f"Validation of {input_path} (run date {today.isoformat()})", ""]
    head = f"  {'source':10}{'extracted':>10}{'kept':>6}{'dropped':>8}" + "".join(
        f"{SHORT[r]:>9}" for r in REASONS
    )
    lines.append(head + f"{'not extracted yet':>19}")
    sources = [s for s in source_order if s in stats["by_source"] or waiting.get(s)]
    sources += [s for s in stats["by_source"] if s not in sources]
    totals = Counter()
    for s in sources:
        c = stats["by_source"].get(s, Counter())
        dropped = sum(c[r] for r in REASONS)
        lines.append(
            f"  {s:10}{c['extracted']:>10}{c['kept']:>6}{dropped:>8}"
            + "".join(f"{c[r]:>9}" for r in REASONS)
            + f"{waiting.get(s, 0):>19}"
        )
        totals.update(c)
        totals["dropped"] += dropped
        totals["waiting"] += waiting.get(s, 0)
    lines.append(
        f"  {'TOTAL':10}{totals['extracted']:>10}{totals['kept']:>6}{totals['dropped']:>8}"
        + "".join(f"{totals[r]:>9}" for r in REASONS)
        + f"{totals['waiting']:>19}"
    )
    lines.append("  reasons: " + ", ".join(f"{SHORT[r]} = {r}" for r in REASONS))
    lines.append("")
    lines.append(
        "Dropped by reason: "
        + (", ".join(f"{r} {stats['reasons'][r]}" for r in REASONS if stats["reasons"][r]) or "none")
    )
    ds = stats["deadline_sources"]
    lines.append(
        f"Deadlines from: scraped field {ds['scraped']}, extraction {ds['extracted']}, "
        f"text {ds['text']}, unknown {ds['unknown']} (unknown deadlines are kept)"
    )
    n = stats["normalized"]
    lines.append(
        f"Normalized (records changed): schools {n['schools']}, majors {n['majors']}, "
        f"citizenship {n['requirements.citizenship']}, county {n['county']}"
    )
    src = stats["schools_source"]
    lines.append(
        f"Schools (kept records before dedupe): from the text {src['text']}, inferred from the source "
        f"{src['source']}, no restriction {src['none']}"
    )
    lines.append(f"Study-at awards (destination school is not a restriction): {stats['study_at']}")
    generic = stats["generic_schools"]
    if generic:
        lines.append(
            "Generic school names dropped (not a real school): "
            + ", ".join(f"{name} ({count})" for name, count in generic.most_common())
        )
    unknown = stats["unrecognized_schools"]
    if unknown:
        top = ", ".join(f"{name} ({count})" for name, count in unknown.most_common(15))
        lines.append(f"School names not in the alias table ({len(unknown)} distinct; kept as written): {top}")
    d = stats["duplicates"]
    lines.append(
        f"Duplicates dropped: {d['within_source']} within a source, {d['across_sources']} across sources"
    )
    return "\n".join(lines)


def run(extracted_path=DEFAULT_EXTRACTED, data_dir=DATA, out_dir=None, today=None):
    today = today or date.today()
    out_dir = Path(out_dir or Path(data_dir) / "clean")
    extracted = load_extracted(extracted_path)
    order = extract.source_order(listed_sources(data_dir))
    sources = order + sorted({r["source"] for r in extracted} - set(order))
    kept, dropped, stats = clean(extracted, load_scraped(data_dir, sources), today, order)
    waiting = not_extracted_yet(data_dir, {r["key"] for r in extracted})
    report = format_report(stats, waiting, extracted_path, today, order)

    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_date": today.isoformat(),
        "input": str(extracted_path),
    }
    (out_dir / "scholarships.json").write_text(
        json.dumps({**meta, "records": kept}, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "dropped.json").write_text(
        json.dumps({**meta, "records": dropped}, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "report.txt").write_text(report + "\n", encoding="utf-8")
    print(report)
    print(f"\n-> {out_dir}/scholarships.json ({len(kept)} kept), dropped.json ({len(dropped)}), report.txt")
    return kept, dropped, stats


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--extracted", default=DEFAULT_EXTRACTED, help="extraction file (default: the full run)"
    )
    parser.add_argument(
        "--today", type=date.fromisoformat, help="run date for the deadline rule (YYYY-MM-DD)"
    )
    args = parser.parse_args()
    run(args.extracted, today=args.today)


if __name__ == "__main__":
    main()
