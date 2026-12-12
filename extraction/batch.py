"""Batch mode: several records in one request, one answer per record.

The per-record instructions are base.PROMPT, unchanged. This file only adds a
short wrapper around it (how the listings are marked and what the array
answer looks like), with its own version. Bump BATCH_PROMPT_VERSION whenever
BATCH_HEADER, BATCH_SCHEMA, batch_text or make_batches changes.

Inside a request, records are called R1, R2, ... instead of their long keys:
copying five URLs back correctly is one more way for the model to fail. The
code maps the short IDs back to the real records.
"""

import json

from extraction.base import PROMPT, PROMPT_VERSION, SCHEMA, record_text

# b1: records batched in run order, so one batch could mix sources.
# b2: a batch never mixes sources (make_batches); the prompt text is unchanged.
#     In b1, records from a community college leaked "community_college" into a
#     university record in the same batch.
BATCH_PROMPT_VERSION = "b2"

BATCH_HEADER = """You will receive several scholarship listings. Each one starts with a line "### Listing ID: <id>".
Answer every listing on its own, using only that listing's text: never carry facts from one listing to another.
Return a JSON array with exactly one item per listing, in the same order as the listings,
each item shaped {"id": "<id>", "answer": {...}}, where "answer" follows the instructions below.

Instructions for each listing:

"""  # noqa: E501 - the prompt text must never be rewrapped (cache keys)

BATCH_PROMPT = BATCH_HEADER + PROMPT

BATCH_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {"id": {"type": "string"}, "answer": SCHEMA},
        "required": ["id", "answer"],
        "additionalProperties": False,
    },
}


def batch_version(size):
    """The prompt version batch answers are cached and saved under, e.g. "v3+batch5.b1".
    It includes the batch size, so batch 5 and batch 10 answers never mix."""
    return f"{PROMPT_VERSION}+batch{size}.{BATCH_PROMPT_VERSION}"


def run_name_version(size):
    """The same version written for a file name: "v3.batch5-b1"."""
    return f"{PROMPT_VERSION}.batch{size}-{BATCH_PROMPT_VERSION}"


def make_batches(sources, size):
    """Split positions 0..len(sources)-1 into batches of at most `size` that never
    mix sources. Sources go in order of first appearance, each source's positions
    in order; a source's leftover records form a smaller batch.
    ["a", "a", "a", "b"], 2 -> [[0, 1], [2], [3]]"""
    by_source = {}
    for position, source in enumerate(sources):
        by_source.setdefault(source, []).append(position)
    return [
        positions[start : start + size]
        for positions in by_source.values()
        for start in range(0, len(positions), size)
    ]


def batch_ids(count):
    return [f"R{i}" for i in range(1, count + 1)]


def batch_text(records):
    """The listings for one request, each under its short ID."""
    return "\n\n".join(
        f"### Listing ID: {rid}\n{record_text(r)}"
        for rid, r in zip(batch_ids(len(records)), records, strict=True)
    )


class BatchMismatch(Exception):
    """The batch answer doesn't line up with the records sent. The batch falls back to single mode."""


def parse_batch(raw, ids):
    """The answers in order (one raw JSON string per record), or BatchMismatch.

    Only the outer shape is checked here: an array with exactly one item per ID,
    in order. Each answer is then checked by validate.py like a single-mode answer."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError, TypeError:
        raise BatchMismatch("not valid JSON") from None
    if not isinstance(data, list):
        raise BatchMismatch("answer is not a JSON array")
    if len(data) != len(ids):
        raise BatchMismatch(f"expected {len(ids)} items, got {len(data)}")
    got = [item.get("id") if isinstance(item, dict) else None for item in data]
    if got != ids:
        raise BatchMismatch(f"IDs {got} don't match {ids}")
    if not all("answer" in item for item in data):
        raise BatchMismatch("an item has no answer")
    return [json.dumps(item["answer"], ensure_ascii=False) for item in data]
