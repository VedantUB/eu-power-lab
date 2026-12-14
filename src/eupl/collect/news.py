"""Collect German power news for the hard slice of Part B: outage/market events and negatives.

Sources (all checked against robots.txt by the Fetcher): Clean Energy Wire news list,
Bundesnetzagentur press releases, LEAG press releases. Titles from the last 6 months are
scored with outage and market-event keywords; the 40 highest-scoring become event candidates
and 20 zero-score energy items become negatives. Only these 60 article pages are fetched.
Candidates are only a shortlist: the hand labels decide what each item really contains.

Run with ``uv run python -m eupl.collect.news``.
"""

from __future__ import annotations

import json
import logging
import random
import re
from datetime import date, datetime, timedelta
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from eupl.collect.polite import Blocked, Fetcher
from eupl.collect.summary import news_summary
from eupl.config import load_config
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.collect.news")
# Strong signs of a unit being unavailable (2 points) vs. a wider market event (1 point).
OUTAGE = re.compile(r"outage|offline|shut.?down|unavailab|fault|failure|breakdown|repair|"
                    r"\btrip|ausfall|störung|stoerung|revision|wartung|reparatur|abschalt|"
                    r"stilllegung|decommission|closure|blackout|netzanbindung|grid connection|"
                    r"\bcable|interconnector", re.I)  # fmt: skip
MARKET = re.compile(r"power plant|kraftwerk|\bcoal\b|lignite|braunkohle|nuclear|reserve|"
                    r"redispatch|curtail|dunkelflaute|price spike|negative price|"
                    r"supply security|versorgungssicherheit|winter|gas storage|capacity",
                    re.I)  # fmt: skip
ENERGY = re.compile(r"power|electric|strom|energy|energie|grid|netz|market|price|wind|solar|"
                    r"gas|battery|speicher", re.I)  # fmt: skip
DIGEST = re.compile(r"/news/(brief|dispatch)-")  # multi-story digests: not one labelable item


def score(title: str) -> int:
    """Keyword score of a title: 2 per outage word found, 1 per market-event word."""
    return 2 * len(OUTAGE.findall(title)) + len(MARKET.findall(title))


def cew(f: Fetcher, since: date, max_pages: int = 40) -> list[dict]:
    """Clean Energy Wire news list, page by page until items are older than ``since``."""
    out = []
    for page in range(max_pages):
        html = f.get(f"https://www.cleanenergywire.org/news?page={page}")
        if html is None:  # robots.txt says no
            break
        soup = BeautifulSoup(html, "html.parser")
        for row in soup.select("div.views-row"):
            a, t = row.find("a", href=re.compile(r"^/news/")), row.find("time")
            if a is None or t is None or DIGEST.match(a["href"]):
                continue
            out.append({"source": "cleanenergywire", "title": a.get_text(" ", strip=True),
                        "url": urljoin("https://www.cleanenergywire.org", a["href"]),
                        "date": t["datetime"][:10]})  # fmt: skip
        if out and out[-1]["date"] < since.isoformat():
            break
    return out


def bnetza(f: Fetcher, since: date, max_pages: int = 10) -> list[dict]:
    """Bundesnetzagentur press releases; the date is in the URL (.../2026/20261210_NEP.html)."""
    base, out = "https://www.bundesnetzagentur.de/", []
    for page in range(1, max_pages + 1):
        url = base + "DE/Allgemeines/Presse/Pressemitteilungen/start.html"
        html = f.get(url if page == 1 else f"{url}?gtp=859560_list%253D{page}")
        if html is None:
            break
        for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
            m = re.search(r"Pressemitteilungen/DE/\d{4}/(\d{8})_", a["href"])
            if m:
                d = datetime.strptime(m.group(1), "%Y%m%d").date().isoformat()
                out.append({"source": "bundesnetzagentur", "title": a.get_text(" ", strip=True),
                            "url": urljoin(base, a["href"]), "date": d})  # fmt: skip
        if out and out[-1]["date"] < since.isoformat():
            break
    return out


