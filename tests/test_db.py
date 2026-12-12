"""Database tests: migrations, daily upserts and search filters on a real Postgres.

Skipped unless DATABASE_URL is set (CI doesn't set it, so CI stays offline and green).
Run locally with:  DATABASE_URL=dbname=pathfund pytest tests/test_db.py

Everything happens in a temporary schema (pathfund_test_<random>) that is dropped
at the end, so the real scholarships tables are never touched. Embeddings are fake
fixed vectors, so no model is downloaded.
"""

import os
import uuid
from datetime import date

import pytest

DATABASE_URL = os.environ.get("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set: database tests skipped")

DIM = 384


def unit(i):
    """A fake normalized embedding: 1.0 in position i."""
    v = [0.0] * DIM
    v[i] = 1.0
    return v


def fake_embed(texts):
    return [unit(0) for _ in texts]


@pytest.fixture
def conn(monkeypatch):
    # The one opt-in exception to "tests never use the network": undo conftest's block
    # (it would stop psycopg resolving a host in DATABASE_URL).
    monkeypatch.undo()
    import psycopg

    schema = f"pathfund_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(DATABASE_URL, autocommit=True) as c:
        c.execute(f"CREATE SCHEMA {schema}")
        try:
            # New tables go into the test schema; "public" stays on the path for the vector type.
            c.execute(f"SET search_path TO {schema}, public")
            yield c
        finally:
            c.execute("SET search_path TO public")
            c.execute(f"DROP SCHEMA {schema} CASCADE")


def record(n, deadline="2027-03-01", **overrides):
    from tests.test_load_clean import clean_record

    r = clean_record()
    r.update(
        {
            "key": f"uhf:https://sample.example.com/opportunities/{n}",
            "name": f"Sample: Award {n}",
            "url": f"https://sample.example.com/opportunities/{n}",
            "deadline": deadline,
        }
    )
    r.update(overrides)
    return r


def test_migrations_rename_the_sample_table_and_rerun_as_no_ops(conn):
    import migrate

    assert migrate.migrate(conn) == [v for v, _ in migrate.migration_files()]  # all of them, in order
    assert migrate.migrate(conn) == []  # second run: nothing to do
    tables = {
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
        )
    }
    assert {"sample_scholarships", "scholarships", "schema_migrations"} <= tables
    sample_cols = {
        r[0]
        for r in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'sample_scholarships'"
        )
    }
    assert "eligibility" in sample_cols
    real_cols = {
        r[0]
        for r in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'scholarships'"
        )
    }
    assert "schools_source" in real_cols


def test_migration_keeps_rows_of_a_pre_migration_database(conn):
    import migrate

    # A database from before migrations: the old schema.sql table with one row, no tracking table.
    conn.execute((migrate.MIGRATIONS_DIR / "001_sample_table.sql").read_text())
    conn.execute(
        "INSERT INTO scholarships (id, name, description, eligibility, url, embedding) "
        "VALUES (1, 'Sample: Old', 'd', 'e', 'https://example.com', %s::vector)",
        (str(unit(0)),),
    )
    migrate.migrate(conn)
    assert conn.execute("SELECT name FROM sample_scholarships").fetchall() == [("Sample: Old",)]
    assert conn.execute("SELECT count(*) FROM scholarships").fetchone() == (0,)


def test_daily_load_inserts_skips_unchanged_updates_and_deactivates(conn):
    import load_clean
    import migrate

    migrate.migrate(conn)
    embedded = []

    def counting_embed(texts):
        embedded.append(len(texts))
        return fake_embed(texts)

    first = load_clean.load(conn, [record(1), record(2), record(3)], counting_embed)
    assert (first["inserted"], first["unchanged"], first["deactivated"]) == (3, 0, 0)

    again = load_clean.load(conn, [record(1), record(2), record(3)], counting_embed)
    assert (again["inserted"], again["updated"], again["unchanged"]) == (0, 0, 3)
    assert embedded == [3]  # the rerun embedded nothing

    changed = load_clean.load(conn, [record(1, deadline="2027-04-01"), record(2)], counting_embed)
    assert (changed["updated"], changed["unchanged"], changed["deactivated"]) == (1, 1, 1)
    assert embedded == [3, 1]
    rows = dict(conn.execute("SELECT key, active FROM scholarships").fetchall())
    assert rows[record(3)["key"]] is False  # vanished: kept, but inactive
    assert conn.execute(
        "SELECT deadline FROM scholarships WHERE key = %s", (record(1)["key"],)
    ).fetchone() == (date(2027, 4, 1),)

    back = load_clean.load(conn, [record(1, deadline="2027-04-01"), record(2), record(3)], counting_embed)
    assert back["reactivated"] == 1 and back["active_total"] == 3 and back["inactive_total"] == 0


def test_search_skips_inactive_and_expired_records(conn):
    import load_clean
    import migrate
    import search

    migrate.migrate(conn)
    load_clean.load(
        conn, [record(1), record(2, deadline="2026-01-01"), record(3, deadline=None), record(4)], fake_embed
    )
    load_clean.load(conn, [record(1), record(2, deadline="2026-01-01"), record(3, deadline=None)], fake_embed)
    student = {
        "level": "undergraduate",
        "major": "computer science",
        "state": "TX",
        "city": "Houston",
        "school": "University of Houston",
        "first_gen": True,
    }
    results, eligibility = search.search(
        conn, "Sample profile", student, model=None, top_k=10, today=date(2026, 12, 12), query_vector=unit(0)
    )
    names = [r["name"] for r in results]
    # record 2 expired, record 4 inactive; record 3 has no deadline, so it stays.
    assert names == ["Sample: Award 1", "Sample: Award 3"]
    assert {n for n, _ in eligibility} == {"Sample: Award 1", "Sample: Award 3"}
    assert (
        results[0]["locality"] == "school"
        and "also requires: Sample: enrolled in 12 hours" in results[0]["notes"]
    )


def test_real_requirements_filter_and_notes(conn):
    import load_clean
    import migrate
    import search

    migrate.migrate(conn)
    load_clean.load(conn, [record(1)], fake_embed)  # requires first_gen = true
    not_first_gen = {"first_gen": False}
    results, eligibility = search.search(
        conn, "p", not_first_gen, None, today=date(2026, 12, 12), query_vector=unit(0)
    )
    assert results == [] and eligibility == [("Sample: Award 1", "requires first_gen = true")]
    blank = {}
    results, _ = search.search(conn, "p", blank, None, today=date(2026, 12, 12), query_vector=unit(0))
    assert "requires first_gen = true" in results[0]["notes"]  # blank field: a note, not excluded
