"""Pathfund from the command line: find scholarships that fit a student.

The search itself (filters, ranking, SQL) lives in matching.py, shared with the API.
python search.py searches the real table; python search.py --sample the sample demo.
"""

import argparse
import json
from pathlib import Path

import psycopg
from fastembed import TextEmbedding

from matching import DATABASE_URL, MODEL_NAME, TABLES, check_notes, normalize_student, search

DATA_DIR = Path(__file__).parent / "data"
DATA_PATH = DATA_DIR / "scholarships.json"
DEFAULT_STUDENT = DATA_DIR / "students" / "houston_cs.json"


def load_json(path):
    """Read a JSON file."""
    with open(path) as f:
        return json.load(f)


def describe(r):
    """The lines printed under a result: the sample's eligibility text, or for a real
    record its award, deadline, link, and who it's for (saying when the school was
    inferred from the site that lists it). "Check eligibility" notes: check_notes()."""
    if "eligibility" in r:
        return [r["eligibility"]]
    award = r["amount_text"] or "amount not stated"
    deadline = r["deadline"].isoformat() if r["deadline"] else "deadline unknown"
    lines = [f"{award} | {deadline} | {r['apply_url'] or r['url']}"]
    if r.get("schools"):
        inferred = " (inferred from where it's listed)" if r.get("schools_source") == "source" else ""
        lines.append(f"for students at: {', '.join(r['schools'])}{inferred}")
    return lines


def main():
    parser = argparse.ArgumentParser(description="Find scholarships that fit a student.")
    parser.add_argument("profile", nargs="*", help="profile text (default: the student's 'about')")
    parser.add_argument("--student", default=DEFAULT_STUDENT, help="path to a student JSON file")
    parser.add_argument("--top", type=int, default=5, help="how many results to show")
    parser.add_argument("--show-excluded", action="store_true", help="list filtered-out scholarships")
    parser.add_argument("--sample", action="store_true", help="search the placeholder sample data instead")
    args = parser.parse_args()
    kind = "sample" if args.sample else "real"

    raw = load_json(args.student)
    # Student files have one "major"; the search takes a list (a double major gives two).
    student = normalize_student({**raw, "majors": [raw["major"]] if raw.get("major") else []})
    profile = " ".join(args.profile) or student["about"]

    print(f"Student: {args.student}")
    print(f"Profile: {profile}")
    print(f"Searching: {TABLES[kind]['table']}\n")

    model = TextEmbedding(MODEL_NAME)
    with psycopg.connect(DATABASE_URL) as conn:
        results, eligibility = search(conn, profile, student, model, top_k=args.top, kind=kind)

    excluded = [(name, reason) for name, reason in eligibility if reason]
    print(f"Eligible: {len(eligibility) - len(excluded)} of {len(eligibility)}\n")
    for r in results:
        print(
            f"{r['score']:.3f}  (match {r['similarity']:.3f} + {r['locality']} {r['boost']:.3f})  {r['name']}"
        )
        for line in describe(r):
            print(f"       {line}")
        for note in check_notes(r):
            print(f"       check eligibility: {note}")
        print()

    if args.show_excluded:
        print("Filtered out:")
        for name, reason in excluded:
            print(f"  {name}: {reason}")


if __name__ == "__main__":
    main()
