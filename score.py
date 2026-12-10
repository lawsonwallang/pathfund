"""Score a model's extracted fields against the hand labels, field by field.

Usage:
    python score.py gemini-3.5-flash-lite.v2
    python score.py gemini-3.5-flash-lite.v1 gemini-3.5-flash-lite.v2   # both, plus a head-to-head

Each argument is a run: <model>.<prompt version>, read from data/extracted/<sample>.<run>.json.
Labels come from data/labels/<sample>_labels.json. --sample picks the sample (default sample_20):
    python score.py --sample holdout_15 gemini-3.5-flash-lite.v3
Prints per-field accuracy, overall accuracy, and every disagreement with the
source text the model saw, so you can judge who is right.

Comparison rules:
- lists compare as sets of lowercase, trimmed strings; [] counts as null
- text compares case-insensitively, trimmed
- numbers compare by value (1000 == 1000.0)
- true/false/null compare exactly (false = "says no", null = "doesn't say")
requirements.other is free text, so it isn't scored; it is shown side by side.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from extraction.base import record_text

DATA = Path(__file__).resolve().parent / "data"
DEFAULT_SAMPLE = "sample_20"
LABELS_PATH = DATA / "labels" / f"{DEFAULT_SAMPLE}_labels.json"

SCORED_FIELDS = [
    "level", "majors", "schools", "audience",
    "min_gpa", "amount",
    "state", "county", "city",
    "essay_required",
    "requirements.first_gen", "requirements.gender", "requirements.citizenship",
]


def get_field(answer, field):
    """Read a field; "requirements.gender" reads answer["requirements"]["gender"]."""
    if field.startswith("requirements."):
        return (answer.get("requirements") or {}).get(field.split(".", 1)[1])
    return answer.get(field)


def normalize(value):
    """Turn a value into something that compares by our rules."""
    if isinstance(value, list):
        items = frozenset(str(item).strip().lower() for item in value)
        return items or None  # [] means "no restriction", same as null
    if isinstance(value, str):
        return value.strip().lower() or None
    if isinstance(value, bool):
        # Tagged so True doesn't equal the number 1.0 (in Python, True == 1.0).
        return ("bool", value)
    if isinstance(value, (int, float)):
        return float(value)
    return value  # None


def compare_field(label, model):
    """None if they agree; otherwise what kind of mistake the model made:
    "guess" (label is null, model filled it in), "miss" (label has a value,
    model said null) or "different" (both have values that don't match)."""
    label, model = normalize(label), normalize(model)
    if label == model:
        return None
    if label is None:
        return "guess"
    if model is None:
        return "miss"
    return "different"


def find_todo(value):
    if value == "TODO":
        return True
    if isinstance(value, dict):
        return any(find_todo(v) for v in value.values())
    if isinstance(value, list):
        return any(find_todo(v) for v in value)
    return False


def load_labels(path=LABELS_PATH):
    records = json.loads(Path(path).read_text(encoding="utf-8"))["records"]
    unfinished = [r["name"] for r in records if find_todo(r["labels"])]
    if unfinished:
        raise SystemExit(f"Labels still contain \"TODO\": {', '.join(unfinished)}")
    return {r["key"]: r for r in records}


def load_answers(run, extracted_dir=None, sample=DEFAULT_SAMPLE):
    """A run's answers by record key; run = "<model>.<prompt version>", e.g.
    "gemini-3.5-flash-lite.v2". Records with no answer (failed) are left out."""
    path = Path(extracted_dir or DATA / "extracted") / f"{sample}.{run}.json"
    if not path.exists():
        raise SystemExit(f"No results for {run}: {path} (runs look like gemini-3.5-flash-lite.v2)")
    records = json.loads(path.read_text(encoding="utf-8"))["records"]
    return {r["key"]: r["output"] for r in records if r.get("output") is not None}


def score_model(labels, answers, keys=None):
    """Compare answers to labels on `keys` (default: every labeled record).

    Returns a dict with:
      fields: {field: Counter(correct=, total=, guess=, miss=, different=)}
      disagreements: one entry per record with at least one wrong field
      others: requirements.other side by side, per record (not scored)
      skipped: names of labeled records the model has no answer for
    """
    keys = list(labels) if keys is None else keys
    fields = {f: Counter() for f in SCORED_FIELDS}
    disagreements, others, skipped = [], [], []
    for key in keys:
        record = labels[key]
        answer = answers.get(key)
        if answer is None:
            skipped.append(record["name"])
            continue
        diffs = []
        for field in SCORED_FIELDS:
            label_value, model_value = get_field(record["labels"], field), get_field(answer, field)
            kind = compare_field(label_value, model_value)
            fields[field]["total"] += 1
            if kind is None:
                fields[field]["correct"] += 1
            else:
                fields[field][kind] += 1
                diffs.append({"field": field, "label": label_value, "model": model_value, "kind": kind})
        others.append({"name": record["name"],
                       "label": get_field(record["labels"], "requirements.other"),
                       "model": get_field(answer, "requirements.other")})
        if diffs:
            disagreements.append({"name": record["name"], "url": record["url"],
                                  "text": record_text(record), "diffs": diffs})
    return {"fields": fields, "disagreements": disagreements, "others": others, "skipped": skipped}


def overall(fields):
    correct = sum(c["correct"] for c in fields.values())
    total = sum(c["total"] for c in fields.values())
    return correct, total


def pct(correct, total):
    return f"{100 * correct / total:5.1f}%" if total else "    -"


def field_table(fields):
    lines = [f"  {'field':<26}{'correct':>9}{'acc':>8}{'guess':>7}{'miss':>6}{'diff':>6}"]
    for field, c in fields.items():
        lines.append(f"  {field:<26}{c['correct']:>4}/{c['total']:<4}{pct(c['correct'], c['total']):>8}"
                     f"{c['guess']:>7}{c['miss']:>6}{c['different']:>6}")
    correct, total = overall(fields)
    lines.append(f"  {'OVERALL':<26}{correct:>4}/{total:<4}{pct(correct, total):>8}"
                 f"{sum(c['guess'] for c in fields.values()):>7}"
                 f"{sum(c['miss'] for c in fields.values()):>6}"
                 f"{sum(c['different'] for c in fields.values()):>6}")
    return "\n".join(lines)


def show(value):
    return json.dumps(value, ensure_ascii=False)


def format_report(model, result):
    scored = len(result["others"])
    out = [f"=== {model}: {scored} records scored ===", field_table(result["fields"])]
    if result["skipped"]:
        out.append(f"  not answered (skipped): {', '.join(result['skipped'])}")
    out.append("  guess = model filled in a field your label leaves null; miss = model said null; "
               "diff = both set, different values")

    out.append(f"\n--- {model}: disagreements ({len(result['disagreements'])} records) ---")
    for d in result["disagreements"]:
        out.append(f"\n## {d['name']}\n{d['url']}")
        out.append("  | " + d["text"].replace("\n", "\n  | "))
        for diff in d["diffs"]:
            out.append(f"  -> {diff['field']} ({diff['kind']}): label={show(diff['label'])}  "
                       f"model={show(diff['model'])}")

    out.append(f"\n--- {model}: requirements.other, side by side (not scored) ---")
    for o in result["others"]:
        out.append(f"\n  {o['name']}\n    label: {show(o['label'])}\n    model: {show(o['model'])}")
    return "\n".join(out)


def head_to_head(labels, answers_by_model):
    """Per-field accuracy for every model on only the records all of them answered."""
    shared = [k for k in labels if all(k in answers for answers in answers_by_model.values())]
    results = {m: score_model(labels, a, shared) for m, a in answers_by_model.items()}
    width = max(len(m) for m in results) + 2
    lines = [f"=== head-to-head on the {len(shared)} records every model answered ===",
             f"  {'field':<26}" + "".join(f"{m:>{width}}" for m in results)]
    for field in SCORED_FIELDS:
        cells = "".join(f"{pct(r['fields'][field]['correct'], r['fields'][field]['total']):>{width}}"
                        for r in results.values())
        lines.append(f"  {field:<26}{cells}")
    lines.append(f"  {'OVERALL':<26}" + "".join(f"{pct(*overall(r['fields'])):>{width}}" for r in results.values()))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("models", nargs="+", metavar="run",
                        help="<model>.<prompt version>, as in data/extracted/<sample>.<run>.json")
    parser.add_argument("--sample", default=DEFAULT_SAMPLE, help="which sample (default sample_20)")
    args = parser.parse_args()

    labels = load_labels(DATA / "labels" / f"{args.sample}_labels.json")
    answers_by_model = {m: load_answers(m, sample=args.sample) for m in args.models}
    for model, answers in answers_by_model.items():
        print(format_report(model, score_model(labels, answers)))
        print()
    if len(answers_by_model) > 1:
        print(head_to_head(labels, answers_by_model))


if __name__ == "__main__":
    sys.exit(main())
