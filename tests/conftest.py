# Shared test setup. pytest runs this file automatically before the tests.
import os
import socket
import sys
import uuid
from pathlib import Path

import pytest

# Lets tests import project code (e.g. "from scraper import academicworks")
# when pytest is run from the project folder.
sys.path.insert(0, str(Path(__file__).parent.parent))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Runs before every test (autouse) and makes any network connection fail.

    Tests must work offline, with no Postgres and no .env, so they behave the
    same on your laptop and in GitHub Actions. To test code that fetches pages,
    use a saved HTML fixture or FakeFetcher instead.
    """

    def blocked(*args, **kwargs):
        raise RuntimeError("tests must not use the network; use a fixture or FakeFetcher")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)


@pytest.fixture
def conn(monkeypatch):
    """A Postgres connection inside a temporary schema (pathfund_test_<random>), dropped
    afterwards, so the real tables are never touched. Skips the test unless DATABASE_URL
    is set (CI never sets it). Used by test_db.py and test_api_db.py."""
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL not set: database tests skipped")
    # The one opt-in exception to "tests never use the network": undo the block above
    # (it would stop psycopg resolving a host in DATABASE_URL).
    monkeypatch.undo()
    import psycopg

    schema = f"pathfund_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(database_url, autocommit=True) as c:
        c.execute(f"CREATE SCHEMA {schema}")
        try:
            # New tables go into the test schema; "public" stays on the path for the vector type.
            c.execute(f"SET search_path TO {schema}, public")
            yield c
        finally:
            c.execute("SET search_path TO public")
            c.execute(f"DROP SCHEMA {schema} CASCADE")
