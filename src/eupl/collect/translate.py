"""Machine-translate German news items to English, for labelling only.

The translation is a reading aid: labels describe the facts, and the extraction model later
reads the original text. Translations live next to the items (gitignored), keyed by item id
and a hash of the original, so a changed article is translated again.

Run with ``uv run python -m eupl.collect.translate``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re

from eupl.config import load_config
from eupl.llm import LLM
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.collect.translate")
PROMPT_VERSION = "translate_v1"
SYSTEM = ("Translate the German text into plain English. Keep every number, unit, date, time "
          "and name exactly as written. Do not add, drop or summarise anything. "
          "Return only the translation.")  # fmt: skip
GERMAN = re.compile(r"\b(der|die|das|und|für|mit|nicht|wird|sind)\b", re.I)


def is_german(text: str, min_hits: int = 15) -> bool:
    """Crude but sufficient here: count common German function words."""
    return len(GERMAN.findall(text)) >= min_hits


def digest(item: dict) -> str:
    """Hash of the original title and text."""
    return hashlib.sha256((item["title"] + "\n" + item["text"]).encode()).hexdigest()[:16]


def translate_items(cfg) -> int:
    """Translate every German item without an up-to-date translation; return how many."""
    root = cfg.path("text") / "news"
    items = [json.loads(x) for x in (root / "items.jsonl").read_text(encoding="utf-8").splitlines()
             if x]  # fmt: skip
    path = root / "translations.jsonl"
    done = load_translations(path)
    llm, new = LLM(cfg), 0
    for it in items:
        if not is_german(it["title"] + " " + it["text"]):
            continue
        if done.get(it["id"], {}).get("digest") == digest(it):
            continue
        # Title and text in one call, split on a marker line, so both share one context.
        ans = llm.complete(f"{it['title']}\n=====\n{it['text']}", PROMPT_VERSION, SYSTEM)
        title_en, _, text_en = ans.text.partition("=====")
        done[it["id"]] = {"id": it["id"], "digest": digest(it), "model": cfg["llm"]["model"],
                          "title_en": title_en.strip(), "text_en": text_en.strip()}  # fmt: skip
        new += 1
        save_translations(path, done)  # after every item: an interruption loses nothing
    log.info("%d German items translated now, %d translations in total", new, len(done))
    return new


def save_translations(path, done: dict[str, dict]) -> None:
    """Write all translations (one JSON line each)."""
    path.write_text("\n".join(json.dumps(v, ensure_ascii=False) for v in done.values()),
                    encoding="utf-8")  # fmt: skip


def load_translations(path) -> dict[str, dict]:
    """Return translations by item id (empty if none yet)."""
    if not path.exists():
        return {}
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]
    return {r["id"]: r for r in rows}


if __name__ == "__main__":
    cfg = load_config()
    setup_logging(cfg.path("logs"), "translate_news")
    translate_items(cfg)
