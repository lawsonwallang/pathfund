"""Bring the database schema up to date by applying migrations/NNN_name.sql in order.

Usage:
    python migrate.py

Each migration runs once, in its own transaction, and is recorded in the
schema_migrations table; rerunning applies only new files. Never edit a migration
that has run anywhere: add a new numbered file instead. load_scholarships.py and
load_clean.py call migrate() themselves, so running this by hand is optional.
"""

import re
from pathlib import Path

import psycopg

from matching import DATABASE_URL

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
MIGRATION_NAME = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")

TRACKING_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    text PRIMARY KEY,                -- "001", "002", ...
    name       text NOT NULL,                   -- the file name
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


def migration_files(directory=MIGRATIONS_DIR):
    """[(version, path)] sorted by version. Refuses misnamed files and repeated numbers,
    so a typo can't silently skip or reorder a migration."""
    found = {}
    for path in sorted(Path(directory).glob("*.sql")):
        match = MIGRATION_NAME.match(path.name)
        if not match:
            raise SystemExit(f"Bad migration file name {path.name}: expected NNN_name.sql")
        version = match.group(1)
        if version in found:
            raise SystemExit(f"Two migrations numbered {version}: {found[version].name}, {path.name}")
        found[version] = path
    return sorted(found.items())


def migrate(conn, directory=MIGRATIONS_DIR):
    """Apply every migration not yet recorded. Returns the versions applied now."""
    with conn.transaction():
        conn.execute(TRACKING_SQL)
    applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
    done = []
    for version, path in migration_files(directory):
        if version in applied:
            continue
        # One transaction per migration: it is applied and recorded together, or not at all.
        with conn.transaction():
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (%s, %s)", (version, path.name)
            )
        done.append(version)
    return done


def main():
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        done = migrate(conn)
    print(f"Applied migrations: {', '.join(done)}" if done else "Schema is up to date.")


if __name__ == "__main__":
    main()
