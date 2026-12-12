# Shared test setup. pytest runs this file automatically before the tests.
import socket
import sys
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
