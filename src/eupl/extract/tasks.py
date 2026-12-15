"""Build the three Part B tasks: inputs for the model and gold answers for scoring.

(a) ``umm_full``: the whole UMM rendered as text, gold = its structured fields.
(b) ``umm_remarks``: only the remarks text; each field is scored only where the remark
    states it (see ``remark_state``), and must be null where it states nothing.
(c) ``news``: news items against the hand labels in data/gold.
Item texts stay in memory and in gitignored data/; nothing here logs or prints them.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")  # UMMs are published in UTC; people read local time
# EEX fuel labels -> schema fuels. Batteries are filed as "Other" by EEX, so they stay
# "other" in the gold; a model answering "battery" for them is scored as wrong in (a).
FUEL_MAP = {
    "Fossil Brown coal/Lignite": "lignite", "Fossil Hard coal": "hard_coal",
    "Fossil Gas": "gas", "Fossil Coal-derived gas": "gas", "Fossil Oil": "oil",
    "Nuclear": "nuclear", "Hydro Run-of-river and poundage": "hydro",
    "Hydro Water Reservoir": "hydro", "Hydro Pumped Storage": "pumped_storage",
    "Wind Onshore": "wind_onshore", "Wind Offshore": "wind_offshore", "Solar": "solar",
    "Biomass": "biomass_waste", "Waste": "biomass_waste", "Other renewable": "other",
    "Geothermal": "other", "Other": "other",
}  # fmt: skip
PLANNED_WORDS = re.compile(r"\b(geplant\w*|revision\w*|wartung\w*|instandhaltung\w*|"
                           r"inspektion\w*|planned|maintenance|overhaul)\b", re.I)  # fmt: skip
UNPLANNED_WORDS = re.compile(r"(ungeplant\w*|störung\w*|stoerung\w*|ausfall\w*|defekt\w*|"
                             r"\bunplanned\b|\bfailure\b|\bfault\w*|\btrip\w*)", re.I)  # fmt: skip
MW_NUMBER = re.compile(r"(\d[\d.,]*)\s*(mw|megawatt)", re.I)
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
DATE_DMY = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(?:(\d{2,4})\b)?")
DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


def local(ts: str | None, with_time: bool = True) -> str | None:
    """UTC ISO timestamp -> local 'YYYY-MM-DD HH:MM' (or 'YYYY-MM-DD')."""
    if ts is None:
        return None
    t = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(BERLIN)
    return t.strftime("%Y-%m-%d %H:%M" if with_time else "%Y-%m-%d")


def split_of(event_id: str, dev_share: float = 0.3) -> str:
    """Stable dev/test split by event id: a hash, so it never depends on file order."""
    h = int(hashlib.sha1(event_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "dev" if h < dev_share else "test"


def render_umm(r: dict) -> str:
    """Render the whole message as a page shows it: labels and values, local times, MW."""

    def when(ts):  # noqa: E306 - one-line helper, local to the rendering
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(BERLIN).strftime(
            "%d.%m.%Y %H:%M")  # fmt: skip

    lines = [
        "Urgent market message (power, Germany)",
        f"Unit: {r['unit']}", f"Fuel type: {r['fuel'] or '-'}",
        f"Event type: {r['event_type']}", f"Planned/unplanned: {r['planned']}",
        f"Start (local time): {when(r['start_utc'])}", f"End (local time): {when(r['end_utc'])}",
        f"Installed capacity: {r['installed_mw']:,.1f} MW",
        f"Available capacity: {r['available_mw']:,.1f} MW",
        f"Unavailable capacity: {r['unavailable_mw']:,.1f} MW",
        f"Reason: {r['reason'] or '-'}", f"Remarks: {r['remarks'] or '-'}",
    ]  # fmt: skip
    return "\n".join(lines)


def gold_umm(r: dict) -> dict:
    """Gold event from the structured fields (the publisher's own data, not a model's)."""
    planned = "planned" if r["planned"] == "Planned" else "unplanned"
    return {"event_type": "planned_maintenance" if planned == "planned" else "unplanned_outage",
            "asset": r["unit"], "fuel": FUEL_MAP.get(r["fuel"]) if r["fuel"] else None,
            "capacity_mw": r["unavailable_mw"], "start": local(r["start_utc"]),
            "end": local(r["end_utc"]), "planned": planned, "cause": None}  # fmt: skip


def _numbers(text: str) -> set[float]:
    """Every number in the text, read both as 1,054.5 and as German 1.054,5."""
    out = set()
    for tok in NUMBER.findall(text):
        for a, b in ((",", "."), (".", ",")):  # (thousands sep, decimal sep)
            try:
                out.add(float(tok.replace(a, "").replace(b, ".")))
            except ValueError:
                pass
    return out


def _dates(text: str, year: int) -> set[tuple[int, int]]:
    """(month, day) of every date written as d.m., d.m.yy(yy) or yyyy-mm-dd."""
    ds = {(int(m), int(d)) for d, m, _ in DATE_DMY.findall(text) if 1 <= int(m) <= 12}
    return ds | {(int(m), int(d)) for _, m, d in DATE_ISO.findall(text)}


def remark_state(r: dict) -> dict[str, str]:
    """Say for task (b) whether each field is stated, absent or unclear in the remark.

    stated  = the gold value is written in the remark (scored for correctness);
    absent  = the remark has nothing of that kind (the right answer is null, so any value
              is a hallucination);
    unclear = the remark has a value of that kind that differs from the gold, e.g. the
              remaining MW instead of the lost MW; such fields are not scored either way.
    """
    text, g = r["remarks"] or "", gold_umm(r)
    mw = g["capacity_mw"]
    nums = _numbers(text)
    if any(abs(x - mw) <= max(1.0, 0.01 * mw) for x in nums):
        cap = "stated"
    else:
        cap = "unclear" if MW_NUMBER.search(text) else "absent"
    state = {"capacity_mw": cap}
    for f in ("start", "end"):
        d = datetime.strptime(g[f][:10], "%Y-%m-%d")
        found = _dates(text, d.year)
        state[f] = ("stated" if (d.month, d.day) in found else "unclear" if found
                    else "absent")  # fmt: skip
    p, u = bool(PLANNED_WORDS.search(text)), bool(UNPLANNED_WORDS.search(text))
    want = g["planned"] == "planned"
    state["planned"] = ("absent" if not (p or u) else "stated" if (p, u) == (want, not want)
                        else "unclear")  # fmt: skip
    return state


def build_items(umms: list[dict], news: list[dict], labels: dict[str, dict],
                min_chars: int = 30) -> list[dict]:  # fmt: skip
    """All scored items of the three tasks, each with input text, gold and split."""
    items = []
    for r in umms:
        # aux: values the error analysis needs to name a mistake (e.g. remaining MW given
        # instead of lost MW); never shown to the model.
        base = {
            "source_id": r["message_id"],
            "split": split_of(r["event_id"]),
            "aux": {"available_mw": r["available_mw"], "installed_mw": r["installed_mw"]},
        }
        gold = {"has_event": True, "events": [gold_umm(r)]}
        items.append({**base, "id": f"a:{r['message_id']}", "task": "umm_full",
                      "text": render_umm(r), "gold": gold})  # fmt: skip
        if r["remarks"] and len(r["remarks"]) >= min_chars:
            items.append({**base, "id": f"b:{r['message_id']}", "task": "umm_remarks",
                          "text": f"Remarks: {r['remarks']}", "gold": gold,
                          "state": remark_state(r)})  # fmt: skip
    for it in news:
        lab = labels[it["id"]]
        # News is never used to tune prompts, so all of it is test.
        items.append({"id": f"n:{it['id']}", "source_id": it["id"], "task": "news",
                      "split": "test", "text": f"{it['title']}\n\n{it['text']}",
                      "gold": {"has_event": lab["has_event"],
                               "events": lab["events"]}})  # fmt: skip
    return items


def load_all(cfg) -> list[dict]:
    """Read the collected UMMs, news items and hand labels from gitignored data/."""
    from eupl.eval.label import load_labels

    text, gold = cfg.path("text"), cfg.path("gold")
    umms = [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted((text / "eex_umm").glob("*.json"))]  # fmt: skip
    news = [json.loads(line) for line in
            (text / "news" / "items.jsonl").read_text(encoding="utf-8").splitlines()]  # fmt: skip
    labels = load_labels(gold / "news_labels.jsonl")
    return build_items(umms, news, labels, cfg["collect"]["eex_umm"]["informative_chars"])
