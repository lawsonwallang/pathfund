# Pathfund

[![tests](https://github.com/lawsonwallang/pathfund/actions/workflows/tests.yml/badge.svg)](https://github.com/lawsonwallang/pathfund/actions/workflows/tests.yml)

Semantic scholarship matching. Describe yourself in plain English and Pathfund ranks scholarships by how well they actually fit you, not just by keyword overlap.

## Status

Milestone 4 of 6 in progress: 5,185 real scholarships scraped from 9 Texas universities and the Thurgood Marshall College Fund (2,608 marked open; the 2,165 from UT Austin, UHD and Texas Southern have no status on their sites).

Extraction accuracy: 93.3% across 13 fields on a 15-record hand-labeled holdout (95.8% on the tuning set), gemini-3.5-flash-lite, prompt v3. Prompt v4 adds a deadline field; its accuracy hasn't been measured yet.

| Milestone | What | Status |
|---|---|---|
| 1 | Embeddings + cosine similarity search in Python | Done |
| 2 | Eligibility filtering (hybrid search) | Done |
| 3 | Store embeddings in PostgreSQL with pgvector | Done |
| 4 | Scrape real listings, extract eligibility with an LLM, validate + deduplicate | In progress |
| 5 | FastAPI backend: match, scholarship details, health | In progress |
| 6 | Website (Next.js, `web/`) | In progress |

## Run it

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python load_scholarships.py                         # embed the sample scholarships once and store them in Postgres
python search.py --sample                           # default sample student (Houston, CS)
python search.py --sample "first gen CS student who works retail and builds side projects"
python search.py --sample --student data/students/dallas_nursing.json --show-excluded
```

Without `--sample`, `search.py` searches real scraped scholarships, loaded with `python validate_clean.py` and `python load_clean.py` (see Milestone 4 below).

Student profiles live in `data/students/`. Scholarships the student isn't eligible for are filtered out first; the rest are ranked by meaning, with a small boost for local (school, city, county, state) awards.

The first run downloads a small embedding model (about 70 MB).

You need PostgreSQL running locally with a database called `pathfund` and the [pgvector](https://github.com/pgvector/pgvector) extension enabled. To use a different database, set `DATABASE_URL` (for example `postgresql://user@host/dbname`). Rerun `load_scholarships.py` after editing `data/scholarships.json`.

## Run the API (milestone 5)

```bash
python vercel_build.py            # once: downloads the embedding model into model_cache/ (about 67 MB)
uvicorn api.main:app --reload     # loads the embedding model once, then serves on http://localhost:8000
```

The API embeds the profile with `embedder.py` (onnxruntime + tokenizers on the same ONNX file fastembed uses, giving bit-identical vectors), not with fastembed itself, so the deployed function stays small. The loaders and `search.py` still use fastembed.

Open http://localhost:8000/docs to try every endpoint in the browser.

| Endpoint | What it does |
|---|---|
| `POST /match?sort=relevance&limit=10` | Body: a student profile (`school`, `level`, `majors`, `gpa`, `city`, `county`, `state`, `first_gen`, `gender`, `about`; all optional). Returns eligible scholarships ranked by fit, or with `sort=deadline` by soonest deadline (unknown deadlines last), each with its amount, deadline, links, why it matches, what to check yourself, and `open_to_all_majors` (no major restriction). |
| `GET /scholarships/{key}` | One scholarship by its key (from `/match`), including ones no longer listed (`active: false`) or past their deadline (`expired: true`). |
| `GET /majors` | The canonical majors (the keys of `MAJOR_ALIASES` in `validation/normalize.py`), which the website's major picker offers. Loosely written majors ("CS") still work in `/match`. |
| `GET /health` | 200 with the number of live scholarships (what `/match` can show: active, deadline today or later or unknown), the count per source (`live_by_source`), how many sources have any, and when the data was last loaded (`last_updated`); 503 if the database is down. |

Names can be written loosely ("UH", "CS", "Harris County"): they're normalized with the same tables used to clean scholarships. Input is checked before anything runs (for example GPA must be 0 to 5, `level` is `undergraduate` or `graduate`, `state` is two letters); a bad request gets a 422 saying which field is wrong.

**Privacy:** a profile sent to `/match` is used only to run that search. It is never logged or stored; the server log shows only the method, path and status code.

The website calls the API from the browser, so the API must allow its address: set `PATHFUND_CORS_ORIGINS` (comma-separated; default `http://localhost:5173,http://localhost:3000`, which already covers the site's dev server). For a deployed site add its URL, e.g. `PATHFUND_CORS_ORIGINS=https://pathfund.vercel.app`.

## Run the website (milestone 6)

Needs Node 26 (what Vercel uses by default) and the API running (above).

```bash
cd web
cp .env.example .env.local        # NEXT_PUBLIC_API_URL=http://localhost:8000
npm install
npm run dev                       # http://localhost:3000
```

| Command (in `web/`) | What it does |
|---|---|
| `npm run lint` / `npm run format:check` / `npm run typecheck` / `npm test` / `npm run build` | What CI runs |
| `npm run format` | Format with Prettier |
| `npm run gen:api` | Regenerate `src/lib/api-types.ts` from the running API's `/openapi.json` (after any API change) |

The profile you enter stays in that browser tab (sessionStorage) and is sent only to `POST /match`. To put it online, see [Deploy](#deploy-free-no-credit-card).

## Deploy (free, no credit card)

Two Vercel Hobby projects from this repo (the API and the website) plus a Neon Free database (Postgres with pgvector). Vercel Hobby is for personal, non-commercial use only.

**Why this fits.** The function limit that applies here is **225 MB**: that is what Vercel enforced on our third build ("Total bundle size (247.42 MB) exceeds the maximum function size (225 MB) even after optimizing dependencies"), although the [Python runtime docs](https://vercel.com/docs/functions/runtimes/python) say 500 MB. Everything reachable at build time counts: the installed packages, our source files and `includeFiles` (the model). Vercel does no tree-shaking for Python, so only a short dependency list and deleting unused files make it smaller. Sizes measured 2026-12-22 from Linux x86_64 / Python 3.14 wheels; "≈ Vercel" scales our raw total by 0.893, the ratio between Vercel's 247.42 MB and our 277.2 MB measurement of the build that failed:

| | packages | model | raw | ≈ Vercel |
|---|---|---|---|---|
| with fastembed (failed) | 210.0 MB | 67.2 MB | 277.2 MB | 247.4 MB |
| onnxruntime + tokenizers, nothing pruned | 185.8 MB | 67.2 MB | 253.0 MB | ~226 MB (too big) |
| **now: onnxruntime + tokenizers, unused folders pruned** | 156.2 MB | 67.2 MB | 223.4 MB | **~200 MB** |

What's left is mostly onnxruntime (70 MB), numpy (44 MB) and the model (67 MB). Peak memory was about 253 MiB during `/match` with fastembed (measured 2026-12-14; the limit is 2 GB). The `scholarships` table is 6.5 MB (Neon Free gives 1 GB).

**1. Database (Neon).** Create a project in AWS us-east-1, close to Vercel's default function region (`iad1`). Neon shows two connection strings. Add `?sslmode=require` to both if it isn't already there:
- **direct**: for `migrate.py` and `load_clean.py`
- **pooled** (host ends in `-pooler`): for the API, which opens one connection per request

```bash
DATABASE_URL='<direct string>' python migrate.py      # creates the vector extension and tables
DATABASE_URL='<direct string>' python load_clean.py   # embeds on your machine, upserts to Neon
```

Never run `pytest` with `DATABASE_URL` set to Neon: the database tests would create their temporary schema there. Without `DATABASE_URL`, everything uses local Postgres (`dbname=pathfund`), as before.

**2. API (Vercel project, root = repo root).** `pyproject.toml` `[tool.vercel]` points Vercel at `api.main:app`. Vercel installs the API's dependencies from `pyproject.toml` (the `[project]` table: fastapi, huggingface_hub, numpy, onnxruntime, psycopg, pydantic, tokenizers). It never installs the `dev` extra (fastembed, tests, lint, scraping, extraction) or reads `requirements.txt`, which is only for local setup and CI (`-e .[dev]`). The build step (`vercel_build.py`) downloads the model's 5 files, pinned to one revision, into `model_cache/` as plain files. `vercel.json` bundles that folder and its `excludeFiles` leaves out only project folders: `web/`, `tests/`, `data/` and `model_cache/.cache/` (huggingface_hub's download record). Vercel rejects an `excludeFiles` longer than 256 characters, so the installed packages are handled by the build step instead: on Vercel (`VERCEL=1`, which Vercel sets in every build) `vercel_build.py` then deletes the installed folders the API never loads: huggingface_hub (only the download uses it) and hf_xet, yaml, fsspec, tqdm (its dependencies), onnxruntime's `tools`/`transformers`/`quantization`/`datasets` folders and numpy's tests. It prints `vercel_build: removed N MB of installed files the API never loads` (about 30 MB on Linux). Locally it never deletes anything and prints `not on Vercel`. A runtime-only install with those folders deleted serves `/health` and `/match`. `.python-version` asks for Python 3.14, the version CI uses. Set these environment variables in the dashboard:

| Variable | Value |
|---|---|
| `DATABASE_URL` | the **pooled** Neon string |
| `PATHFUND_CORS_ORIGINS` | the website's URL, e.g. `https://<frontend>.vercel.app` |

The API reads the model straight from the bundled `model_cache/` and never contacts Hugging Face, so it needs no model variables. **Delete `FASTEMBED_CACHE_PATH` and `HF_HUB_OFFLINE`** if you set them earlier. Nothing breaks while they're still set: nothing deployed reads `FASTEMBED_CACHE_PATH` anymore (only fastembed did), and `vercel_build.py` sets `HF_HUB_OFFLINE` and `TRANSFORMERS_OFFLINE` to `0` for its own download (Vercel applies dashboard variables to the build too). The runtime never imports huggingface_hub, so the flag is ignored there. Tested with both still set.

**3. Website (second Vercel project, root = `web/`).** Set `NEXT_PUBLIC_API_URL` to the API's URL. Next.js reads it at build time, so redeploy after changing it. Then set `PATHFUND_CORS_ORIGINS` on the API to the website's URL and redeploy the API. Preview deployments get other URLs, so CORS blocks them.

**Check on the next deploy** (the Vercel docs don't settle these):
- The build log installs from `pyproject.toml`: onnxruntime and tokenizers, no fastembed, pillow, pytest or google-genai.
- The build step prints `Qdrant/bge-small-en-v1.5-onnx-Q@aa8f8b06 -> .../model_cache`. If it fails with `vercel_build: could not download ...`, the build couldn't reach Hugging Face; the offline flags are already off for the build, so look at the error in brackets.
- **The real bundle size.** Add the environment variable `VERCEL_ANALYZE_BUILD_OUTPUT` = `1` (Settings → Environment Variables), redeploy, and open the build log: it then lists the function's size and its largest files. Expect about 198 MB. A build over the limit fails with `LAMBDA_SIZE_EXCEEDED` and the size, as before. Remove the variable once you've looked.
- **Whether the pruning reached the bundle.** The build log should show `vercel_build: removed ~30 MB ...`; if it says `not on Vercel`, `VERCEL` wasn't `1` during the build. In the analyze output, `hf_xet`, `huggingface_hub` and `onnxruntime/transformers` should be absent. If they're still listed, Vercel bundles from an install the build step didn't touch, and the bundle is about 226 MB, too big: then try Vercel's large functions (beta, up to 5 GB on Fluid compute, `VERCEL_SUPPORT_LARGE_FUNCTIONS`; check that your Hobby project is eligible first).
- `/health` answers. If it fails with `model_cache has no model_optimized.onnx`, the bundle is missing the model: check `includeFiles` in `vercel.json`.

**Daily update.** The pipeline stays on your machine, because `data/` and the Gemini key are local: scrape, `python extract.py --all`, `python validate_clean.py`, then `DATABASE_URL='<direct string>' python load_clean.py`. If you skip a day nothing breaks: expired awards are hidden at search time. Don't add an uptime pinger. Neon sleeps after 5 idle minutes, and its free compute hours run out if it never does.

## How it works

Each scholarship is converted into an embedding, a list of numbers that represents its meaning. Your profile gets embedded the same way. Scholarships are ranked by cosine similarity between the two vectors, so "I work at CVS" can match a scholarship for "students with part time jobs" even with no shared keywords.

Scholarship embeddings are computed once and stored in Postgres. At search time only your profile is embedded, and a single SQL query filters by eligibility and ranks by similarity.

Note: `data/scholarships.json` is placeholder sample data. Real scraped listings are being added in milestone 4 (see below).

## Milestone 4: scraping, extraction and validation (in progress)

So far it has collected 5,185 scholarships from the University of Houston Foundation, Prairie View A&M, Texas State, UTSA, Sam Houston State, Texas Woman's University, UT Austin, UH-Downtown, Texas Southern and the Thurgood Marshall College Fund (national, for HBCU students), using four adapters: one for every school on the AcademicWorks platform, one for Scholarship Manager (NG Web Solutions) sites, one for TMCF, and one for plain school pages, where an LLM splits each page into individual scholarships.

`python scrape.py uhf` scrapes one source from `data/sources.json`. Right now AcademicWorks sites, Scholarship Manager sites, TMCF and plain school pages are supported (plain pages need `GEMINI_API_KEY` for the split). The scraper checks robots.txt, waits between requests, identifies itself as `PathfundBot` with a link to this repo, and caches pages locally. Scraped data stays on your machine; see [data/README.md](data/README.md). Run the tests with `pytest`.

`python extract.py` uses an LLM (Gemini's free tier for now) to pull structured eligibility fields out of each listing: level, majors, GPA, location, requirements, amount, essay, who the award is for and, from prompt v4, the application deadline. Every answer is validated and flagged if anything looks wrong (for example a GPA, amount or deadline that doesn't appear in the text), and cached so reruns are free. The model is swappable through `extract_config.json`.

- **Eval samples** are frozen, hand-labeled record sets scored with `score.py`: `sample_20` (used to tune the prompt), `holdout_15` (never tuned on), and `deadline_15` (UT Austin, UHD and Texas Southern records, labeled for the deadline only).
- **`--all`** runs the full set a daily budget at a time (450 requests, 90% of the free tier's daily limit), Houston-area sources first. Rerun it each day to continue. Answers from earlier prompt versions are reused, and `--refresh` re-runs chosen sources on the current prompt.
- **Batch mode** (`--batch N`, several listings per request) was tested and rejected. It scored 89.7% against 93.3% for one listing per request on the holdout, so the full run sends one listing per request.

`python validate_clean.py` turns the extraction output into clean records with no LLM calls. It drops awards that aren't for current university students (high school seniors, incoming freshmen, faculty/staff, community-college-only), awards whose deadline has passed, and failed extractions. It also normalizes school, major and citizenship names, and removes duplicates within and across sources. Every dropped record keeps its reason, and a report shows kept and dropped counts per source.