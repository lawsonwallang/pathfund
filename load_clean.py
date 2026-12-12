"""Load cleaned real records (data/clean/scholarships.json, from validate_clean.py)
into the scholarships table. Safe to rerun daily: only what changed is written.

Usage:
    python load_clean.py                     # data/clean/scholarships.json
    python load_clean.py --clean PATH        # another clean file

Each run, in one transaction:
- new records are embedded (locally, same fastembed model as search) and inserted
- records whose content changed are re-embedded and updated
- unchanged records are only marked as seen (no embedding, no rewrite)
- active records missing from the file are marked inactive, never deleted;
  they become active again if they come back
"""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import psycopg

from matching import DATABASE_URL, MODEL_NAME, embed, to_vector_literal
from migrate import migrate
from validation.normalize import is_flagged

CLEAN_PATH = Path(__file__).parent / "data" / "clean" / "scholarships.json"

# Bump when embedding_text() changes, so every row is re-embedded on the next load.
EMBED_TEXT_VERSION = "1"

LIST_FIELDS = ["level", "majors", "schools", "audience"]
TEXT_FIELDS = ["state", "county", "city"]
REQUIREMENT_KEYS = ["first_gen", "gender", "other"]  # citizenship has its own column

COLUMNS = [
    "key",
    "source",
    "name",
    "url",
    "apply_url",
    "description",
    "amount",
    "amount_text",
    "deadline",
    "deadline_source",
    "level",
    "majors",
    "schools",
    "schools_source",
    "audience",
    "min_gpa",
    "citizenship",
    "state",
    "county",
    "city",
    "requirements",
    "flags",
]


def _is_str_list(value):
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def record_to_row(record):
    """One clean record -> one table row (no embedding yet).

    Empty or missing means "no restriction", as in the sample table: lists become [].
    A value extraction flagged (e.g. state "Texas", a GPA not in the text) is loaded as
    NULL / [] so it never filters or misleads a student; the flag itself stays in "flags"."""
    elig = record.get("eligibility") or {}
    flags = list(record.get("flags") or [])
    reqs = elig.get("requirements") if isinstance(elig.get("requirements"), dict) else {}

    def usable(field):
        return not is_flagged(flags, field)

    row = {
        "key": record["key"],
        "source": record["source"],
        "name": record.get("name") or "",
        "url": record.get("url") or "",
        "apply_url": (record.get("extra_fields") or {}).get("apply_url"),
        "description": record.get("description") or "",
        "amount_text": record.get("amount_text"),
        "deadline": record.get("deadline"),  # resolved by validation (ISO or None)
        "deadline_source": record.get("deadline_source"),
        "schools_source": record.get("schools_source"),  # text / source (inferred) / None
        "flags": flags,
    }
    # The listing's own amount first; the model's only if it wasn't flagged.
    amount = record.get("amount")
    if not _is_number(amount) and usable("amount") and _is_number(elig.get("amount")):
        amount = elig["amount"]
    row["amount"] = amount if _is_number(amount) else None

    for field in LIST_FIELDS:
        value = elig.get(field)
        row[field] = value if _is_str_list(value) and usable(field) else []
    if not row["schools"]:
        row["schools_source"] = None
    gpa = elig.get("min_gpa")
    row["min_gpa"] = gpa if _is_number(gpa) and usable("min_gpa") else None
    for field in TEXT_FIELDS:
        value = elig.get(field)
        row[field] = value if isinstance(value, str) and value.strip() and usable(field) else None
    citizenship = reqs.get("citizenship")
    row["citizenship"] = (
        citizenship if isinstance(citizenship, str) and usable("requirements.citizenship") else None
    )
    # Only stated, unflagged requirements: a null would show as "requires gender = null".
    row["requirements"] = {
        k: reqs[k]
        for k in REQUIREMENT_KEYS
        if reqs.get(k) not in (None, [], "") and usable(f"requirements.{k}") and usable("requirements")
    }
    return row


def embedding_text(row):
    """What gets embedded for a real record: name and description, plus who it's for
    when stated (the sample table embeds its eligibility text the same way)."""
    parts = [f"{row['name']}. {row['description']}".strip()]
    for label, field in (("Levels", "level"), ("Majors", "majors"), ("Schools", "schools")):
        if row[field]:
            parts.append(f"{label}: {', '.join(row[field])}.")
    return " ".join(parts)


