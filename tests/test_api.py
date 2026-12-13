"""Offline API tests: FastAPI's TestClient with a FakeSearcher, so no Postgres and no
embedding model. They check routing, input validation, response shapes, status codes
and CORS. The real Searcher is tested against Postgres in test_api_db.py."""

from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient

from api import main
from api.searcher import SearchUnavailable
from validation.normalize import normalize_major

KEY = "uhf:https://sample.example.com/opportunities/1"

RESULT = {
    "key": KEY,
    "name": "Sample: Award 1",
    "amount": 1000.0,
    "amount_text": "$1,000",
    "deadline": date(2027, 3, 1),
    "url": "https://sample.example.com/opportunities/1",
    "apply_url": None,
    "score": 0.71,
    "similarity": 0.66,
    "locality": "school",
    "why": ["for students at your school, University of Houston"],
    "check_eligibility": ["citizenship us_citizen"],
    "open_to_all_majors": False,
}

DETAIL = {
    **{k: RESULT[k] for k in ("key", "name", "amount", "amount_text", "deadline", "url", "apply_url")},
    "source": "uhf",
    "description": "Sample: for computer science students.",
    "deadline_source": "scraped",
    "level": ["undergraduate"],
    "majors": ["computer science"],
    "schools": ["University of Houston"],
    "schools_source": "source",
    "audience": ["current_student"],
    "min_gpa": 3.0,
    "citizenship": "us_citizen",
    "state": "TX",
    "county": None,
    "city": "Houston",
    "requirements": {"first_gen": True},
    "active": False,
    "expired": True,
}


class FakeSearcher:
    """Stands in for api.searcher.Searcher: records what it was asked, returns fixed data."""

    def __init__(self, database_up=True):
        self.database_up = database_up
        self.calls = []

    def _check(self):
        if not self.database_up:
            raise SearchUnavailable("OperationalError")

    def match(self, profile, limit, sort):
        self._check()
        self.calls.append((profile, limit, sort))
        return {"sort": sort, "eligible_count": 1, "total_count": 3, "results": [RESULT]}

    def get(self, key):
        self._check()
        self.calls.append(key)
        return DETAIL if key == KEY else None

    def health(self):
        self._check()
        return {
            "status": "ok",
            "database": "ok",
            "active_scholarships": 409,
            "sources": 4,
            "live_by_source": {"pvamu": 276, "uhd": 103, "tsu": 29, "uhf": 1},
            "last_updated": datetime(2026, 12, 12, 18, 12, tzinfo=UTC),
            "model": "fake",
        }


@pytest.fixture
def fake():
    return FakeSearcher()


@pytest.fixture
def client(fake):
    # "with" runs the app's startup, which calls make_searcher() once.
    with TestClient(main.create_app(lambda: fake)) as c:
        yield c


# --- POST /match ----------------------------------------------------------------------


def test_match_returns_ranked_results_with_every_field(client):
    response = client.post("/match", json={"school": "UH", "majors": ["CS"], "about": "Sample: about me"})
    assert response.status_code == 200
    body = response.json()
    assert body["eligible_count"] == 1 and body["total_count"] == 3 and body["sort"] == "relevance"
    assert body["results"] == [{**RESULT, "deadline": "2027-03-01"}]


def test_match_passes_the_profile_through_with_defaults(client, fake):
    client.post("/match?limit=3&sort=deadline", json={"gpa": 3.5, "state": "tx", "city": " Houston "})
    profile, limit, sort = fake.calls[0]
    assert (limit, sort) == (3, "deadline")
    assert profile["state"] == "TX" and profile["city"] == "Houston" and profile["gpa"] == 3.5
    assert profile["majors"] == [] and profile["school"] is None and profile["about"] is None


def test_an_empty_profile_is_allowed(client, fake):
    assert client.post("/match", json={}).status_code == 200
    assert fake.calls[0][1:] == (10, "relevance")


def test_blank_strings_mean_not_given(client, fake):
    client.post("/match", json={"school": "  ", "state": "", "about": ""})
    profile = fake.calls[0][0]
    assert profile["school"] is None and profile["state"] is None and profile["about"] is None


