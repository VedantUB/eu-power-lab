"""Collect German power UMMs from the public EEX Transparency page with a headless browser.

The page renders a table from data it loads itself; we drive it like a reader would
(period filter, Apply, show the hidden columns) and read the rendered rows.
Politeness: one page load per run, >= 2 s between actions, <= 300 new messages per run,
a disk cache so nothing is fetched twice, and a hard stop on any error page or bot check.
EEX terms allow a personal, non-commercial copy only, so everything stays in data/raw/text/.

Run with ``uv run python -m eupl.collect.eex_umm``.
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
from datetime import date, timedelta
from pathlib import Path

from eupl.collect.polite import Blocked
from eupl.collect.summary import umm_coverage
from eupl.config import load_config
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.collect.eex_umm")
TABLE = "#unavailability_table"
# Hidden by default on the page; the column menu offers them, we switch them on the same way.
EXTRA_COLUMNS = ["remarks", "installedCapacity", "availableCapacity", "unitOfMeasurement"]
# Text that means we are being checked or refused: stop, never try to get round it.
BLOCK_WORDS = re.compile(
    r"captcha|access denied|are you a robot|verify you are human|too many requests", re.I
)
FIELDS = {"companyName": "unit", "fuelType": "fuel", "eventType": "event_type",
          "unavailabilityType": "planned", "eventStart": "start_utc", "eventEnd": "end_utc",
          "installedCapacity": "installed_mw", "availableCapacity": "available_mw",
          "nonAvailableCapacity": "unavailable_mw", "unitOfMeasurement": "unit_of_measure",
          "reason": "reason", "remarks": "remarks", "status": "status",
          "controlArea": "bidding_zone", "modified": "published_utc",
          "messageId": "message_id"}  # fmt: skip


def to_record(row: dict) -> dict:
    """Keep the fields we use, with readable names; split the message ID into ID and version.

    The ID looks like ``000000001000193608_0#8370_041``: the part after the last ``_`` is the
    version number (each update of a message adds one), the rest identifies the event.
    """
    rec = {new: row.get(old) for old, new in FIELDS.items()}
    base, _, version = (rec["message_id"] or "").rpartition("_")
    rec["event_id"], rec["version"] = base, int(version) if version.isdigit() else None
    for k in ("installed_mw", "available_mw", "unavailable_mw"):
        # The page formats numbers with a thousands comma ("1,054.0").
        rec[k] = float(str(rec[k]).replace(",", "")) if rec[k] not in (None, "") else None
    rec["remarks"] = (rec["remarks"] or "").strip() or None
    return rec


def file_name(message_id: str) -> str:
    """Message IDs contain ``#``; replace anything unsafe in a Windows file name."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", message_id) + ".json"


def select_new(records: list[dict], cached: set[str], cap: int, min_chars: int,
               seed: int) -> list[dict]:  # fmt: skip
    """Pick up to ``cap`` uncached messages: informative remarks first, then a stratified sample.

    Messages with real free text are rare (about 6 % have any remarks), so they go first
    (once per distinct text);
    the rest is shuffled with a fixed seed and then interleaved across fuel x planned groups,
    so a small sample still covers every fuel instead of mostly lignite.
    """
    todo = [r for r in records if r["message_id"] not in cached]
    # One message per distinct remarks text: some operators paste the same note on many
    # messages, and a dozen copies would teach the evaluation nothing new.
    rich, seen = [], set()
    for r in todo:
        text = r["remarks"] or ""
        if len(text) >= min_chars and text not in seen:
            rich.append(r)
            seen.add(text)
    picked = {id(r) for r in rich}
    rest = [r for r in todo if id(r) not in picked]
    random.Random(seed).shuffle(rest)
    groups: dict[tuple, list[dict]] = {}
    for r in rest:
        groups.setdefault((r["fuel"], r["planned"]), []).append(r)
    # Round robin over groups: one from each group, then the next one from each, and so on.
    interleaved = [g[i] for i in range(max(map(len, groups.values()), default=0))
                   for g in groups.values() if i < len(g)]  # fmt: skip
    return (rich + interleaved)[:cap]


