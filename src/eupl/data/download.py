"""Daily updates from the ENTSO-E API: one request per series and year, cached as parquet.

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
from eupl.data import energy_charts
from eupl.data.checks import check_series, day_bounds, steps_per_day
from eupl.logging_setup import setup_logging

# A fixed name, because __name__ is "__main__" when run with `python -m`.
log = logging.getLogger("eupl.data.download")


def redact(exc: BaseException) -> str:
    """Return the error text with the API token hidden (error messages contain the full URL).

    For HTTP errors, ENTSO-E's own explanation (the <text> of its error document) is added,
    because the status code alone ("400 Bad Request") does not say what was wrong.
    """
    text = str(exc)
    body = getattr(getattr(exc, "response", None), "text", "") or ""
    reason = re.findall(r"<text>(.*?)</text>", body, re.S)
    if reason or body:
        text += " | server says: " + (reason[0] if reason else body[:200]).strip()
    return re.sub(r"securityToken=[^&\s]+", "securityToken=***", text)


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
    "prices": lambda c, z, s, e: (
        c.query_day_ahead_prices(z, start=s, end=e)
        .to_frame("price_eur_mwh")
        .assign(source="entsoe")
    ),  # Energy-Charts rows say "energy_charts" (fallback)
    "load": lambda c, z, s, e: c.query_load_and_forecast(z, start=s, end=e).rename(
        columns={"Forecasted Load": "load_forecast_mw", "Actual Load": "load_actual_mw"}
    ),
    "wind_solar_forecast": lambda c, z, s, e: c.query_wind_and_solar_forecast(
        z, start=s, end=e
    ).rename(columns=lambda col: f"{_snake(col)}_forecast_mw"),
    "generation": _generation,
}


def fetch(
    cfg: Config, client: EntsoePandasClient, series: str, start, end, waits=None
) -> pd.DataFrame:
    """Fetch one series for ``[start, end)``, with retries; return it indexed in UTC.

    ``waits`` lists the seconds to wait after each failed attempt; the default grows
    linearly (60, 120, 180, ... s for ``retries`` attempts).
    """
    if waits is None:
        b = cfg["download"]["backoff_seconds"]
        waits = [b * k for k in range(1, cfg["download"]["retries"])]
    tries = len(waits) + 1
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
            time.sleep(waits[attempt - 1])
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
            if name == "prices" and complete:
                df = prices_with_fallback(cfg, client, start, end)
            else:
                try:
                    df = fetch(cfg, client, name, start, end)
                except Exception:
                    if path.exists():  # current year: keep yesterday's copy rather than nothing
                        log.warning("%s %d: refresh failed, kept cached file", name, year)
                        continue
                    raise
            if "source" not in df or (df["source"] == "entsoe").all():  # repairs use ENTSO-E
                df = repair_short_days(cfg, client, name, df, complete)
            df.to_parquet(path)


def prices_with_fallback(cfg: Config, client, start, end) -> pd.DataFrame:
    """Fetch a complete year of prices from ENTSO-E, or from Energy-Charts if ENTSO-E fails.

    ENTSO-E gets ``entsoe_attempts`` tries spaced ``spacing_minutes`` apart. Energy-Charts
    is only used after it matched the cached ENTSO-E prices of ``reference_year``.
    """
    fb = cfg["download"]["price_fallback"]
    waits = [fb["spacing_minutes"] * 60] * (fb["entsoe_attempts"] - 1)
    try:
        return fetch(cfg, client, "prices", start, end, waits=waits)
    except NoMatchingDataError:
        raise
    except Exception as exc:
        log.warning("prices %s: ENTSO-E failed, trying Energy-Charts: %s", start.year, redact(exc))
    verify_fallback(cfg)
    return energy_charts.fetch_prices(start, end)


def verify_fallback(cfg: Config) -> None:
    """Check Energy-Charts against cached ENTSO-E prices; raise if they do not match.

    Writes reports/tables/price_source_check.csv either way.
    """
    fb = cfg["download"]["price_fallback"]
    year = fb["reference_year"]
    path = cfg.path("raw") / "entsoe" / "prices" / f"{year}.parquet"
    if not path.exists():
        raise RuntimeError(f"cannot verify Energy-Charts: no cached ENTSO-E prices for {year}")
    ref = pd.read_parquet(path)
    if "source" in ref:  # files cached before the source column existed are all ENTSO-E
        ref = ref[ref["source"] == "entsoe"]
    ref = ref["price_eur_mwh"]
    tz = cfg["market"]["timezone"]
    start, _ = day_bounds(ref.index.min(), tz)
    _, end = day_bounds(ref.index.max(), tz)
    ec = energy_charts.fetch_prices(start.tz_convert(tz), end.tz_convert(tz))["price_eur_mwh"]
    result = {"reference_year": year, **energy_charts.compare(ref, ec, fb["tolerance_eur_mwh"])}
    out = cfg.path("reports") / "tables" / "price_source_check.csv"
    pd.DataFrame([result]).to_csv(out, index=False)
    log.info("price source check: %s", result)
    if not result["match"]:
        raise RuntimeError(f"Energy-Charts does not match ENTSO-E on {year}; not using it")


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


def check_cache(cfg: Config, series: list[str]) -> pd.DataFrame:
    """Check every cached (series, year) file over its full calendar window.

    Writes reports/tables/data_checks.csv (one row per file) and
    reports/tables/data_checks_short_days.csv (one row per day with the wrong step count,
    including days with no rows at all). The last day of the current year is reported but
    not counted, as it may still be published during the day.
    """
    tz = cfg["market"]["timezone"]
    rows, short = [], []
    for name in series:
        for f in sorted((cfg.path("raw") / "entsoe" / name).glob("*.parquet")):
            df = pd.read_parquet(f)
            start, end, complete = year_window(int(f.stem), tz)
            last_day = end.tz_localize(None) - pd.DateOffset(days=1)
            per_day = steps_per_day(df.index, tz, minutes_for(name, cfg), start.date(), last_day)
            counted = per_day if complete else per_day.iloc[:-1]
            bad = counted[~counted["ok"]]
            short += [{"series": name, "day": d.date(), **r} for d, r in bad.iterrows()]
            rows.append({
                "series": name, "year": int(f.stem), "complete_year": complete,
                "sources": ",".join(sorted(df["source"].unique())) if "source" in df else "entsoe",
                "rows": len(df), "days": len(per_day), "days_wrong_step_count": len(bad),
                "days_missing": int((bad["n"] == 0).sum()),
                "duplicate_timestamps": int(df.index.duplicated().sum()),
                "missing_values": int(df.isna().sum().sum()),
            })  # fmt: skip
    out = pd.DataFrame(rows)
    tables = cfg.path("reports") / "tables"
    out.to_csv(tables / "data_checks.csv", index=False)
    cols = ["series", "day", "n", "expected", "ok"]
    pd.DataFrame(short, columns=cols).to_csv(tables / "data_checks_short_days.csv", index=False)
    log.info("data checks written to %s", tables.relative_to(cfg.root))
    return out


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point; returns 1 if any data check fails."""
    cfg = load_config()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--series", nargs="+", default=cfg["download"]["series"], choices=list(QUERIES))
    p.add_argument("--years", nargs="+", type=int)
    p.add_argument(
        "--check-only", action="store_true", help="only check the cached files, no download"
    )
    p.add_argument(
        "--trial",
        metavar="YYYY-MM",
        help="fetch one month, run the checks, write nothing to data/raw",
    )
    args = p.parse_args(argv)
    log = setup_logging(cfg.path("logs"), "download")
    tz = cfg["market"]["timezone"]
    t0 = time.perf_counter()
    log.info("start: series=%s years=%s trial=%s", args.series, args.years, args.trial)

    stopped = False
    if args.check_only:
        summary = check_cache(cfg, args.series)
    elif args.trial:
        client = EntsoePandasClient(api_key=get_secret("ENTSOE_TOKEN"))
        start = pd.Timestamp(f"{args.trial}-01", tz=tz)
        end = (start.tz_localize(None) + pd.DateOffset(months=1)).tz_localize(tz)
        summary = pd.DataFrame(
            [
                check_series(fetch(cfg, client, s, start, end), s, tz, minutes_for(s, cfg))
                for s in args.series
            ]
        )
    else:
        # History comes from the File Library (eupl.data.fms); the API only refreshes the
        # current year for daily updates, unless --years asks for more.
        years = args.years or [pd.Timestamp.now(tz=tz).year]
        try:
            client = EntsoePandasClient(api_key=get_secret("ENTSOE_TOKEN"))
            download(cfg, client, args.series, years)
        except Exception as exc:
            # Log one clean line instead of a traceback, which would print the token in the URL.
            # Years already cached are kept, so the next run resumes where this one stopped.
            log.error("download stopped: %s: %s", type(exc).__name__, redact(exc))
            stopped = True
        summary = check_cache(cfg, args.series)  # check whatever is cached, even after a failure

    shown = summary.drop(columns="wrong_days", errors="ignore")
    log.info("checks:\n%s", shown.to_string(index=False))
    failed = summary[(summary["days_wrong_step_count"] > 0) | (summary["duplicate_timestamps"] > 0)]
    for _, r in failed.iterrows():
        log.error(
            "%s %s: %d days with wrong step count (see data_checks_short_days.csv)",
            r["series"],
            r.get("year", ""),
            r["days_wrong_step_count"],
        )
    log.info("end: %.1f s, %d files/series failed checks", time.perf_counter() - t0, len(failed))
    return 1 if len(failed) or stopped else 0


if __name__ == "__main__":
    raise SystemExit(main())