@pytest.mark.parametrize(
    "body, query",
    [
        ({"gpa": 5.1}, ""),
        ({"gpa": -1}, ""),
        ({"level": "high_school"}, ""),
        ({"state": "TEX"}, ""),
        ({"state": "T1"}, ""),
        ({"gpaa": 3.0}, ""),  # unknown field: a typo is an error, not silently ignored
        ({"majors": [""]}, ""),
        ({"majors": ["x"] * 11}, ""),
        ({"about": "x" * 2001}, ""),
        ({"first_gen": "sometimes"}, ""),
        ({}, "?limit=0"),
        ({}, "?limit=51"),
        ({}, "?sort=amount"),
        ({}, "?sort=score%20DESC;%20DROP%20TABLE%20scholarships"),  # never reaches the SQL
        ({}, "?sort=Deadline"),  # exact choices only
    ],
)
def test_bad_input_is_rejected_before_searching(client, fake, body, query):
    response = client.post(f"/match{query}", json=body)
    assert response.status_code == 422
    assert fake.calls == []


# --- GET /scholarships/{key} -------------------------------------------------------------


def test_scholarship_by_key_with_slashes_and_colon(client, fake):
    response = client.get(f"/scholarships/{KEY}")
    assert response.status_code == 200
    assert fake.calls == [KEY]  # the whole key arrived, slashes and all
    body = response.json()
    assert body["active"] is False and body["expired"] is True and body["deadline"] == "2027-03-01"


def test_unknown_key_is_404(client):
    response = client.get("/scholarships/uhf:https://sample.example.com/nope")
    assert response.status_code == 404 and response.json() == {"detail": "no scholarship with that key"}


# --- GET /majors ---------------------------------------------------------------------------


def test_majors_lists_the_canonical_majors_sorted(client):
    response = client.get("/majors")
    majors = response.json()["majors"]
    assert response.status_code == 200 and majors == sorted(majors)
    assert {"computer science", "mathematics", "nursing"} <= set(majors)
    assert "cs" not in majors and "math" not in majors  # aliases are inputs, not choices


def test_every_major_choice_survives_normalization_unchanged(client):
    # What the site sends is exactly what matching compares against.
    for major in client.get("/majors").json()["majors"]:
        assert normalize_major(major) == major


def test_majors_needs_no_database():
    with TestClient(main.create_app(lambda: FakeSearcher(database_up=False))) as c:
        assert c.get("/majors").status_code == 200


# --- GET /health and a database outage -----------------------------------------------------


def test_health(client):
    response = client.get("/health")
    body = response.json()
    assert response.status_code == 200 and body["active_scholarships"] == 409
    assert body["sources"] == 4 and body["last_updated"] == "2026-12-12T18:12:00Z"
    assert body["live_by_source"] == {"pvamu": 276, "uhd": 103, "tsu": 29, "uhf": 1}


@pytest.mark.parametrize(
    "method, path", [("get", "/health"), ("post", "/match"), ("get", f"/scholarships/{KEY}")]
)
def test_database_down_is_503_without_details(method, path):
    with TestClient(main.create_app(lambda: FakeSearcher(database_up=False))) as c:
        response = c.request(method, path, json={} if method == "post" else None)
    assert response.status_code == 503 and response.json() == {"detail": "database unavailable"}


# --- startup and CORS -------------------------------------------------------------------


def test_the_searcher_is_made_once_at_startup(fake):
    made = []
    app = main.create_app(lambda: made.append(1) or fake)
    with TestClient(app) as c:
        c.get("/health")
        c.post("/match", json={})
    assert made == [1]


def test_cors_allows_the_configured_frontend_only(client):
    allowed = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    other = client.get("/health", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in other.headers


def test_cors_preflight_for_match(client):
    response = client.options(
        "/match",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_cors_origins_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("PATHFUND_CORS_ORIGINS", "https://pathfund.example.com, http://localhost:8080 ,")
    assert main.cors_origins() == ["https://pathfund.example.com", "http://localhost:8080"]
    monkeypatch.delenv("PATHFUND_CORS_ORIGINS")
    assert main.cors_origins() == ["http://localhost:5173", "http://localhost:3000"]