def check_page(page, response=None) -> None:
    """Raise Blocked on an HTTP error (when a navigation response is given) or a bot check."""
    if response is not None and response.status >= 400:
        raise Blocked(f"HTTP {response.status} on {page.url}")
    if BLOCK_WORDS.search(page.inner_text("body")[:5000]):
        raise Blocked("challenge or refusal text on the page")


def read_table(url: str, start: date, end: date, delay: float) -> list[dict]:
    """Load the page, set the "Period reported" filter, and return every rendered row."""
    from playwright.sync_api import sync_playwright  # imported here: tests need no browser

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        response = page.goto(url, wait_until="networkidle", timeout=60_000)
        if response is None:
            raise Blocked("no response")
        check_page(page, response)
        time.sleep(delay)
        # The date-range picker has its own API; typing into it is misread (it reformats input).
        page.evaluate("([a, b]) => unavailabilityTable.elements.filters"
                      ".periodReportedDateRangePickerEle.setDates(a, b)",
                      [start.isoformat(), end.isoformat()])  # fmt: skip
        time.sleep(delay)
        # Wait for the page's own data request for the new period (and check its status),
        # otherwise we could read the old 7-day table before it refreshes.
        with page.expect_response(lambda r: "reportedDateFrom" in r.url, timeout=120_000) as rsp:
            page.click("#unavailabilityTableApplyBtn")
        if rsp.value.status >= 400:
            raise Blocked(f"HTTP {rsp.value.status} for the filtered table")
        page.wait_for_load_state("networkidle", timeout=120_000)
        time.sleep(delay)
        check_page(page)  # the filtered table can also come back as a refusal
        info = page.locator(".pagination-info").first.inner_text().strip()
        for col in EXTRA_COLUMNS:  # bootstrap-table: same as ticking the column in the menu
            page.evaluate("c => $('" + TABLE + "').bootstrapTable('showColumn', c)", col)
        time.sleep(delay)
        # getData returns all rows of the filtered table, not only the 25 on screen.
        rows = page.evaluate("() => $('" + TABLE + "').bootstrapTable('getData', "
                             "{useCurrentPage: false})")  # fmt: skip
        browser.close()
    log.info("table: %s; read %d rows", info, len(rows))
    return rows


def collect(cfg, limit: int | None = None) -> list[Path]:
    """Fetch the table once and save up to ``max_messages`` (or ``limit``) new messages."""
    c = cfg["collect"]["eex_umm"]
    # --limit can only lower the cap; --limit 0 refreshes the coverage table and saves nothing.
    cap = c["max_messages"] if limit is None else min(limit, c["max_messages"])
    out = cfg.path("text") / "eex_umm"
    out.mkdir(parents=True, exist_ok=True)
    end = date.today()
    start = end - timedelta(days=round(30.44 * c["months"]))  # average month length
    records = [to_record(r) for r in read_table(c["url"], start, end, c["delay_seconds"])]
    umm_coverage(records, c["informative_chars"]).to_csv(
        cfg.path("reports") / "tables" / "partb_umm_coverage.csv", index=False
    )
    cached = {json.loads(f.read_text(encoding="utf-8"))["message_id"] for f in out.glob("*.json")}
    new = select_new(records, cached, cap, c["informative_chars"], c["seed"])
    saved = []
    for r in new:
        r["collected_on"] = end.isoformat()
        path = out / file_name(r["message_id"])
        path.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        saved.append(path)
    log.info("period %s to %s: %d in table, %d already cached, %d saved (cap %d)",
             start, end, len(records), len(cached), len(saved), cap)  # fmt: skip
    return saved


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int,
                    help="save at most this many (5 = trial, 0 = coverage table only)")  # fmt: skip
    cfg = load_config()
    setup_logging(cfg.path("logs"), "collect_eex_umm")
    t0 = time.time()
    collect(cfg, ap.parse_args().limit)
    log.info("done in %.0f s", time.time() - t0)
