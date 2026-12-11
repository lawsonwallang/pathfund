"""The prompt and schema for splitting a plain web page into scholarships
(used by scraper/pages.py). Separate from extraction/base.py on purpose:
splitting and eligibility extraction are different tasks with their own
versions. Bump SPLIT_PROMPT_VERSION whenever SPLIT_PROMPT or SPLIT_SCHEMA changes,
so cached answers from the old version are not reused.
"""

# s2: a school's own scholarship counts even when it is the page's main content or intro.
SPLIT_PROMPT_VERSION = "s2"

# Splitting defaults to flash-lite (500 requests/day on the free tier), not the
# config's default model, which has only 20/day. scrape.py --model overrides it.
SPLIT_MODEL = "gemini-3.5-flash-lite"

SPLIT_SCHEMA = {
    "type": "object",
    "properties": {
        "scholarships": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "start_line": {"type": "integer"},
                    "end_line": {"type": "integer"},
                },
                "required": ["name", "start_line", "end_line"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["scholarships"],
    "additionalProperties": False,
}

SPLIT_PROMPT = """You split a university web page into the individual scholarships it lists.

The page text below has numbered lines ("12: text"). Return one entry per distinct
scholarship, in page order, with:
- name: the scholarship's name exactly as the page writes it (copy it, don't rename or shorten it).
- start_line, end_line: the first and last line numbers of the text that belongs to
  that scholarship only: its name line and its own description, eligibility, amount,
  deadline and how-to-apply lines.

Rules:
- Only scholarships, fellowships, grants or awards a student can receive. Not
  general financial aid explanations, FAQs, contact details or navigation.
- The school's own scholarship counts as a scholarship even when the page writes it
  as its main content or introduction (for example a school or college scholarship
  described in the opening paragraphs, or its award levels), as long as that text
  gives it its own eligibility, amount, deadline or apply link. Its range covers
  that text.
- Otherwise, text shared by several scholarships (page intros, section headings,
  general instructions, deadlines for a whole group) belongs to none of them: leave it out.
- Ranges must not overlap. A scholarship that is only a name in a list gets a
  one-line range (start_line = end_line).
- Never invent a scholarship or a name. If the page lists no scholarships, return
  {"scholarships": []}.

Page:
"""
