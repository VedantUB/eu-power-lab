"""Turn saved extractions into the Part B result tables (aggregates only).

Usage: ``uv run python -m eupl.eval.evaluate``. Reads data/interim/extract/*.jsonl and writes
reports/tables/partb_metrics.csv (every metric with its numerator and denominator, per
prompt version, task and split) and partb_errors_dev.csv (mistake kinds on the dev split,
the only input for writing the next prompt). No text, names or excerpts are written.
"""

from __future__ import annotations

import json
import logging
from collections import Counter

import pandas as pd

from eupl.config import load_config
from eupl.eval.metrics import (
    REMARK_FIELDS,
    UMM_FIELDS,
    error_kind,
    first_event,
    same,
    score_full,
    score_news,
    score_remarks,
)
from eupl.extract.tasks import load_all
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.evaluate")


def _row(rows, key, metric, field, num, den):
    """Append one metric; the value is left empty when the denominator is 0."""
    rows.append({**key, "metric": metric, "field": field, "numerator": num,
                 "denominator": den, "value": round(num / den, 4) if den else None})  # fmt: skip


def metrics_for(items: list[dict], answers: dict[str, dict], key: dict) -> list[dict]:
    """All metrics for one (version, task, split) group of items."""
    rows, task = [], key["task"]
    parsed = [answers.get(i["id"], {}).get("parsed") for i in items]
    _row(rows, key, "valid_json_rate", "", sum(p is not None for p in parsed), len(items))
    if task == "umm_full":
        s = [score_full(i, p) for i, p in zip(items, parsed, strict=True)]
        for f in UMM_FIELDS:
            _row(rows, key, "accuracy", f, sum(x["ok"][f] for x in s), len(s))
        _row(rows, key, "all_fields_correct", "", sum(x["all_ok"] for x in s), len(s))
        _row(rows, key, "extra_event_rate", "", sum(x["extra_events"] > 0 for x in s), len(s))
    elif task == "umm_remarks":
        s = [score_remarks(i, p) for i, p in zip(items, parsed, strict=True)]
        _row(rows, key, "event_found_rate", "", sum(x["found_event"] for x in s), len(s))
        for f in REMARK_FIELDS:
            st = [x[f] for x in s if x[f]["state"] == "stated"]
            ab = [x[f] for x in s if x[f]["state"] == "absent"]
            _row(rows, key, "accuracy_when_stated", f, sum(x["ok"] for x in st), len(st))
            _row(rows, key, "hallucination_rate", f, sum(x["filled"] for x in ab), len(ab))
            filled = [x for x in st + ab if x["filled"]]
            _row(rows, key, "precision", f, sum(x["ok"] for x in filled), len(filled))
            _row(rows, key, "unclear_not_scored", f, len(s) - len(st) - len(ab), len(s))
    else:
        s = [score_news(i, p) for i, p in zip(items, parsed, strict=True)]
        pos, neg = [x for x in s if x["gold_has"]], [x for x in s if not x["gold_has"]]
        _row(rows, key, "item_recall", "", sum(x["pred_has"] for x in pos), len(pos))
        _row(rows, key, "false_positive_rate", "", sum(x["pred_has"] for x in neg), len(neg))
        _row(rows, key, "event_recall", "", sum(x["matched"] for x in pos),
             sum(x["gold_events"] for x in pos))  # fmt: skip
        extra = sum(x["pred_events"] - x["matched"] for x in s)
        _row(rows, key, "unmatched_events_per_item", "", extra, len(s))
        fs = [f for x in s for f in x["fields"]]
        for f in sorted({f["field"] for f in fs}):
            st = [x for x in fs if x["field"] == f and x["stated"]]
            ns = [x for x in fs if x["field"] == f and not x["stated"]]
            _row(rows, key, "accuracy_when_stated", f, sum(x["ok"] for x in st), len(st))
            _row(rows, key, "hallucination_rate", f, sum(x["filled"] for x in ns), len(ns))
    return rows


def dev_errors(items: list[dict], answers: dict[str, dict], version: str) -> list[dict]:
    """Count mistake kinds per field on the dev split of (a) and (b)."""
    c = Counter()
    for it in items:
        if it["split"] != "dev" or it["task"] == "news":
            continue
        if it["id"] not in answers:
            continue  # this version was not run on this item (v2 runs on test only)
        ans = answers[it["id"]]
        if ans.get("error"):
            # The whole answer failed (bad JSON, schema, API): one row, not one per field.
            c[(it["task"], "(answer)", f"invalid_{ans['error']}")] += 1
            continue
        p = first_event(ans.get("parsed"))
        g = it["gold"]["events"][0]
        fields = UMM_FIELDS if it["task"] == "umm_full" else REMARK_FIELDS
        for f in fields:
            if it["task"] == "umm_remarks" and it["state"][f] == "unclear":
                continue
            if it["task"] == "umm_remarks" and it["state"][f] == "absent":
                if p.get(f) is not None:
                    c[(it["task"], f, "hallucinated")] += 1
                continue
            # (a) compares times to the minute; (b) remarks rarely give times, so dates only.
            if not same(f, p.get(f), g[f], date_only=it["task"] == "umm_remarks"):
                c[(it["task"], f, error_kind(it, f, p.get(f)))] += 1
    return [{"version": version, "task": t, "field": f, "kind": k, "count": n}
            for (t, f, k), n in sorted(c.items())]  # fmt: skip


def main() -> None:
    """Score every saved prompt version and write the two tables."""
    cfg = load_config()
    setup_logging(cfg.path("logs"), "evaluate")
    items = load_all(cfg)
    rows, errs = [], []
    for path in sorted((cfg.path("interim") / "extract").glob("*.jsonl")):
        answers = {r["id"]: r for r in map(json.loads, path.read_text("utf-8").splitlines())}
        v = path.stem
        for task in ("umm_full", "umm_remarks", "news"):
            for split in ("dev", "test"):
                grp = [i for i in items if i["task"] == task and i["split"] == split]
                if grp and all(i["id"] in answers for i in grp):
                    rows += metrics_for(grp, answers, {"version": v, "task": task,
                                                       "split": split})  # fmt: skip
                elif any(i["id"] in answers for i in grp):
                    log.warning("%s %s %s: incomplete run, not scored", v, task, split)
                # A group with no answers at all was not run on purpose (v2: test only).
        errs += dev_errors(items, answers, v)
    out = cfg.path("reports") / "tables"
    pd.DataFrame(rows).to_csv(out / "partb_metrics.csv", index=False)
    pd.DataFrame(errs).to_csv(out / "partb_errors_dev.csv", index=False)
    log.info("wrote %d metric rows, %d error rows", len(rows), len(errs))


if __name__ == "__main__":
    main()