def leag(f: Fetcher, since: date) -> list[dict]:
    """LEAG press releases (first page; its pager links carry a cHash robots may forbid)."""
    html = f.get("https://www.leag.de/de/news/") or ""
    out = []
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=re.compile(r"/news/details/")):
        text = a.get_text(" ", strip=True)
        m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", text)
        if m:
            d = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
            title = re.sub(r"^Pressemitteilung\s+\d{2}\.\d{2}\.\d{4}\s*", "", text)
            out.append({"source": "leag", "title": title, "date": d,
                        "url": urljoin("https://www.leag.de", a["href"])})  # fmt: skip
    return out


def article_text(html: str, max_chars: int = 6000) -> str:
    """Return the article text: prose-length paragraphs inside <article> or <main>."""
    soup = BeautifulSoup(html, "html.parser")
    body = soup.find("article") or soup.find("main") or soup
    paras = [p.get_text(" ", strip=True) for p in body.find_all("p")]
    return "\n".join(p for p in paras if len(p) > 40)[:max_chars]


def shortlist(items: list[dict], n_event: int, n_neg: int, seed: int) -> list[dict]:
    """Top ``n_event`` by keyword score (newest first on ties) plus energy negatives.

    Negatives are zero-score titles that still mention energy, so they read like market news.
    """
    uniq = list({i["url"]: i for i in items}.values())  # the same article can be listed twice
    for i in uniq:
        i["keyword_score"] = score(i["title"])
    ranked = sorted((i for i in uniq if i["keyword_score"] > 0),
                    key=lambda i: (i["keyword_score"], i["date"]), reverse=True)  # fmt: skip
    events = ranked[:n_event]
    neg_pool = [i for i in uniq if i["keyword_score"] == 0 and ENERGY.search(i["title"])]
    # If fewer than n_event titles score, fill the total with negatives so the set stays 60.
    n_neg = n_neg + n_event - len(events)
    negatives = random.Random(seed).sample(neg_pool, min(n_neg, len(neg_pool)))
    for i in events:
        i["candidate"] = "event"
    for i in negatives:
        i["candidate"] = "negative"
    return events + negatives


def collect(cfg, n_event: int = 40, n_neg: int = 20, months: int = 6) -> list[dict]:
    """List items from every source, shortlist, fetch the shortlisted articles, save JSONL."""
    c = cfg["collect"]["news"]
    root = cfg.path("text") / "news"
    f = Fetcher(root / "pages", c["delay_seconds"])
    since = date.today() - timedelta(days=round(30.44 * months))
    items = []
    for name, source in [("cew", cew), ("bnetza", bnetza), ("leag", leag)]:
        try:
            found = [i for i in source(f, since) if i["date"] >= since.isoformat()]
        except Blocked as e:  # one refusing site must not stop the others
            log.warning("%s stopped: %s", name, e)
            found = []
        log.info("%s: %d items since %s", name, len(found), since)
        items += found
    picked = shortlist(items, n_event, n_neg, seed=cfg["collect"]["eex_umm"]["seed"])
    picked = picked[: c["max_items"]]
    for k, i in enumerate(picked):
        i["id"] = f"news_{k:03d}"
        html = f.get(i["url"])
        i["text"] = article_text(html) if html else ""
    (root / "items.jsonl").write_text(
        "\n".join(json.dumps(i, ensure_ascii=False) for i in picked), encoding="utf-8")  # fmt: skip
    news_summary(items, picked).to_csv(
        cfg.path("reports") / "tables" / "partb_news_sources.csv", index=False
    )
    log.info("listed %d, saved %d (%d event candidates, %d negatives); %d live requests",
             len(items), len(picked), sum(i["candidate"] == "event" for i in picked),
             sum(i["candidate"] == "negative" for i in picked), f.requests)  # fmt: skip
    return picked


if __name__ == "__main__":
    cfg = load_config()
    setup_logging(cfg.path("logs"), "collect_news")
    collect(cfg)
