"""Data checks on the cached File Library series, plus the File Library vs API price check.

Writes to reports/tables/:
- fms_checks.csv: one row per series (and per production type), with day counts;
- fms_short_days.csv: every local day whose number of valued time steps is wrong;
- fms_vs_api_prices.csv: SDAC prices from the File Library vs the API cache, per year.

Run with ``uv run python -m eupl.data.fms_checks`` (part of ``make data``).
"""

from __future__ import annotations

import logging

import pandas as pd

from eupl.config import Config, load_config
from eupl.data.checks import steps_per_day
from eupl.data.download import minutes_for
from eupl.data.energy_charts import compare
from eupl.data.panel import _fms, _utc, sdac_prices
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.data.fms_checks")

# series -> (value column, column that splits it into several series, or None)
VALUES = {
    "load_forecast": ("TotalLoad[MW]", None),
    "load_actual": ("TotalLoad[MW]", None),
    "wind_solar_forecast": ("DayAheadGenerationForecast[MW]", "ProductionType"),
    "generation": ("ActualGenerationOutput[MW]", "ProductionType"),
}


def _series(cfg: Config) -> dict[str, pd.DatetimeIndex]:
    """Return the timestamps that carry a value, per series (and production type)."""
    out = {"prices": sdac_prices(_fms(cfg, "prices")).index}
    for name, (value, by) in VALUES.items():
        raw = _fms(cfg, name)
        raw = raw[raw[value].notna()]  # a row with an empty value is a missing step
        groups = raw.groupby(by) if by else [(None, raw)]
        for key, part in groups:
            idx = _utc(part["DateTime(UTC)"])
            if idx.duplicated().any():
                raise ValueError(f"{name} {key}: duplicate timestamps")
            out[f"{name}:{key}" if key else name] = idx.sort_values()
    return out


def run(cfg: Config) -> pd.DataFrame:
    """Check every File Library series from the configured start; write the reports."""
    tz = cfg["market"]["timezone"]
    first = pd.Timestamp(cfg["period"]["start"])
    rows, short = [], []
    for name, idx in _series(cfg).items():
        last = idx.max().tz_convert(tz).tz_localize(None).normalize()
        # The last day is often still being published, so it is reported but not counted.
        per_day = steps_per_day(idx, tz, minutes_for(name, cfg), first, last).iloc[:-1]
        bad = per_day[~per_day["ok"]]
        short += [{"series": name, "day": d.date(), **r} for d, r in bad.iterrows()]
        rows.append({
            "series": name, "first_day": first.date(), "last_full_day": per_day.index[-1].date(),
            "days": len(per_day), "days_wrong_step_count": len(bad),
            "days_missing": int((bad["n"] == 0).sum()),
            "steps_missing": int((bad["expected"] - bad["n"]).clip(lower=0).sum()),
        })  # fmt: skip
    tables = cfg.path("reports") / "tables"
    summary = pd.DataFrame(rows)
    summary.to_csv(tables / "fms_checks.csv", index=False)
    cols = ["series", "day", "n", "expected", "ok"]
    pd.DataFrame(short, columns=cols).to_csv(tables / "fms_short_days.csv", index=False)
    compare_with_api(cfg).to_csv(tables / "fms_vs_api_prices.csv", index=False)
    log.info("File Library checks:\n%s", summary.to_string(index=False))
    return summary


def compare_with_api(cfg: Config) -> pd.DataFrame:
    """Compare File Library SDAC prices with every cached API price year."""
    fms = sdac_prices(_fms(cfg, "prices"))["price_eur_mwh"]
    rows = []
    for f in sorted((cfg.path("raw") / "entsoe" / "prices").glob("*.parquet")):
        api = pd.read_parquet(f)["price_eur_mwh"]
        # The API runs ahead of the File Library (tomorrow's prices appear there first),
        # so compare only the period the File Library covers.
        api = api[(api.index >= fms.index.min()) & (api.index <= fms.index.max())]
        rows.append({"year": int(f.stem), **compare(api, fms)})
        log.info("File Library vs API prices %s: %s", f.stem, rows[-1])
    return pd.DataFrame(rows)


if __name__ == "__main__":
    c = load_config()
    setup_logging(c.path("logs"), "fms_checks")
    run(c)
