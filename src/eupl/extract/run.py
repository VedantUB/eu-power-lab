"""Run one prompt version over the Part B items and save the parsed answers.

Usage: ``uv run python -m eupl.extract.run --version extract_v1 [--task news] [--limit 5]``.
Per-item answers go to data/interim/extract/<version>.jsonl (gitignored: they can repeat
names from the sources). Every call goes through eupl.llm, so a rerun reads the disk cache
and an interrupted run resumes where it stopped. Logs carry counts only, never text.
"""

from __future__ import annotations

import argparse
import json
import logging
import time

from eupl.config import load_config
from eupl.extract.prompts import PROMPTS, build
from eupl.extract.schema import parse_answer
from eupl.extract.tasks import load_all
from eupl.llm import LLM
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.extract")
TASKS = ["umm_full", "umm_remarks", "news"]


def run(cfg, version: str, tasks: list[str], limit: int | None = None,
        split: str | None = None) -> list[dict]:  # fmt: skip
    """Extract every item of ``tasks`` with prompt ``version``; return the result records."""
    llm, out = LLM(cfg), []
    items = [i for i in load_all(cfg) if i["task"] in tasks and split in (None, i["split"])]
    if limit:
        items = items[:limit]
    t0, failures = time.time(), 0
    for n, it in enumerate(items, 1):
        system, prompt = build(version, it["text"])
        rec = {"id": it["id"], "task": it["task"], "split": it["split"], "version": version}
        try:
            ans = llm.complete(prompt, version, system=system)
        except Exception as e:  # noqa: BLE001 - one failed item must not lose the others
            failures += 1
            log.warning("item %d: %s", n, type(e).__name__)  # type only: no text
            out.append({**rec, "error": "api_error", "parsed": None})
            if failures >= 3:  # three in a row: quota or outage, stop instead of burning
                log.error("3 API failures in a row; stopping (rerun resumes from the cache)")
                break
            continue
        failures = 0
        ex, err = parse_answer(ans.text)
        out.append({**rec, "error": err, "parsed": ex.model_dump() if ex else None,
                    "input_tokens": ans.input_tokens, "output_tokens": ans.output_tokens,
                    "cached": ans.cached})  # fmt: skip
        if n % 25 == 0:
            log.info("%d/%d items, %.0f s", n, len(items), time.time() - t0)
    return out


def main() -> None:
    """Command-line entry point."""
    ap = argparse.ArgumentParser(description="Run LLM extraction for Part B.")
    ap.add_argument("--version", required=True, choices=sorted(PROMPTS))
    ap.add_argument("--task", choices=TASKS, help="one task only (default: all three)")
    ap.add_argument("--limit", type=int, help="first N items only (trial run)")
    # The free Gemini tier allows 500 calls a day per model; a later prompt version needs
    # only the test split, because prompts are compared on test and written from dev.
    ap.add_argument("--split", choices=["dev", "test"], help="one split only")
    args = ap.parse_args()
    cfg = load_config()
    setup_logging(cfg.path("logs"), "extract")
    tasks = [args.task] if args.task else TASKS
    log.info("start: %s on %s, model %s", args.version, tasks, cfg["llm"]["model"])
    recs = run(cfg, args.version, tasks, args.limit, args.split)
    dest = cfg.path("interim") / "extract"
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"{args.version}.jsonl"
    # Merge with earlier runs of the same version (e.g. one task at a time); a newer
    # record for the same id replaces the older one.
    old = {}
    if path.exists():
        old = {r["id"]: r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())}
    old.update({r["id"]: r for r in recs})
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in old.values()) + "\n",
                    encoding="utf-8")  # fmt: skip
    bad = sum(r["error"] is not None for r in recs)
    tok = sum(r.get("input_tokens", 0) + r.get("output_tokens", 0) for r in recs)
    log.info("end: %d items, %d errors, %d tokens, %d from cache", len(recs), bad, tok,
             sum(bool(r.get("cached")) for r in recs))  # fmt: skip


if __name__ == "__main__":
    main()
