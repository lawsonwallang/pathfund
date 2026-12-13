"""Pathfund's HTTP API (FastAPI).

    uvicorn api.main:app --reload       # then open http://localhost:8000/docs

Endpoints: POST /match, GET /scholarships/{key}, GET /majors, GET /health. All search logic is in
matching.py (shared with search.py); api/searcher.py is the only part that touches
Postgres or the embedding model, and tests replace it with a fake.

Privacy: request profiles are used only for the search. They are never logged or
stored: no endpoint logs request bodies, and uvicorn's access log records only the
method, path and status code. Keep it that way: never log a profile or put one in an
error message.
"""

import os
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.schemas import Health, Majors, MatchResponse, ScholarshipDetail, StudentProfile
from api.searcher import Searcher, SearchUnavailable
from validation.normalize import canonical_majors

# Browser origins allowed to call the API (a future frontend). Comma-separated in
# PATHFUND_CORS_ORIGINS; the defaults are the usual local dev servers (Vite, Next.js).
DEFAULT_CORS_ORIGINS = "http://localhost:5173,http://localhost:3000"


def cors_origins():
    """The allowed origins from PATHFUND_CORS_ORIGINS, or the local defaults."""
    raw = os.environ.get("PATHFUND_CORS_ORIGINS", DEFAULT_CORS_ORIGINS)
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def create_app(make_searcher=Searcher):
    """Build the app. make_searcher() runs once at startup (it loads the embedding
    model); tests pass a function that returns a fake instead."""

    @asynccontextmanager
    async def lifespan(app):
        app.state.searcher = make_searcher()
        yield

    app = FastAPI(
        title="Pathfund",
        summary="Scholarships ranked by fit for Texas university students",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins(),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        allow_credentials=False,  # no cookies or logins
    )

    @app.exception_handler(SearchUnavailable)
    def database_unavailable(request: Request, error: SearchUnavailable):
        return JSONResponse(status_code=503, content={"detail": "database unavailable"})

    # Plain "def" (not "async def"): FastAPI runs these in a thread pool, so the
    # blocking database and embedding work doesn't stall other requests.

    @app.post("/match", response_model=MatchResponse)
    def match(
        request: Request,
        profile: StudentProfile,
        limit: Annotated[int, Query(ge=1, le=50)] = 10,
        sort: Literal["relevance", "deadline"] = "relevance",
    ):
        """Scholarships the student is eligible for, ranked by fit ("relevance", the
        default) or by soonest deadline ("deadline"; unknown deadlines last)."""
        return request.app.state.searcher.match(profile.model_dump(), limit, sort)

    @app.get("/scholarships/{key:path}", response_model=ScholarshipDetail)
    def scholarship(request: Request, key: Annotated[str, Path(description="source:url, e.g. from /match")]):
        """One scholarship by key, including inactive or expired ones (flagged)."""
        found = request.app.state.searcher.get(key)
        if found is None:
            raise HTTPException(status_code=404, detail="no scholarship with that key")
        return found

    @app.get("/majors", response_model=Majors)
    def majors():
        """The canonical majors (validation's alias table), for the website's major picker.
        A loosely written major ("CS") is still accepted by /match and normalized."""
        return {"majors": canonical_majors()}

    @app.get("/health", response_model=Health)
    def health(request: Request):
        """200 when the database answers; 503 when it doesn't."""
        return request.app.state.searcher.health()

    return app


app = create_app()
