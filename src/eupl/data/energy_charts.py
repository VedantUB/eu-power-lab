"""Energy-Charts (Fraunhofer ISE) day-ahead prices: fallback source when ENTSO-E is down.

No API key. Data licence: CC BY 4.0, from Bundesnetzagentur | SMARD.de (returned in
``license_info``). Used for prices only; load, wind and solar stay ENTSO-E only.
"""

from __future__ import annotations

import logging
import time

import pandas as pd
import requests

log = logging.getLogger("eupl.data.energy_charts")
URL = "https://api.energy-charts.info/price"


def fetch_prices(start: pd.Timestamp, end: pd.Timestamp, bzn: str = "DE-LU") -> pd.DataFrame:
    """Fetch day-ahead prices for the local window ``[start, end)``.

    Parameters
    ----------
    start, end : pd.Timestamp
        Tz-aware local bounds (midnights), as from ``year_window``.
    bzn : str
        Energy-Charts bidding-zone code.

    Returns
    -------
    pd.DataFrame
        ``price_eur_mwh`` and ``source = "energy_charts"``, indexed by UTC timestamp.
    """
    # The API takes local calendar dates and includes the whole `end` date,
    # so ask up to the day before our exclusive end.
    last_day = (end.tz_localize(None) - pd.DateOffset(days=1)).date()
    t0 = time.perf_counter()
    r = requests.get(
        URL, params={"bzn": bzn, "start": str(start.date()), "end": str(last_day)}, timeout=120
    )
    r.raise_for_status()
    j = r.json()
    if j.get("deprecated"):
        log.warning("Energy-Charts marks this endpoint as deprecated")
    idx = pd.to_datetime(j["unix_seconds"], unit="s", utc=True)
    df = pd.DataFrame({"price_eur_mwh": j["price"], "source": "energy_charts"}, index=idx)
    df = df[(df.index >= start) & (df.index < end)].dropna(subset=["price_eur_mwh"])
    df.index.name = "timestamp_utc"
    log.info(
        "energy_charts prices %s..%s: %d rows in %.1f s (licence: %s)",
        start.date(),
        end.date(),
        len(df),
        time.perf_counter() - t0,
        j.get("license_info"),
    )
    return df


def compare(a: pd.Series, b: pd.Series, tolerance: float = 0.01) -> dict:
    """Compare two price series on their shared timestamps.

    Returns a summary; ``match`` is True only if ``b`` covers every timestamp of ``a``
    and no shared value differs by more than ``tolerance`` EUR/MWh.
    """
    common = a.index.intersection(b.index)
    diff = (a[common] - b[common]).abs()
    return {
        "rows_a": len(a),
        "rows_b": len(b),
        "common": len(common),
        "max_abs_diff": float(diff.max()) if len(common) else float("nan"),
        "n_over_tolerance": int((diff > tolerance).sum()),
        "match": len(common) == len(a) and len(a) > 0 and bool((diff <= tolerance).all()),
    }