def content_hash(row):
    """Changes when anything stored or embedded would change, including the model
    and the embedding text recipe, so an unchanged hash means nothing to do."""
    payload = json.dumps(
        {"row": row, "model": MODEL_NAME, "embed_text": EMBED_TEXT_VERSION},
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# Casts tell Postgres each value's type explicitly (ISO text -> date, lists -> text[],
# JSON text -> jsonb), as load_scholarships.py does for the sample table.
CASTS = {
    "deadline": "::date",
    "amount": "::float8",
    "min_gpa": "::float8",
    "requirements": "::jsonb",
    **{f: "::text[]" for f in LIST_FIELDS + ["flags"]},
}

# Insert, or update a row whose content changed. EXCLUDED is the row we tried to insert.
UPSERT_SQL = f"""
INSERT INTO scholarships ({", ".join(COLUMNS)}, embedding, content_hash, active, loaded_at, last_seen_at)
VALUES ({", ".join(f"%({c})s{CASTS.get(c, '')}" for c in COLUMNS)},
        %(embedding)s::vector, %(content_hash)s, true, now(), now())
ON CONFLICT (key) DO UPDATE SET
    {", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS if c != "key")},
    embedding = EXCLUDED.embedding,
    content_hash = EXCLUDED.content_hash,
    active = true,
    loaded_at = now(),
    last_seen_at = now()
"""


def to_params(row, vector, digest):
    """Row values in the form psycopg needs: JSON as text, the vector as pgvector text."""
    return {
        **row,
        "requirements": json.dumps(row["requirements"], ensure_ascii=False),
        "embedding": to_vector_literal(vector),
        "content_hash": digest,
    }


def load(conn, records, embed_texts):
    """Upsert records into scholarships; returns a Counter of what happened.
    embed_texts(list of str) -> list of vectors (tests pass a fake)."""
    rows = [record_to_row(r) for r in records]
    keys = [r["key"] for r in rows]
    repeated = [k for k, n in Counter(keys).items() if n > 1]
    if repeated:
        raise SystemExit(f"Clean file has repeated keys (dedupe should prevent this): {repeated[:5]}")

    existing = {
        key: (digest, active)
        for key, digest, active in conn.execute("SELECT key, content_hash, active FROM scholarships")
    }
    digests = {r["key"]: content_hash(r) for r in rows}
    changed = [r for r in rows if existing.get(r["key"], (None,))[0] != digests[r["key"]]]
    vectors = embed_texts([embedding_text(r) for r in changed]) if changed else []

    stats = Counter()
    with conn.transaction():
        with conn.cursor() as cur:
            cur.executemany(
                UPSERT_SQL,
                [to_params(r, v, digests[r["key"]]) for r, v in zip(changed, vectors, strict=True)],
            )
        for r in changed:
            stats["updated" if r["key"] in existing else "inserted"] += 1
        stats["unchanged"] = len(rows) - len(changed)
        stats["reactivated"] = sum(1 for k in keys if k in existing and not existing[k][1])
        # Everything in the file was seen now, and is active.
        conn.execute(
            "UPDATE scholarships SET last_seen_at = now(), active = true WHERE key = ANY(%s)", (keys,)
        )
        # Active rows that vanished from the file: kept, but hidden from search.
        stats["deactivated"] = conn.execute(
            "UPDATE scholarships SET active = false WHERE active AND NOT (key = ANY(%s))", (keys,)
        ).rowcount
    totals = conn.execute(
        "SELECT count(*) FILTER (WHERE active), count(*) FILTER (WHERE NOT active) FROM scholarships"
    ).fetchone()
    stats["active_total"], stats["inactive_total"] = totals
    return stats


def read_clean(path):
    path = Path(path)
    if not path.exists():
        raise SystemExit(f"No clean file at {path}. Run validate_clean.py first.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("records"):
        # Loading nothing would mark every row inactive: almost certainly a bad file.
        raise SystemExit(f"{path} has no records; refusing to load (it would deactivate everything).")
    return data


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--clean", default=CLEAN_PATH, help="clean file from validate_clean.py")
    args = parser.parse_args()
    data = read_clean(args.clean)
    print(
        f"Clean file: {args.clean} ({len(data['records'])} records, run date {data.get('run_date')}, "
        f"from {data.get('input')})"
    )

    model = None

    def embed_texts(texts):
        nonlocal model
        if model is None:
            from fastembed import TextEmbedding  # loaded only when something needs embedding

            model = TextEmbedding(MODEL_NAME)
        print(f"Embedding {len(texts)} records...")
        return embed(model, texts)

    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        applied = migrate(conn)
        if applied:
            print(f"Applied migrations: {', '.join(applied)}")
        stats = load(conn, data["records"], embed_texts)
    print(
        f"inserted {stats['inserted']}, updated {stats['updated']}, unchanged {stats['unchanged']}, "
        f"reactivated {stats['reactivated']}, deactivated {stats['deactivated']}"
    )
    print(f"table now: {stats['active_total']} active, {stats['inactive_total']} inactive")


if __name__ == "__main__":
    main()
