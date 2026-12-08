"""A polite web page fetcher.

Polite means:
- it reads each site's robots.txt and skips pages the site asks bots not to fetch
- it waits a few seconds between requests so it never hammers a site
- it says who it is (User-Agent) with a link to the project
- it saves every page it downloads in data/raw/, so while developing we never
  download the same page twice
"""

import re
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests

USER_AGENT = "PathfundBot/0.1 (+https://github.com/lawsonwallang/pathfund; scholarship search for Texas college students)"
DEFAULT_CACHE_DIR = Path(__file__).parent.parent / "data" / "raw"
TIMEOUT_SECONDS = 30


class Fetcher:
    def __init__(self, cache_dir=DEFAULT_CACHE_DIR, delay=3.0):
        self.cache_dir = Path(cache_dir)
        self.delay = delay
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.robots = {}            # host -> RobotFileParser, downloaded once per run
        self.last_request_at = 0.0  # when we last hit the network (time.monotonic())
        self.network_requests = 0   # counted so the summary can show cache vs network

    def get(self, url):
        """Return the page's HTML, or None if it was skipped or failed."""
        cache_path = self.cache_path(url)
        if cache_path.exists():
            return cache_path.read_text(encoding="utf-8")

        robots = self.robots_for(url)
        if not robots.can_fetch(USER_AGENT, url):
            print(f"  skipped (robots.txt): {url}")
            return None

        response = self.request(url, robots)
        if response is None:
            return None
        if response.status_code != 200:
            print(f"  warning: HTTP {response.status_code} for {url}")
            return None  # never cache error pages, so a temporary failure doesn't stick

        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(response.text, encoding="utf-8")
        return response.text

    def cache_path(self, url):
        """data/raw/<host>/<readable name>.html, e.g. opportunities_15602.html"""
        parts = urlsplit(url)
        name = (parts.path.strip("/") + ("_" + parts.query if parts.query else "")) or "index"
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:150]
        return self.cache_dir / parts.netloc / f"{name}.html"

    def robots_for(self, url):
        """Download and remember robots.txt for this URL's host."""
        parts = urlsplit(url)
        host = parts.netloc
        if host not in self.robots:
            parser = RobotFileParser()
            response = self.request(f"{parts.scheme}://{host}/robots.txt", parser)
            if response is None or response.status_code in (401, 403):
                parser.disallow_all = True   # can't tell what's allowed: stay out
            elif response.status_code >= 400:
                parser.allow_all = True      # no robots.txt means no rules
            else:
                parser.parse(response.text.splitlines())
            self.robots[host] = parser
        return self.robots[host]

    def request(self, url, robots):
        """One network request, after waiting long enough since the last one."""
        crawl_delay = robots.crawl_delay(USER_AGENT) if robots.mtime() else None
        wait = max(self.delay, float(crawl_delay or 0)) - (time.monotonic() - self.last_request_at)
        if wait > 0:
            time.sleep(wait)
        try:
            self.network_requests += 1
            return self.session.get(url, timeout=TIMEOUT_SECONDS)
        except requests.RequestException as e:
            print(f"  warning: {type(e).__name__} for {url}")
            return None
        finally:
            self.last_request_at = time.monotonic()
