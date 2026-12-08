"""Pathfund: hybrid search over scholarships.

How it works:
1. Load scholarships from data/scholarships.json and a student from data/students/
2. Filter: drop scholarships the student is clearly not eligible for
3. Turn each remaining scholarship into a vector (an "embedding") that captures its meaning
4. Turn the student's profile text into a vector the same way
5. Rank by cosine similarity (how close the two vectors point), plus a small
   boost for more local scholarships
"""

import argparse
import json
from pathlib import Path

import numpy as np
from fastembed import TextEmbedding

DATA_DIR = Path(__file__).parent / "data"
DATA_PATH = DATA_DIR / "scholarships.json"
DEFAULT_STUDENT = DATA_DIR / "students" / "houston_cs.json"
MODEL_NAME = "BAAI/bge-small-en-v1.5"  # small, free, runs locally on CPU

# Added to the similarity score. Similarity scores usually sit close together
# (within ~0.1), so these are enough to break near-ties without letting a
# poorly matched local award beat a much better national one.
LOCAL_BOOST = {"school": 0.05, "city": 0.04, "county": 0.04, "state": 0.02, "national": 0.0}


def load_json(path):
    with open(path) as f:
        return json.load(f)


def norm(value):
    # Compare text without caring about case or stray spaces; leave other types alone.
    return value.strip().lower() if isinstance(value, str) else value


def check_eligibility(s, student):
    """Return (reason, notes).

    reason: None if the student can apply, otherwise why not.
    notes:  requirements we couldn't check because the student left that field blank.

    For the basic fields (level, major, school, GPA, location) a blank student
    field never excludes anything: better to show an award than to hide it by
    mistake. For "requirements" (like gender or first_gen) a blank field keeps
    the award but adds a note, so the student knows to check it themselves.
    """
    # List fields: the student's value must be in the scholarship's list (empty list = anyone)
    for field, student_field in [("level", "level"), ("majors", "major"), ("schools", "school")]:
        allowed = [norm(v) for v in s.get(field) or []]
        value = student.get(student_field)
        if allowed and value is not None and norm(value) not in allowed:
            return f"requires {student_field} in {s[field]}", []

    if s.get("min_gpa") is not None and student.get("gpa") is not None:
        if student["gpa"] < s["min_gpa"]:
            return f"requires GPA {s['min_gpa']}+", []

    # Location fields: must match exactly (null = anywhere)
    for field in ["state", "county", "city"]:
        required, value = s.get(field), student.get(field)
        if required is not None and value is not None and norm(value) != norm(required):
            return f"requires {field} {required}", []

    notes = []
    for key, required in (s.get("requirements") or {}).items():
        value = student.get(key)
        if value is None:
            notes.append(f"requires {key} = {json.dumps(required)}")
        elif norm(value) != norm(required):
            return f"requires {key} = {json.dumps(required)}", []

    return None, notes


def locality(s):
    """The most specific place restriction a scholarship has."""
    if s.get("schools"):
        return "school"
    for field in ["city", "county", "state"]:
        if s.get(field):
            return field
    return "national"


def scholarship_to_text(s):
    # What we embed. Combining fields gives the model more to work with.
    return f"{s['name']}. {s['description']} Eligibility: {s['eligibility']}"


def embed(model, texts):
    vectors = np.array(list(model.embed(texts)))
    # Normalize so a plain dot product equals cosine similarity
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def search(profile, student, scholarships, model, top_k=5):
    """Filter, then rank. Returns (results, excluded).

    results:  dicts with the scholarship, total score, similarity, boost, locality and notes
    excluded: (scholarship, reason) pairs for awards that were filtered out
    """
    eligible, excluded = [], []
    for s in scholarships:
        reason, notes = check_eligibility(s, student)
        if reason:
            excluded.append((s, reason))
        else:
            eligible.append((s, notes))

    if not eligible:
        return [], excluded

    # Only embed what survived the filter
    doc_vectors = embed(model, [scholarship_to_text(s) for s, _ in eligible])
    query_vector = embed(model, [profile])[0]
    similarities = doc_vectors @ query_vector

    results = []
    for (s, notes), similarity in zip(eligible, similarities):
        place = locality(s)
         # Only boost if the student filled in that field, so we know it really matched
        boost = LOCAL_BOOST[place] if student.get(place) else 0.0
        results.append({
            "scholarship": s,
            "score": float(similarity) + boost,
            "similarity": float(similarity),
            "boost": boost,
            "locality": place,
            "notes": notes,
        })
    results.sort(key=lambda r: r["score"], reverse=True)
    return results[:top_k], excluded


def main():
    parser = argparse.ArgumentParser(description="Find scholarships that fit a student.")
    parser.add_argument("profile", nargs="*", help="profile text (default: the student's 'about')")
    parser.add_argument("--student", default=DEFAULT_STUDENT, help="path to a student JSON file")
    parser.add_argument("--top", type=int, default=5, help="how many results to show")
    parser.add_argument("--show-excluded", action="store_true", help="list filtered-out scholarships")
    args = parser.parse_args()

    student = load_json(args.student)
    profile = " ".join(args.profile) or student["about"]
    scholarships = load_json(DATA_PATH)

    print(f"Student: {args.student}")
    print(f"Profile: {profile}\n")

    model = TextEmbedding(MODEL_NAME)
    results, excluded = search(profile, student, scholarships, model, top_k=args.top)

    print(f"Eligible: {len(scholarships) - len(excluded)} of {len(scholarships)}\n")
    for r in results:
        s = r["scholarship"]
        print(f"{r['score']:.3f}  (match {r['similarity']:.3f} + {r['locality']} {r['boost']:.3f})  {s['name']}")
        print(f"       {s['eligibility']}")
        for note in r["notes"]:
            print(f"       check eligibility: {note}")
        print()

    if args.show_excluded:
        print("Filtered out:")
        for s, reason in excluded:
            print(f"  {s['name']}: {reason}")


if __name__ == "__main__":
    main()
