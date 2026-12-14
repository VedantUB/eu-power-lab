"""Aggregate counts about the collected text, written to reports/tables (no text, no labels).

The texts themselves cannot be republished (EEX terms), so the public repo shows only these
counts; they back every number quoted in the docs about Part B data.
"""

from __future__ import annotations

import re

import pandas as pd

MW = re.compile(r"\d+(?:[.,]\d+)?\s*MW", re.I)
# A date (11.12.2026, 2026-12-11, 11 Dec) or a clock time (13:30) written in the text.
WHEN = re.compile(r"\d{1,2}\.\d{1,2}\.|\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}|"
                  r"\b\d{1,2} (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)",
                  re.I)  # fmt: skip


def umm_coverage(records: list[dict], min_chars: int) -> pd.DataFrame:
    """How often UMM remarks exist and carry MW, dates or times; one row per measure.

    Counted once over all messages in the table and once over distinct informative texts,
    because many operators paste the same note on many messages.
    """
    texts = [r["remarks"] or "" for r in records]
    rich = {t for t in texts if len(t) >= min_chars}
    rows = {
        "messages_in_period": len(records),
        "with_any_remarks": sum(bool(t) for t in texts),
        f"with_remarks_>=_{min_chars}_chars": sum(len(t) >= min_chars for t in texts),
        "distinct_informative_remarks": len(rich),
        "distinct_informative_with_MW": sum(bool(MW.search(t)) for t in rich),
        "distinct_informative_with_date_or_time": sum(bool(WHEN.search(t)) for t in rich),
        "planned_messages": sum(r["planned"] == "Planned" for r in records),
        "unplanned_messages": sum(r["planned"] == "Unplanned" for r in records),
    }
    return pd.DataFrame({"measure": list(rows), "count": list(rows.values())})


def news_summary(listed: list[dict], picked: list[dict]) -> pd.DataFrame:
    """Items listed and shortlisted per source (event candidates vs. negatives)."""
    # A Series (not a one-column frame): its value_counts index then joins on plain "source".
    df = pd.DataFrame(listed)["source"].value_counts().rename("listed_6_months").to_frame()
    if picked:
        p = pd.DataFrame(picked).groupby(["source", "candidate"]).size().unstack(fill_value=0)
        df = df.join(p.add_prefix("shortlisted_"), how="left").fillna(0).astype(int)
    return df.reset_index()
