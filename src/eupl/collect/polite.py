"""A polite HTTP fetcher: obeys robots.txt and Crawl-delay, caches to disk, stops when refused."""

from __future__ import annotations

import hashlib
import logging
import time
from pathlib import Path
from urllib import robotparser
from urllib.parse import urlparse

import requests

log = logging.getLogger("eupl.collect.polite")
AGENT = "eu-power-lab-research"  # name matched against robots.txt rules
HEADERS = {"User-Agent": f"{AGENT} (personal, non-commercial research)"}


class Blocked(RuntimeError):
    """The site refused us (403/429/5xx or a bot check); stop instead of working around it."""


class Fetcher:
    """GET pages one at a time, at least ``delay`` seconds apart per host, with a disk cache.

    Parameters
    ----------
    cache_dir : Path
        Folder for cached page bodies (one file per URL, named by its hash).
    delay : float
        Minimum seconds between requests to the same host; a larger Crawl-delay wins.
    """

    def __init__(self, cache_dir: Path, delay: float = 2.0):
        self.cache_dir, self.delay = cache_dir, delay
        cache_dir.mkdir(parents=True, exist_ok=True)
        self._robots: dict[str, robotparser.RobotFileParser] = {}
        self._last: dict[str, float] = {}
        self.requests = 0  # live requests made (cache hits excluded), for the run log

    def _rules(self, host: str, scheme: str) -> robotparser.RobotFileParser:
        """Read robots.txt once per host (robotparser handles grouping and Allow/Disallow)."""
        if host not in self._robots:
            rp = robotparser.RobotFileParser(f"{scheme}://{host}/robots.txt")
            rp.read()
            self._robots[host] = rp
        return self._robots[host]

    def allowed(self, url: str) -> bool:
        """Return True if robots.txt lets our agent fetch ``url``."""
        p = urlparse(url)
        return self._rules(p.netloc, p.scheme).can_fetch(AGENT, url)

    def get(self, url: str) -> str | None:
        """Page text, from the cache if present; None if robots.txt disallows the URL."""
        path = self.cache_dir / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".html")
        if path.exists():
            return path.read_text(encoding="utf-8")
        if not self.allowed(url):
            log.info("robots.txt disallows %s; skipped", url)
            return None
        host = urlparse(url).netloc
        wait = max(self.delay, self._rules(host, "https").crawl_delay(AGENT) or 0)
        time.sleep(max(0.0, self._last.get(host, 0) + wait - time.time()))
        r = requests.get(url, headers=HEADERS, timeout=30)
        self._last[host], self.requests = time.time(), self.requests + 1
        if r.status_code in (403, 429) or r.status_code >= 500:
            raise Blocked(f"HTTP {r.status_code} from {host}; stopping this source")
        r.raise_for_status()
        # requests guesses Latin-1 when the header has no charset; these sites send UTF-8.
        r.encoding = r.apparent_encoding if r.encoding in (None, "ISO-8859-1") else r.encoding
        path.write_text(r.text, encoding="utf-8")
        return r.text
