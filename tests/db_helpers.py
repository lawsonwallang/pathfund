"""Helpers shared by the database tests (test_db.py, test_api_db.py). The temporary
schema fixture itself, `conn`, is in conftest.py."""

DIM = 384


def unit(i):
    """A fake normalized embedding: 1.0 in position i."""
    v = [0.0] * DIM
    v[i] = 1.0
    return v


def fake_embed(texts):
    """Fake embedder: the same unit vector for every text."""
    return [unit(0) for _ in texts]


def record(n, deadline="2027-03-01", eligibility=None, **overrides):
    """Clean record number n (made-up Sample: data), as validate_clean.py writes them.
    eligibility: overrides for the extracted fields (e.g. {"schools": None})."""
    from tests.test_load_clean import clean_record

    r = clean_record(**(eligibility or {}))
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
