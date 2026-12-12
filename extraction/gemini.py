"""The Gemini extractor: one API call per record, with structured JSON output,
temperature 0, throttling and retries.

Free tier limits are per Google project and counted three ways: requests per
minute, tokens per minute and requests per day (resets at midnight Pacific).
We stay under the per-minute limit by spacing requests out (`requests_per_minute`
in extract_config.json), and handle the rest:
- 429 (rate limited) or 500/503 (server busy): wait and retry, up to 4 attempts.
  The wait is Google's suggested `retryDelay` when the error includes one,
  otherwise 15s, 30s, 60s.
- 429 caused by the *daily* quota: stop the run (DailyQuotaExceeded). Retrying
  wouldn't help until tomorrow, and cached answers are kept for the rerun.
"""

import os
import time

import httpx  # HTTP libraries google-genai uses; we only need their error types
import httpx2
from dotenv import load_dotenv
from google.genai import errors, types

from extraction.base import PROMPT, SCHEMA, DailyQuotaExceeded, ExtractionFailed

BACKOFF_SECONDS = [15, 30, 60]
RETRY_CODES = {429, 500, 503}
# A normal answer takes up to about a minute (the model reasons before answering),
# so give each request 3 minutes before treating it as stuck and retrying.
REQUEST_TIMEOUT_SECONDS = 180
# Network-level failures (no HTTP status at all) that are worth retrying. The
# SDK sends through httpx2, whose errors are separate classes from httpx's.
# httpx2.NetworkError covers connect, read, write and close errors.
NETWORK_ERRORS = (httpx.TimeoutException, httpx.ConnectError, httpx2.TimeoutException, httpx2.NetworkError)


class MissingAPIKey(Exception):
    pass


def error_details(error):
    """The list of detail objects Google attaches to an API error (may be empty)."""
    body = error.details if isinstance(error.details, dict) else {}
    details = body.get("error", body).get("details", [])
    return details if isinstance(details, list) else []


def is_daily_quota(error):
    """True if a 429 says a per-day quota is used up (e.g. quotaId '...PerDay...')."""
    for detail in error_details(error):
        for violation in detail.get("violations", []) or []:
            if "PerDay" in (violation.get("quotaId") or ""):
                return True
    return False


def suggested_delay(error):
    """Google's suggested wait in seconds (RetryInfo.retryDelay, like "37s"), or None."""
    for detail in error_details(error):
        if detail.get("@type", "").endswith("RetryInfo"):
            try:
                return float(str(detail.get("retryDelay", "")).rstrip("s"))
            except ValueError:
                return None
    return None


class GeminiExtractor:
    def __init__(
        self,
        model,
        requests_per_minute=5,
        max_attempts=4,
        client=None,
        sleep=time.sleep,
        clock=time.monotonic,
        prompt=PROMPT,
        schema=SCHEMA,
    ):
        self.model = model
        # The eligibility prompt and schema by default; another task (e.g. the
        # pages adapter's split) passes its own. Defaults keep extraction unchanged.
        self.prompt = prompt
        self.schema = schema
        self.name = f"gemini:{model}"
        self.interval = 60.0 / requests_per_minute  # seconds between requests
        self.max_attempts = max_attempts
        self.sleep = sleep
        self.clock = clock
        self.last_request = None
        self.api_calls = 0
        # Tests pass a fake client; only the real run reads .env and builds one.
        self.client = client if client is not None else self._real_client()

    @staticmethod
    def _real_client():
        load_dotenv()  # copies GEMINI_API_KEY from .env into the environment
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise MissingAPIKey("GEMINI_API_KEY is not set. Add it to .env (see data/README.md).")
        from google import genai

        # Without a timeout one stuck request can hang for many minutes.
        options = types.HttpOptions(timeout=REQUEST_TIMEOUT_SECONDS * 1000)  # milliseconds
        return genai.Client(api_key=key, http_options=options)

    def _throttle(self):
        """Wait until at least `interval` seconds have passed since the last request."""
        if self.last_request is not None:
            wait = self.interval - (self.clock() - self.last_request)
            if wait > 0:
                self.sleep(wait)
        self.last_request = self.clock()

    def extract(self, text, prompt=None, schema=None):
        """prompt/schema override this extractor's own for one call (batch mode
        uses this, so batch and single calls share one throttle and one counter)."""
        prompt = self.prompt if prompt is None else prompt
        config = types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_json_schema=self.schema if schema is None else schema,
        )
        for attempt in range(1, self.max_attempts + 1):
            self._throttle()
            self.api_calls += 1
            try:
                response = self.client.models.generate_content(
                    model=self.model,
                    contents=prompt + text,
                    config=config,
                )
            except errors.APIError as error:
                if error.code == 429 and is_daily_quota(error):
                    raise DailyQuotaExceeded(str(error)) from error
                if error.code in RETRY_CODES and attempt < self.max_attempts:
                    wait = suggested_delay(error) or BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS)) - 1]
                    print(
                        f"    {error.code} {error.status}; "
                        f"retry {attempt}/{self.max_attempts - 1} in {wait:.0f}s"
                    )
                    self.sleep(wait)
                    continue
                raise ExtractionFailed(f"{error.code} {error.status}: {error.message}") from error
            except NETWORK_ERRORS as error:
                if attempt < self.max_attempts:
                    wait = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS)) - 1]
                    print(f"    {type(error).__name__}; retry {attempt}/{self.max_attempts - 1} in {wait}s")
                    self.sleep(wait)
                    continue
                raise ExtractionFailed(f"network error: {type(error).__name__}") from error
            if not response.text:
                # e.g. blocked by a safety filter: no answer to cache or validate.
                raise ExtractionFailed("empty response")
            return response.text
        raise ExtractionFailed("no attempts left")  # not reached; loop returns or raises
