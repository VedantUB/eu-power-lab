"""Download ENTSO-E series for DE-LU, one request per series and calendar year, cached as parquet.

Run with ``make data`` (all series, all years) or, for a quick trial without caching,
``uv run python -m eupl.data.download --trial 2025-10 --series prices``.
"""

from __future__ import annotations

import argparse
import logging
import re
import time
from collections.abc import Callable

import pandas as pd
from entsoe import EntsoePandasClient
from entsoe.exceptions import NoMatchingDataError

from eupl.config import Config, get_secret, load_config
from eupl.data.checks import check_series, day_bounds, steps_per_day
from eupl.logging_setup import setup_logging

# A fixed name, because __name__ is "__main__" when run with `python -m`.
log = logging.getLogger("eupl.data.download")


def redact(exc: BaseException) -> str:
    """Return the error text with the API token hidden (error messages contain the full URL)."""
    return re.sub(r"securityToken=[^&\s]+", "securityToken=***", str(exc))


def _snake(name: str) -> str:
    """'Wind Offshore' -> 'wind_offshore', so column names are safe in code and parquet."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def _generation(c: EntsoePandasClient, zone: str, s: pd.Timestamp, e: pd.Timestamp):
    df = c.query_generation(zone, start=s, end=e)
    # Columns are (fuel, "Actual Aggregated" | "Actual Consumption") pairs; flatten them.
    # Consumption only exists for pumped storage (pumping), so it gets its own suffix.
    return df.set_axis(
        [f"gen_{_snake(f)}_mw" + ("_consumption" if "Consumption" in k else "") for f, k in df],
        axis=1,
    )


# Each entry: series name -> function returning a DataFrame with snake_case columns.
QUERIES: dict[str, Callable[..., pd.DataFrame]] = {
    "prices": lambda c, z, s, e: c.query_day_ahead_prices(z, start=s, end=e).to_frame(
        "price_eur_mwh"
    ),
    "load": lambda c, z, s, e: c.query_load_and_forecast(z, start=s, end=e).rename(
        columns={"Forecasted Load": "load_forecast_mw", "Actual Load": "load_actual_mw"}
    ),
    "wind_solar_forecast": lambda c, z, s, e: c.query_wind_and_solar_forecast(
        z, start=s, end=e
    ).rename(columns=lambda col: f"{_snake(col)}_forecast_mw"),
    "generation": _generation,
}


def fetch(cfg: Config, client: EntsoePandasClient, series: str, start, end) -> pd.DataFrame:
    """Fetch one series for ``[start, end)``, with retries; return it indexed in UTC."""
    tries, wait = cfg["download"]["retries"], cfg["download"]["backoff_seconds"]
    for attempt in range(1, tries + 1):
        t0 = time.perf_counter()
        try:
            df = QUERIES[series](client, cfg["market"]["zone"], start, end)
            break
        except NoMatchingDataError:
            raise  # no data is not a network problem; retrying will not help
        except Exception as exc:  # ENTSO-E returns 5xx and drops connections now and then
            log.warning(
                "%s %s..%s attempt %d/%d failed: %s",
                series,
                start.date(),
                end.date(),
                attempt,
                tries,
                redact(exc),
            )
            if attempt == tries:
                raise
            time.sleep(wait * attempt)  # wait longer after each failure
    # entsoe-py can return points past `end` (seen on 2023-03-26), so trim to [start, end).
    df = df[(df.index >= start) & (df.index < end)].tz_convert("UTC")
    df.index.name = "timestamp_utc"
    log.info(
        "%s %s..%s: %d rows in %.1f s",
        series,
        start.date(),
        end.date(),
        len(df),
        time.perf_counter() - t0,
    )
    return df


def year_window(year: int, tz: str) -> tuple[pd.Timestamp, pd.Timestamp, bool]:
    """Local-time bounds of a calendar year, cut at day-after-tomorrow for the current year.

    Returns (start, end, is_complete). Day-ahead prices for tomorrow are already published,
    so the current year runs up to the end of tomorrow.
    """
    start = pd.Timestamp(f"{year}-01-01", tz=tz)
    end = pd.Timestamp(f"{year + 1}-01-01", tz=tz)
    cutoff = pd.Timestamp.now(tz=tz).normalize().tz_localize(None) + pd.DateOffset(days=2)
    cutoff = cutoff.tz_localize(tz)
    return start, min(end, cutoff), end <= cutoff


def minutes_for(series: str, cfg: Config) -> Callable[[pd.Timestamp], int]:
    """Return the expected minutes per step for a local day (prices: 60 before the MTU switch)."""
    switch = pd.Timestamp(cfg["market"]["mtu_switch"])
    if series == "prices":
        return lambda d: 60 if d < switch else 15
    return lambda d: 15


def download(cfg: Config, client: EntsoePandasClient, series: list[str], years: list[int]):
    """Download each (series, year) to data/raw/entsoe/<series>/<year>.parquet.

    A file that exists is skipped, except for the current year, which is still growing and
    is re-downloaded on every run.
    """
    tz = cfg["market"]["timezone"]
    for name in series:
        folder = cfg.path("raw") / "entsoe" / name
        folder.mkdir(parents=True, exist_ok=True)
        for year in years:
            path = folder / f"{year}.parquet"
            start, end, complete = year_window(year, tz)
            if path.exists() and complete:
                log.info("%s %d: cached, skipped (%s)", name, year, path.name)
                continue
            df = repair_short_days(
                cfg, client, name, fetch(cfg, client, name, start, end), complete
            )
            df.to_parquet(path)


def repair_short_days(
    cfg: Config, client, series: str, df: pd.DataFrame, complete: bool
) -> pd.DataFrame:
    """Re-fetch, one day at a time, any day whose step count is wrong.

    Year-long price requests through entsoe-py 0.8.1 drop the 00:00 point of 31 December
    (seen in 2023, 2024 and 2025); one-day requests return it. For the current year the
    last day is skipped, because it may still be incomplete; for a complete year it is
    checked, since 31 December is exactly where the gap appears.
    """
    tz = cfg["market"]["timezone"]
    per_day = steps_per_day(df.index, tz, minutes_for(series, cfg))
    if not complete:
        per_day = per_day.iloc[:-1]
    for day in per_day.index[~per_day["ok"]]:
        start, end = (t.tz_convert(tz) for t in day_bounds(day, tz))
        log.warning(
            "%s %s: %d of %d steps, re-fetching this day",
            series,
            day.date(),
            per_day.loc[day, "n"],
            per_day.loc[day, "expected"],
        )
        fix = fetch(cfg, client, series, start, end)
        # keep="last": where both have a timestamp, the one-day request wins
        df = pd.concat([df, fix])
        df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


def run_checks(cfg: Config, series: list[str]) -> pd.DataFrame:
    """Check every cached series and write reports/tables/data_checks.csv."""
    rows = []
    for name in series:
        files = sorted((cfg.path("raw") / "entsoe" / name).glob("*.parquet"))
        df = pd.concat(pd.read_parquet(f) for f in files).sort_index()
        rows.append(check_series(df, name, cfg["market"]["timezone"], minutes_for(name, cfg)))
    out = pd.DataFrame(rows)
    path = cfg.path("reports") / "tables" / "data_checks.csv"
    out.to_csv(path, index=False)
    log.info("data checks written to %s", path.relative_to(cfg.root))
    return out


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point; returns 1 if any data check fails."""
    cfg = load_config()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--series", nargs="+", default=cfg["download"]["series"], choices=list(QUERIES))
    p.add_argument("--years", nargs="+", type=int)
    p.add_argument(
        "--trial",
        metavar="YYYY-MM",
        help="fetch one month, run the checks, write nothing to data/raw",
    )
    args = p.parse_args(argv)
    log = setup_logging(cfg.path("logs"), "download")
    tz = cfg["market"]["timezone"]
    client = EntsoePandasClient(api_key=get_secret("ENTSOE_TOKEN"))
    t0 = time.perf_counter()
    log.info("start: series=%s years=%s trial=%s", args.series, args.years, args.trial)

    if args.trial:
        start = pd.Timestamp(f"{args.trial}-01", tz=tz)
        end = (start.tz_localize(None) + pd.DateOffset(months=1)).tz_localize(tz)
        summary = pd.DataFrame(
            [
                check_series(fetch(cfg, client, s, start, end), s, tz, minutes_for(s, cfg))
                for s in args.series
            ]
        )
    else:
        first = pd.Timestamp(cfg["period"]["start"]).year
        years = args.years or list(range(first, pd.Timestamp.now(tz=tz).year + 1))
        try:
            download(cfg, client, args.series, years)
        except Exception as exc:
            # Log one clean line instead of a traceback, which would print the token in the URL.
            # Years already cached are kept, so the next run resumes where this one stopped.
            log.error("download stopped: %s: %s", type(exc).__name__, redact(exc))
            return 1
        summary = run_checks(cfg, args.series)

    log.info("checks:\n%s", summary.drop(columns="wrong_days").to_string(index=False))
    failed = summary[(summary["days_wrong_step_count"] > 0) | (summary["duplicate_timestamps"] > 0)]
    for _, r in failed.iterrows():
        log.error(
            "%s: %d days with wrong step count: %s",
            r["series"],
            r["days_wrong_step_count"],
            r["wrong_days"],
        )
    log.info("end: %.1f s, %d series failed checks", time.perf_counter() - t0, len(failed))
    return 1 if len(failed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
