"""Scoring of Part B extractions: field accuracy, hallucination and item-level detection.

All functions take an item (from eupl.extract.tasks) and the parsed answer (a dict, or None
if the answer was not valid JSON for the schema) and return counts, never text. The three
tasks are scored differently on purpose and are never pooled.
"""

from __future__ import annotations

import re

UMM_FIELDS = ["event_type", "asset", "fuel", "capacity_mw", "start", "end", "planned"]
REMARK_FIELDS = ["capacity_mw", "start", "end", "planned"]
NEWS_FIELDS = ["event_type", "fuel", "capacity_mw", "start", "end", "planned"]


def _norm(s: str) -> str:
    """Lower case, letters and digits only: 'Block-A 1' and 'block a1' compare equal."""
    return re.sub(r"[^0-9a-zäöüß]", "", s.lower())


def same(field: str, pred, gold, date_only: bool = False) -> bool:
    """Return True if a predicted value matches the gold value of ``field``."""
    if pred is None or gold is None:
        return False
    if field == "capacity_mw":
        # 1 MW or 1 % tolerance: rounding (1,054.0 vs 1054) is not an error.
        return abs(float(pred) - float(gold)) <= max(1.0, 0.01 * float(gold))
    if field in ("start", "end"):
        return pred[:10] == gold[:10] if date_only else pred == gold
    if field == "asset":
        p, g = _norm(pred), _norm(gold)
        return bool(p and g) and (p in g or g in p)  # names are often shortened
    return pred == gold


def first_event(parsed: dict | None) -> dict:
    """Return the first predicted event, or {} if there is none or the answer was invalid."""
    if parsed and parsed["events"]:
        return parsed["events"][0]
    return {}


def score_full(item: dict, parsed: dict | None) -> dict:
    """Task (a): one gold event; every field is stated in the input."""
    g, p = item["gold"]["events"][0], first_event(parsed)
    ok = {f: same(f, p.get(f), g[f]) for f in UMM_FIELDS}
    return {"valid": parsed is not None, "ok": ok, "all_ok": all(ok.values()),
            "extra_events": max(0, len(parsed["events"]) - 1) if parsed else 0}  # fmt: skip


def score_remarks(item: dict, parsed: dict | None) -> dict:
    """Task (b): score stated fields for correctness, absent fields for hallucination."""
    g, p, st = item["gold"]["events"][0], first_event(parsed), item["state"]
    out = {"valid": parsed is not None, "found_event": bool(parsed and parsed["has_event"])}
    for f in REMARK_FIELDS:
        filled = p.get(f) is not None
        out[f] = {"state": st[f], "filled": filled,
                  "ok": st[f] == "stated" and same(f, p.get(f), g[f], date_only=True)}  # fmt: skip
    return out


def match_events(pred: list[dict], gold: list[dict]) -> list[tuple[int, int]]:
    """Pair predicted with gold events (greedy, best first) by asset name, fuel and MW."""

    def sim(p, g):  # noqa: E306 - small scoring helper used only here
        return (2 * same("asset", p.get("asset"), g.get("asset"))
                + same("fuel", p.get("fuel"), g.get("fuel"))
                + same("capacity_mw", p.get("capacity_mw"), g.get("capacity_mw")))  # fmt: skip

    pairs = sorted(((sim(p, g), i, j) for i, p in enumerate(pred) for j, g in enumerate(gold)),
                   reverse=True)  # fmt: skip
    used_p, used_g, out = set(), set(), []
    for s, i, j in pairs:
        if s > 0 and i not in used_p and j not in used_g:
            used_p.add(i), used_g.add(j), out.append((i, j))
    return out


def score_news(item: dict, parsed: dict | None) -> dict:
    """News: item-level detection, event matching, and field scores on matched events."""
    gold = item["gold"]
    pred_events = parsed["events"] if parsed else []
    # Any event counts as "said there is an event", even if has_event is false: a model that
    # writes an event while saying has_event=false has still produced it.
    pred_has = bool(parsed and (parsed["has_event"] or pred_events))
    out = {"valid": parsed is not None, "gold_has": gold["has_event"], "pred_has": pred_has,
           "gold_events": len(gold["events"]), "pred_events": len(pred_events),
           "fields": []}  # fmt: skip
    pairs = match_events(pred_events, gold["events"])
    out["matched"] = len(pairs)
    for i, j in pairs:
        p, g = pred_events[i], gold["events"][j]
        for f in NEWS_FIELDS:
            stated = g.get(f) not in (None, "unknown")
            ok = stated and same(f, p.get(f), g[f], date_only=True)
            out["fields"].append({"field": f, "stated": stated, "filled": p.get(f) is not None,
                                  "ok": ok})  # fmt: skip
    return out


def error_kind(item: dict, field: str, pred) -> str:
    """Name the mistake on one wrong (a) or (b) field, for the dev error table."""
    g = item["gold"]["events"][0][field]
    if pred is None:
        return "missing"
    if item["task"] == "umm_remarks" and item["state"][field] == "absent":
        return "hallucinated"
    if field == "capacity_mw":
        aux = item["aux"]
        if same(field, pred, aux["available_mw"]):
            return "remaining_instead_of_lost"
        if same(field, pred, aux["installed_mw"]):
            return "installed_instead_of_lost"
    if field in ("start", "end") and g and pred[:10] == g[:10]:
        return "time_wrong_date_right"
    if field == "fuel" and g == "other" and pred == "battery":
        return "battery_for_other"
    return "wrong_value"
