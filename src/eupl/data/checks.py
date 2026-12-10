"""Data checks for cached time series: step count per delivery day, duplicates, gaps."""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd


def day_bounds(day: pd.Timestamp | str, tz: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Return the UTC start and end of one local delivery day.

    Built from two local midnights, not ``start + pd.Timedelta(days=1)``: a Timedelta adds
    24 absolute hours, which is wrong on the 23- and 25-hour clock-change days.
    """
    start = pd.Timestamp(day).normalize()
    start = start.tz_localize(tz) if start.tzinfo is None else start.tz_convert(tz)
    end = (start.tz_localize(None) + pd.DateOffset(days=1)).tz_localize(tz)
    return start.tz_convert("UTC"), end.tz_convert("UTC")


def expected_steps(day: pd.Timestamp | str, tz: str, minutes: int) -> int:
    """Count the ``minutes``-long steps in a local delivery day (e.g. 92/96/100 for 15 min)."""
    start, end = day_bounds(day, tz)
    return int((end - start) / pd.Timedelta(minutes=minutes))


def steps_per_day(
    index: pd.DatetimeIndex,
    tz: str,
    minutes_for_day: Callable[[pd.Timestamp], int],
    first_day: str | pd.Timestamp | None = None,
    last_day: str | pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Compare the number of timestamps per local day with the expected number.

    Parameters
    ----------
    index : pd.DatetimeIndex
        Timestamps (tz-aware) of one series.
    tz : str
        Time zone that defines the delivery day, e.g. ``Europe/Berlin``.
    minutes_for_day : callable
        Resolution in minutes for a given local day. Prices switch from 60 to 15 on
        2025-10-01, so the expected count depends on the day.
    first_day, last_day : str or pd.Timestamp, optional
        Local calendar days that must all be present. Default: first and last day in the
        data. Every day in between is listed, so a day with no rows at all shows ``n = 0``
        (ENTSO-E's 2026 year request silently left out 2026-11-21).

    Returns
    -------
    pd.DataFrame
        One row per day: ``n``, ``expected``, ``ok``.
    """
    local_day = index.tz_convert(tz).normalize().tz_localize(None)
    n = pd.Series(1, index=local_day).groupby(level=0).sum()
    # groupby only sees days that have rows; reindex over the full calendar so a missing
    # day appears with n = 0 instead of disappearing from the check.
    first = pd.Timestamp(first_day) if first_day is not None else local_day.min()
    last = pd.Timestamp(last_day) if last_day is not None else local_day.max()
    n = n.reindex(pd.date_range(first, last, freq="D"), fill_value=0)
    out = pd.DataFrame({"n": n})
    out["expected"] = [expected_steps(d, tz, minutes_for_day(d)) for d in out.index]
    out["ok"] = out["n"] == out["expected"]
    out.index.name = "day"
    return out


def check_series(
    df: pd.DataFrame, name: str, tz: str, minutes_for_day: Callable[[pd.Timestamp], int]
) -> dict:
    """Run all checks on one cached series and return a one-row summary.

    The last day is reported but not counted as a failure: for the current year it is often
    still being published (e.g. actual load arrives during the day).
    """
    per_day = steps_per_day(df.index, tz, minutes_for_day)
    full_days = per_day.iloc[:-1]  # drop the last, possibly still-incomplete, day
    bad = full_days[~full_days["ok"]]
    return {
        "series": name,
        "first_utc": df.index.min(),
        "last_utc": df.index.max(),
        "rows": len(df),
        "days": len(per_day),
        "days_wrong_step_count": len(bad),
        "wrong_days": ";".join(f"{d:%Y-%m-%d}({r.n}/{r.expected})" for d, r in bad.iterrows())[
            :500
        ],
        "duplicate_timestamps": int(df.index.duplicated().sum()),
        "missing_values": int(df.isna().sum().sum()),
        "last_day_steps": f"{per_day['n'].iloc[-1]}/{per_day['expected'].iloc[-1]}",
    }
