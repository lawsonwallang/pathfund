"""Tests for the "pages" adapter (plain school pages split by an LLM). They read
a hand-written Sample: page, and a fake splitter stands in for Gemini, so they
never touch the network. Run with: pytest"""

import json
from pathlib import Path

from extraction.base import ExtractionFailed
from extraction.cache import Cache, cache_key
from scraper import academicworks
from scraper.pages import apply_split, compact, main_lines, numbered, scrape_source, slug
from scraper.split_prompt import SPLIT_PROMPT_VERSION, SPLIT_SCHEMA

FIXTURES = Path(__file__).parent / "fixtures"
PAGE = "https://example.edu/school-of-sample/scholarships.php"
OTHER = "https://example.edu/other/scholarships.php"
SOURCE = {"id": "sample", "platform": "pages", "pages": [PAGE]}

# What a good splitter answers for the fixture (lines are listed in the test below).
GOOD = {
    "scholarships": [
        {"name": "Sample: River Oaks Scholarship", "start_line": 4, "end_line": 7},
        {"name": "Sample: Bayou Leaders Award", "start_line": 8, "end_line": 9},
        {"name": "Sample: River Oaks Scholarship", "start_line": 10, "end_line": 11},
    ]
}


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def lines():
    return main_lines(fixture("pages_sample.html"), PAGE)


class FakeSplitter:
    """Returns a canned answer (or raises it) and records what it was asked."""

    def __init__(self, answer=GOOD, name="fake:splitter"):
        self.name = name
        self.answer = answer
        self.calls = []

    def extract(self, text):
        self.calls.append(text)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer if isinstance(self.answer, str) else json.dumps(self.answer)


class FakeFetcher:
    def __init__(self, pages):
        self.pages = pages
        self.requested = []

    def get(self, url):
        self.requested.append(url)
        return self.pages.get(url)


def run(splitter=None, pages=None, cache=None, tmp_path=None, **kwargs):
    log = []
    fetcher = FakeFetcher(pages if pages is not None else {PAGE: fixture("pages_sample.html")})
    records = scrape_source(
        fetcher,
        kwargs.pop("source", SOURCE),
        splitter or FakeSplitter(),
        cache or Cache(tmp_path),
        log=log.append,
        **kwargs,
    )
    return records, log, fetcher


# --- main text ------------------------------------------------------------------


def test_main_lines_keep_content_and_drop_navigation():
    texts = [line["text"] for line in lines()]
    assert texts[0] == "Sample: School Scholarships"
    assert texts[3] == "Sample: River Oaks Scholarship"
    joined = "\n".join(texts)
    for not_content in [
        "Sample University home",
        "Home",
        "Quicklinks",
        "Apply Now",
        "Search",
        "© 2026",
        "not content",
    ]:
        assert not_content not in joined
    assert len(texts) == 12


def test_wrapped_source_lines_become_one_line():
    assert lines()[1]["text"] == (
        "The School of Sample is committed to supporting students through "
        "scholarships. This intro is wrapped over several source lines."
    )


def test_links_stay_on_their_line_absolute_and_mailto_dropped():
    by_line = {i: line["links"] for i, line in enumerate(lines(), 1) if line["links"]}
    assert by_line == {
        6: ["https://example.edu/apply/river-oaks"],  # relative made absolute
        9: ["https://example.com/bayou-leaders"],
    }  # line 7's mailto is not kept


def test_numbered_text_is_what_the_splitter_reads():
    assert numbered(lines()).split("\n")[:2] == [
        "1: Sample: School Scholarships",
        "2: The School of Sample is committed to supporting students through scholarships. "
        "This intro is wrapped over several source lines.",
    ]


# --- turning the answer into records ----------------------------------------------


def test_records_are_the_page_text_word_for_word():
    records, _ = apply_split(lines(), json.dumps(GOOD), PAGE)
    assert [r["name"] for r in records] == [
        "Sample: River Oaks Scholarship",
        "Sample: Bayou Leaders Award",
        "Sample: River Oaks Scholarship",
    ]
    assert records[0]["description"] == (
        "Sample: River Oaks Scholarship\nFor full-time juniors and seniors with a 3.0 GPA.\n"
        "Apply at the River Oaks application by March 1.\nQuestions: email us."
    )


def test_url_is_page_plus_slug_and_repeats_stay_unique():
    records, _ = apply_split(lines(), json.dumps(GOOD), PAGE)
    assert [r["url"] for r in records] == [
        f"{PAGE}#sample-river-oaks-scholarship",
        f"{PAGE}#sample-bayou-leaders-award",
        f"{PAGE}#sample-river-oaks-scholarship-2",
    ]
    assert slug("Sample: 3G's Award (2027)") == "sample-3g-s-award-2027"


def test_apply_url_comes_only_from_the_scholarships_own_lines():
    records, _ = apply_split(lines(), json.dumps(GOOD), PAGE)
    assert records[0]["extra_fields"] == {"apply_url": "https://example.edu/apply/river-oaks"}
    assert records[1]["extra_fields"] == {"apply_url": "https://example.com/bayou-leaders"}
    assert records[2]["extra_fields"] == {}  # no link in lines 10-11


