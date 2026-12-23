"""The API's only link to Postgres and the embedding model. It reuses matching.py for
all filtering and ranking, so the API and search.py always agree.

Privacy: a student's profile is used only to run the search. It is never logged,
stored, or written anywhere; nothing in this module keeps it after the call returns.
"""

from datetime import date

import psycopg
from psycopg.rows import dict_row

import matching

# Stored columns returned by GET /scholarships/{key} (not the embedding or bookkeeping).
DETAIL_COLUMNS = (
    "key, source, name, description, url, apply_url, amount, amount_text, deadline, deadline_source, "
    "level, majors, schools, schools_source, audience, min_gpa, citizenship, state, county, city, "
    "requirements, active"
)


class SearchUnavailable(Exception):
    """The database could not be reached or queried (the API answers 503)."""


class Searcher:
    """Runs matches against the real scholarships table.

    connect:     a function returning a new psycopg connection (tests point it at a temp schema)
    embed_query: text -> vector; default loads the model once, here (embedder.OnnxEmbedder:
                 fastembed's model and steps without fastembed, from model_cache/)
    today:       a function returning the date deadlines are judged against
    """

    def __init__(self, connect=None, embed_query=None, today=date.today):
        self.connect = connect or (lambda: psycopg.connect(matching.DATABASE_URL))
        if embed_query is None:
            from embedder import OnnxEmbedder  # slow import (onnxruntime): only when really needed

            model = OnnxEmbedder()  # loaded once, when the API starts

            def embed_query(text):
                return matching.embed(model, [text])[0]

        self.embed_query = embed_query
        self.today = today

    def _run(self, work):
        """Run work(conn) on a new connection; database errors become SearchUnavailable."""
        try:
            with self.connect() as conn:
                return work(conn)
        except psycopg.Error as error:
            raise SearchUnavailable(type(error).__name__) from None  # never echo SQL or data

    def match(self, profile, limit, sort):
        """Ranked matches for a profile (a StudentProfile as a dict); see MatchResponse."""
        student = matching.normalize_student(profile)
        vector = self.embed_query(matching.profile_text(student))

        def work(conn):
            return matching.search(
                conn, None, student, None, top_k=limit, today=self.today(), query_vector=vector, sort=sort
            )

        rows, eligibility = self._run(work)
        return {
            "sort": sort,
            "eligible_count": sum(1 for _, reason in eligibility if reason is None),
            "total_count": len(eligibility),
            "results": [
                {
                    **{
                        k: r[k]
                        for k in ("key", "name", "amount", "amount_text", "deadline", "url", "apply_url")
                    },
                    "score": r["score"],
                    "similarity": r["similarity"],
                    "locality": r["locality"],
                    "why": matching.why_it_matches(r, student),
                    "check_eligibility": matching.check_notes(r),
                    "open_to_all_majors": not r["majors"],
                }
                for r in rows
            ],
        }

    def get(self, key):
        """One scholarship by key, with active/expired flags, or None if there's no such key."""

        def work(conn):
            with conn.cursor(row_factory=dict_row) as cur:
                return cur.execute(
                    f"SELECT {DETAIL_COLUMNS} FROM scholarships WHERE key = %s", (key,)
                ).fetchone()

        row = self._run(work)
        if row is None:
            return None
        return {**row, "expired": row["deadline"] is not None and row["deadline"] < self.today()}

    def health(self):
        """Database status; live scholarships (ones /match can show: active, deadline today or
        later or unknown) in total and per source; and when the data was last loaded."""
        live = matching.TABLES["real"]["visible"]  # the same rule /match uses

        def work(conn):
            per_source = conn.execute(
                f"SELECT s.source, count(*) FROM scholarships s WHERE {live} GROUP BY s.source",
                {"today": self.today()},
            ).fetchall()
            last_updated = conn.execute("SELECT max(last_seen_at) FROM scholarships").fetchone()[0]
            return dict(per_source), last_updated

        live_by_source, last_updated = self._run(work)
        return {
            "status": "ok",
            "database": "ok",
            "active_scholarships": sum(live_by_source.values()),
            "sources": len(live_by_source),
            "live_by_source": live_by_source,
            "last_updated": last_updated,
            "model": matching.MODEL_NAME,
        }
