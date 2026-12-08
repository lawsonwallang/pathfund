"""Pathfund v0: semantic search over scholarships.

How it works:
1. Load scholarships from data/scholarships.json
2. Turn each one into a vector (an "embedding") that captures its meaning
3. Turn the student's profile into a vector the same way
4. Rank scholarships by cosine similarity (how close the two vectors point)
"""

import json
import sys
from pathlib import Path

import numpy as np
from fastembed import TextEmbedding

DATA_PATH = Path(__file__).parent / "data" / "scholarships.json"
MODEL_NAME = "BAAI/bge-small-en-v1.5"  # small, free, runs locally on CPU


def load_scholarships(path=DATA_PATH):
    with open(path) as f:
        return json.load(f)


def scholarship_to_text(s):
    # What we embed. Combining fields gives the model more to work with.
    return f"{s['name']}. {s['description']} Eligibility: {s['eligibility']}"


def embed(model, texts):
    vectors = np.array(list(model.embed(texts)))
    # Normalize so a plain dot product equals cosine similarity
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def search(profile, scholarships, model, top_k=5):
    doc_vectors = embed(model, [scholarship_to_text(s) for s in scholarships])
    query_vector = embed(model, [profile])[0]
    scores = doc_vectors @ query_vector
    ranked = np.argsort(scores)[::-1][:top_k]
    return [(scholarships[i], float(scores[i])) for i in ranked]


def main():
    profile = " ".join(sys.argv[1:]) or (
        "Black computer science student at University of Houston, "
        "works retail part time, member of NSBE, interested in AI"
    )
    print(f"Profile: {profile}\n")
    model = TextEmbedding(MODEL_NAME)
    for s, score in search(profile, load_scholarships(), model):
        print(f"{score:.3f}  {s['name']}")
        print(f"       {s['eligibility']}\n")


if __name__ == "__main__":
    main()