def test_no_amount_deadline_or_status_fields():
    for record in apply_split(lines(), json.dumps(GOOD), PAGE)[0]:
        assert record["amount"] is None and record["deadline"] is None and record["listing_status"] is None
        assert record["section"] == "main" and record["detail_fetched"] is True


def test_uncovered_lines_are_flagged():
    _, flags = apply_split(lines(), json.dumps(GOOD), PAGE)
    assert flags == ["uncovered: 4 of 12 lines in no scholarship (intros, general text): 1-3, 12"]


def test_bad_range_is_flagged_and_skipped():
    answer = {
        "scholarships": [
            {"name": "Sample: Ghost Award", "start_line": 11, "end_line": 40},
            {"name": "Sample: Backwards Award", "start_line": 9, "end_line": 8},
        ]
    }
    records, flags = apply_split(lines(), json.dumps(answer), PAGE)
    assert records == []
    assert [f.split(":")[0] for f in flags] == ["bad_range", "bad_range", "uncovered"]


def test_overlap_and_name_not_in_text_are_flagged_but_kept():
    answer = {
        "scholarships": [
            {"name": "Sample: River Oaks Scholarship", "start_line": 4, "end_line": 8},
            {
                "name": "Sample: Renamed Award",
                "start_line": 8,
                "end_line": 9,
            },  # overlaps line 8; name not on the page
        ]
    }
    records, flags = apply_split(lines(), json.dumps(answer), PAGE)
    assert len(records) == 2  # flag, never fix
    assert "overlap: line 8 is in 'Sample: River Oaks Scholarship' and 'Sample: Renamed Award'" in flags
    assert "name_not_in_text: 'Sample: Renamed Award' (lines 8-9)" in flags


def test_invalid_answer_gives_no_records():
    for raw in ["not json", '{"other": []}', '{"scholarships": "x"}']:
        records, flags = apply_split(lines(), raw, PAGE)
        assert records == [] and flags[0].startswith("invalid_answer")
    records, flags = apply_split(lines(), json.dumps({"scholarships": [{"name": "", "start_line": 1}]}), PAGE)
    assert records == [] and flags[0].startswith("bad_item")


def test_compact():
    assert compact([1, 2, 3, 7, 9, 10]) == "1-3, 7, 9-10"


# --- the whole source --------------------------------------------------------------


def test_scrape_source_asks_once_per_page_and_caches(tmp_path):
    splitter = FakeSplitter()
    first, log, _ = run(splitter, tmp_path=tmp_path)
    assert len(first) == 3 and len(splitter.calls) == 1
    assert splitter.calls[0] == numbered(lines())
    second, _, _ = run(splitter, tmp_path=tmp_path)
    assert second == first and len(splitter.calls) == 1  # answered from the cache
    assert any("flag: uncovered" in line for line in log)


def test_cache_key_uses_the_split_prompt_version_and_schema(tmp_path):
    run(FakeSplitter(), tmp_path=tmp_path)
    key = cache_key("fake:splitter", numbered(lines()), SPLIT_PROMPT_VERSION, SPLIT_SCHEMA)
    entry = json.loads(Cache(tmp_path).path(key).read_text())
    assert entry["prompt_version"] == SPLIT_PROMPT_VERSION
    assert cache_key("fake:splitter", numbered(lines())) != key  # never collides with extraction


def test_failed_split_is_not_cached_and_skips_the_page(tmp_path):
    records, log, _ = run(FakeSplitter(ExtractionFailed("503 UNAVAILABLE")), tmp_path=tmp_path)
    assert records == [] and any("split failed" in line for line in log)
    assert list(Path(tmp_path).glob("*.json")) == []


def test_failed_fetch_skips_the_page_and_never_asks_the_splitter(tmp_path):
    splitter = FakeSplitter()
    source = {**SOURCE, "pages": [OTHER, PAGE]}
    records, log, fetcher = run(splitter, source=source, tmp_path=tmp_path)
    assert fetcher.requested == [OTHER, PAGE] and len(splitter.calls) == 1
    assert len(records) == 3 and any("skipped (not fetched)" in line for line in log)


def test_limit_stops_before_later_pages(tmp_path):
    splitter = FakeSplitter()
    source = {**SOURCE, "pages": [PAGE, OTHER]}
    pages = {PAGE: fixture("pages_sample.html"), OTHER: fixture("pages_sample.html")}
    records, _, fetcher = run(splitter, pages=pages, source=source, tmp_path=tmp_path, limit=2)
    assert len(records) == 2
    assert fetcher.requested == [PAGE] and len(splitter.calls) == 1


def test_records_have_the_same_keys_as_academicworks(tmp_path):
    base = "https://sample.academicworks.com"
    aw_pages = {f"{base}/opportunities": fixture("academicworks_listing_last.html")}
    aw_record = academicworks.scrape_site(FakeFetcher(aw_pages), f"{base}/opportunities")[0]
    for record in run(FakeSplitter(), tmp_path=tmp_path)[0]:
        assert set(record) == set(aw_record)
