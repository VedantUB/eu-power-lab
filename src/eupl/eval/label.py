"""Command-line tool to hand-label news items for the Part B gold set.

Run with ``uv run python -m eupl.eval.label`` (``--redo news_007`` to change one label).
Every answer is saved at once to data/gold/news_labels.jsonl, so you can quit (q) at any
point and carry on later; labelled items are skipped. The fields mirror the structured UMM
fields, so news and UMMs are scored with the same schema.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import textwrap
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from eupl.collect.translate import load_translations
from eupl.config import load_config
from eupl.extract.schema import EVENT_TYPES, FUELS, PLANNED  # one schema for labels and models

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class Quit(Exception):
    """The labeller typed q; everything answered so far is already saved."""


def ask(prompt: str, check: Callable[[str], bool], read: Callable[[str], str] = input,
        allow_blank: bool = True) -> str:  # fmt: skip
    """Ask until the answer passes ``check`` (blank allowed = "not stated in the text")."""
    while True:
        a = read(prompt).strip()
        if a == "q":
            raise Quit
        if (a == "" and allow_blank) or (a and check(a)):
            return a
        print("  not valid, try again (blank = not stated, q = quit)")


def choose(prompt: str, options: list[str], read: Callable[[str], str] = input) -> str:
    """Pick one option by number or by name."""
    menu = "  ".join(f"{k}={o}" for k, o in enumerate(options, 1))
    a = ask(f"{prompt} [{menu}]: ", lambda x: x in options or (x.isdigit() and
            1 <= int(x) <= len(options)), read, allow_blank=False)  # fmt: skip
    return options[int(a) - 1] if a.isdigit() else a


def number(x: str) -> bool:
    """Return True for a plain number such as 450 or 12.5 (MW)."""
    return re.fullmatch(r"\d+(\.\d+)?", x) is not None


def label_item(item: dict, read: Callable[[str], str] = input) -> dict:
    """Ask the questions for one item and return its label record."""
    has = choose("Does the text report a concrete event (y/n)?", ["y", "n"], read)
    rec: dict = {"id": item["id"], "has_event": has == "y", "events": []}
    if has == "y":
        n = int(ask("How many distinct events? [1]: ",
                    lambda x: x.isdigit() and int(x) >= 1, read) or 1)  # fmt: skip
        rec["n_events"] = n
        # Every event is labelled, not just the main one: with only one in the gold set, a
        # model that correctly extracts the second would be scored as hallucinating it.
        for k in range(1, n + 1):
            if n > 1:
                print(f"--- event {k} of {n} ---")
            ev = {"event_type": choose("event type", EVENT_TYPES, read),
                  "asset": ask("asset / unit / company (as named): ", bool, read) or None,
                  "fuel": choose("fuel", FUELS, read),
                  "capacity_mw": ask("MW affected (number, blank if none): ", number, read),
                  "start": ask("start YYYY-MM-DD: ", DATE.match, read) or None,
                  "end": ask("end YYYY-MM-DD: ", DATE.match, read) or None,
                  "planned": choose("planned?", PLANNED, read),
                  "cause": ask("cause in a few words: ", bool, read) or None}  # fmt: skip
            ev["capacity_mw"] = float(ev["capacity_mw"]) if ev["capacity_mw"] else None
            rec["events"].append(ev)
    rec["notes"] = ask("notes (optional): ", bool, read) or None
    rec["labelled_at"] = datetime.now().isoformat(timespec="seconds")
    return rec


def show(item: dict, full: bool = False) -> None:
    """Print one item; long texts are cut to keep the screen readable unless ``full``."""
    text = item["text"] if full else item["text"][:2500]
    print("\n" + "=" * 78)
    print(f"{item['id']}  {item['source']}  {item['date']}\n{item['url']}\n")
    if item.get("translated"):
        print("[machine translation from German (Gemini); type o for the original]\n")
    print(textwrap.fill(item["title"], 78) + "\n")
    for para in text.split("\n"):
        print(textwrap.fill(para, 78) + "\n")
    if not full and len(item["text"]) > 2500:
        print(f"[... {len(item['text']) - 2500} more characters: type m to see all]")


def load_labels(path: Path) -> dict[str, dict]:
    """Labels saved so far, by item id (a later line for the same id wins, for --redo)."""
    if not path.exists():
        return {}
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {r["id"]: r for r in rows}


def main() -> None:
    """Loop over unlabelled items, saving each label as soon as it is complete."""
    # Windows consoles default to a legacy code page; UTF-8 keeps umlauts readable.
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Hand-label news items for the gold set.")
    ap.add_argument("--redo", help="relabel this item id")
    args = ap.parse_args()
    cfg = load_config()
    items_path = cfg.path("text") / "news" / "items.jsonl"
    items = [json.loads(x) for x in items_path.read_text(encoding="utf-8").splitlines() if x]
    out = cfg.path("gold") / "news_labels.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    done = load_labels(out)
    todo = [i for i in items if i["id"] == args.redo] if args.redo else \
        [i for i in items if i["id"] not in done]  # fmt: skip
    print(f"{len(done)} of {len(items)} labelled; {len(todo)} to go. q quits at any prompt.")
    trans = load_translations(cfg.path("text") / "news" / "translations.jsonl")
    for k, item in enumerate(todo, 1):
        t = trans.get(item["id"])
        # Show English if a translation exists; the label is about facts, so either view works.
        view = {**item, "title": t["title_en"], "text": t["text_en"], "translated": True} \
            if t else item  # fmt: skip
        show(view)
        while True:  # m and o can be typed several times before labelling
            key = input(f"({k}/{len(todo)}) Enter to label, m full text, o original German, "
                        "q quit: ").strip()  # fmt: skip
            if key == "q":
                print("Stopped; saved labels are kept.")
                return
            if key == "m":
                show(view, full=True)
            elif key == "o":
                show(item, full=True)
            else:
                break
        try:
            rec = label_item(item)
        except Quit:
            print("Stopped; saved labels are kept.")
            return
        with out.open("a", encoding="utf-8") as f:  # append: a crash never loses earlier labels
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"Done: {len(load_labels(out))} of {len(items)} labelled.")


if __name__ == "__main__":
    main()
