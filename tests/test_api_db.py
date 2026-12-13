"""The API end to end on a real Postgres: TestClient -> api/main.py -> the real
Searcher -> matching.py's SQL, in a temporary schema (see the conn fixture in
conftest.py). Skipped unless DATABASE_URL is set. Embeddings are fake (every vector
is the same), so ranking differences come from the local boost and the key.

Run locally with:  DATABASE_URL=dbname=pathfund pytest tests/test_api_db.py
"""

from datetime import date

import psycopg
import pytest
from fastapi.testclient import TestClient

import load_clean
import migrate
from api import main
from api.searcher import Searcher
from tests.db_helpers import fake_embed, record, unit

NATIONAL = {"schools": None, "city": None, "state": None, "majors": None}


def other_source(source, n):
    """Overrides that list record n under another source (its key starts with the source)."""
    return {"source": source, "key": f"{source}:https://sample.example.com/opportunities/{n}"}


RECORDS = {
    1: record(1),  # UH, computer science, Houston, TX, first-gen; deadline 2027-03-01
    2: record(2, deadline="2026-01-01"),  # expired
    3: record(3, deadline=None, eligibility=NATIONAL, **other_source("tmcf", 3)),  # national, no deadline
    4: record(4, **other_source("pvamu", 4)),  # will be inactive, so pvamu isn't counted as a source
    5: record(5, eligibility={"schools": ["Prairie View A&M University"]}),  # another school
    6: record(6, deadline="2027-01-15", eligibility={"majors": ["nursing"]}),  # another major
    7: record(7, deadline="2027-01-01", eligibility=NATIONAL),  # national, soonest deadline
}

STUDENT = {
    "school": "UH",  # alias: normalized to "University of Houston"
    "majors": ["CS"],  # alias: normalized to "computer science"
    "level": "undergraduate",
    "gpa": 3.1,
    "city": "Houston",
    "state": "tx",
    "first_gen": True,
}


def key(n):
    return RECORDS[n]["key"]


@pytest.fixture
def client(conn):
    migrate.migrate(conn)
    load_clean.load(conn, list(RECORDS.values()), fake_embed)
    load_clean.load(conn, [r for n, r in RECORDS.items() if n != 4], fake_embed)  # 4 vanishes: inactive
    schema = conn.execute("SELECT current_schema()").fetchone()[0]
    database_url = conn.info.dsn

    searcher = Searcher(
        connect=lambda: psycopg.connect(database_url, options=f"-c search_path={schema},public"),
        embed_query=lambda text: unit(0),
        today=lambda: date(2026, 12, 12),
    )
    with TestClient(main.create_app(lambda: searcher)) as c:
        yield c


def result_keys(response):
    return [r["key"] for r in response.json()["results"]]


def test_match_filters_ranks_and_explains(client):
    response = client.post("/match", json=STUDENT)
    assert response.status_code == 200
    body = response.json()
    # Visible: 1, 3, 5, 6, 7 (2 expired, 4 inactive). Eligible: 1, 3, 7 (5 other school, 6 other major).
    assert (body["eligible_count"], body["total_count"]) == (3, 5)
    assert result_keys(response) == [key(1), key(3), key(7)]  # school boost first, then by key
    top = body["results"][0]
    assert top["locality"] == "school" and top["deadline"] == "2027-03-01"
    assert "for students at your school, University of Houston" in top["why"]
    assert "for computer science majors" in top["why"] and "for first-generation students" in top["why"]
    assert top["check_eligibility"][0] == "citizenship us_citizen"
    assert "also requires: Sample: enrolled in 12 hours" in top["check_eligibility"]
    open_to_all = {r["key"]: r["open_to_all_majors"] for r in body["results"]}
    assert open_to_all == {key(1): False, key(3): True, key(7): True}  # 3 and 7 list no majors


def test_sort_by_deadline_puts_unknown_last(client):
    response = client.post("/match?sort=deadline", json=STUDENT)
    assert result_keys(response) == [key(7), key(1), key(3)]


def test_a_double_major_matches_either_major(client):
    response = client.post("/match", json={**STUDENT, "majors": ["CS", "Nursing"]})
    assert key(6) in result_keys(response)


def test_limit(client):
    assert result_keys(client.post("/match?limit=1", json=STUDENT)) == [key(1)]


def test_detail_includes_expired_and_inactive_with_flags(client):
    expired = client.get(f"/scholarships/{key(2)}").json()
    assert expired["expired"] is True and expired["active"] is True
    inactive = client.get(f"/scholarships/{key(4)}").json()
    assert inactive["active"] is False and inactive["expired"] is False
    assert inactive["requirements"] == {"first_gen": True, "other": ["Sample: enrolled in 12 hours"]}
    assert client.get("/scholarships/uhf:https://sample.example.com/none").status_code == 404


def test_health_counts_only_live_scholarships_per_source(client):
    response = client.get("/health")
    body = response.json()
    # Live = what /match can show: 1, 3, 5, 6, 7. Not 2 (deadline passed) or 4 (inactive).
    assert response.status_code == 200 and body["active_scholarships"] == 5
    assert body["live_by_source"] == {"uhf": 4, "tmcf": 1}  # pvamu's only record is inactive
    assert body["sources"] == 2
    assert body["last_updated"] is not None
