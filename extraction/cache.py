"""A local cache of raw LLM answers, one file per answer, so a rerun never pays
for (or waits on) the same question twice.

The key is a hash of everything that shapes the answer: the record text, the
extractor (provider + model), the prompt version and the schema. Change any of
those and the key changes, so you get a fresh answer instead of a stale one.
"""

import hashlib
import json
from pathlib import Path

from extraction.base import PROMPT_VERSION, SCHEMA

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "data" / "llm_cache"


def cache_key(extractor_name, text, prompt_version=PROMPT_VERSION, schema=SCHEMA):
    payload = json.dumps(
        {"extractor": extractor_name, "prompt_version": prompt_version, "schema": schema, "text": text},
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class Cache:
    def __init__(self, cache_dir=DEFAULT_DIR):
        self.dir = Path(cache_dir)

    def path(self, key):
        return self.dir / f"{key}.json"

    def get(self, key):
        """The cached raw answer, or None if this question hasn't been asked."""
        path = self.path(key)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))["raw"]

    def put(self, key, raw, extractor_name, prompt_version=PROMPT_VERSION):
        """Store a raw answer. Only successful answers are stored; failures are never cached.
        prompt_version is only a label in the file; the key already includes it."""
        self.dir.mkdir(parents=True, exist_ok=True)
        entry = {"extractor": extractor_name, "prompt_version": prompt_version, "raw": raw}
        self.path(key).write_text(json.dumps(entry, indent=2), encoding="utf-8")
