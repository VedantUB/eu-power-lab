"""Build the hourly modelling panel: data/processed/panel_hourly.parquet.

Sources, in order of preference for each timestamp:
1. ENTSO-E File Library monthly extracts (data/raw/entsoe_fms/), the historical backbone;
2. ENTSO-E API cache (data/raw/entsoe/), for recent days not yet in the File Library
   (prices, load and wind/solar forecasts);
3. Energy-Charts, prices only, for the delivery days listed in configs (``price_fill_days``),
   which have no SDAC price on ENTSO-E at all.

Only data preparation happens here (choosing the SDAC price, aligning to hours, residual
load). Model features (lags, calendar effects beyond the basic columns) are built later.
Run with ``uv run python -m eupl.data.panel`` (part of ``make data``).
"""

from __future__ import annotations

import logging
import time

import pandas as pd

from eupl.config import Config, load_config
from eupl.data import energy_charts
from eupl.data.checks import day_bounds
from eupl.data.download import _snake
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.data.panel")

# Panel column -> (unit, usable as a model feature?). "False" means the value is only known
# after delivery (or is the target), so using it as an input would be look-ahead.
COLUMNS = {
    "price_eur_mwh": ("EUR/MWh", False),  # the target
    "load_forecast_mw": ("MW", True),  # TSO day-ahead forecast, published before 12:00 D-1
    "wind_onshore_forecast_mw": ("MW", True),
    "wind_offshore_forecast_mw": ("MW", True),
    "solar_forecast_mw": ("MW", True),
    "residual_load_forecast_mw": ("MW", True),
    "load_actual_mw": ("MW", False),  # analysis only (forecast error), known after delivery
    # Actual generation (File Library 16.1.B&C): analysis only, known after delivery.
    "wind_onshore_actual_mw": ("MW", False),
    "wind_offshore_actual_mw": ("MW", False),
    "solar_actual_mw": ("MW", False),
    "gen_lignite_mw": ("MW", False),
    "gen_hard_coal_mw": ("MW", False),
    "gen_gas_mw": ("MW", False),
    "gen_nuclear_mw": ("MW", False),
    "gen_hydro_mw": ("MW", False),
    "gen_biomass_mw": ("MW", False),
    "gen_other_mw": ("MW", False),
}

# Panel fuel group -> ENTSO-E production types. A group is NaN in an hour if any member is
# missing, so a gap never shows up as lower output.
FUEL_GROUPS = {
    "gen_lignite_mw": ["Fossil Brown coal/Lignite"],
    "gen_hard_coal_mw": ["Fossil Hard coal"],
    "gen_gas_mw": ["Fossil Gas"],
    "gen_nuclear_mw": ["Nuclear"],
    "gen_hydro_mw": [  # pumped storage counted as generation only (its pumping is consumption)
        "Hydro Run-of-river and pondage",
        "Hydro Water Reservoir",
        "Hydro Pumped Storage",
    ],
    "gen_biomass_mw": ["Biomass"],
    "gen_other_mw": [
        "Fossil Oil",
        "Fossil Coal-derived gas",
        "Waste",
        "Geothermal",
        "Other",
        "Other renewable",
    ],
}
ACTUALS = {
    "wind_onshore_actual_mw": "Wind Onshore",
    "wind_offshore_actual_mw": "Wind Offshore",
    "solar_actual_mw": "Solar",
}


def _utc(s: pd.Series) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(s)).tz_localize("UTC")


def _fms(cfg: Config, name: str) -> pd.DataFrame:
    files = sorted((cfg.path("raw") / "entsoe_fms" / name).glob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"no File Library files for {name}; run make data")
    return pd.concat((pd.read_parquet(f) for f in files), ignore_index=True)


def sdac_prices(raw: pd.DataFrame) -> pd.DataFrame:
    """Keep the SDAC price from File Library price rows: day-ahead contract, sequence 1.

    Sequence 2 is a different series (up to 224 EUR/MWh apart in Nov 2026); sequence 1
    matched the API's SDAC prices exactly. ENTSO-E sometimes publishes the same day twice
    (2026-03-01 was republished on 2026-11-19 with identical prices): identical copies are
    collapsed to the latest publication, but copies with different prices raise an error,
    because then we cannot know which one is right.
    """
    seq = raw["Sequence"].astype(str).str.strip()
    keep = raw[(raw["ContractType"] == "Day-ahead") & (seq == "1")]
    out = pd.DataFrame({
        "price_eur_mwh": keep["Price[Currency/MWh]"].to_numpy(),
        "minutes": keep["ResolutionCode"].map({"PT60M": 60, "PT15M": 15}).to_numpy(),
        "updated": pd.to_datetime(keep["UpdateTime(UTC)"]).to_numpy(),
    }, index=_utc(keep["DateTime(UTC)"]))  # fmt: skip
    out = out.sort_values("updated").sort_index(kind="stable")
    dup = out.index.duplicated(keep=False)
    if dup.any():
        spread = out[dup].groupby(level=0)["price_eur_mwh"].nunique()
        if (spread > 1).any():
            raise ValueError(f"conflicting SDAC prices at {list(spread[spread > 1].index[:3])}")
        log.info("SDAC prices: %d timestamps published twice with identical prices; "
                 "kept the latest publication", len(spread))  # fmt: skip
        out = out[~out.index.duplicated(keep="last")]
    return out.drop(columns="updated").assign(source="entsoe_fms")


def fifteen_min(raw: pd.DataFrame, value: str, by: str | None = None) -> pd.DataFrame:
    """Pivot File Library rows to one column per ``by`` value (or one column), UTC index."""
    raw = raw.assign(t=_utc(raw["DateTime(UTC)"]))
    if by is None:
        out = raw.set_index("t")[[value]]
    else:
        out = raw.pivot_table(index="t", columns=by, values=value, aggfunc="first")
    if out.index.duplicated().any():
        raise ValueError(f"duplicate timestamps in {value}")
    return out.sort_index()


def to_hourly(df: pd.DataFrame, steps: pd.Series | int) -> pd.DataFrame:
    """Average each column per UTC hour; an hour with fewer than ``steps`` values becomes NaN.

    Requiring the full count stops a half-reported hour (e.g. 2 of 4 quarter-hours) from
    looking like a normal value. ``steps`` may vary by hour (prices: 1 before the 15-minute
    switch, 4 after). Germany's UTC offset is a whole hour, so UTC hours = local hours.
    """
    g = df.groupby(df.index.floor("h"))
    mean, count = g.mean(), g.count()
    need = steps if isinstance(steps, int) else steps.reindex(mean.index)
    return mean.where(count.ge(need, axis=0))


def residual_load(df: pd.DataFrame) -> pd.Series:
    """Load forecast minus wind (onshore + offshore) and solar forecasts, in MW.

    The demand left for thermal plants, storage and imports. All terms are day-ahead
    forecasts, so it is known before gate closure. If any term is missing the result is
    missing (``min_count=3``), rather than silently treating the gap as zero output.
    """
    wind_solar = ["wind_onshore_forecast_mw", "wind_offshore_forecast_mw", "solar_forecast_mw"]
    return df["load_forecast_mw"] - df[wind_solar].sum(axis=1, min_count=3)


def fuel_groups(gen: pd.DataFrame) -> pd.DataFrame:
    """Sum hourly generation per production type into the panel's fuel groups and actuals.

    ``gen`` has one column per ENTSO-E production type. Nuclear is set to 0 after its last
    reported value, because Germany's last three reactors shut down on 2023-04-15: from then
    on zero output is a fact, not missing data. Any other gap stays NaN.
    """
    gen = gen.copy()
    if "Nuclear" in gen and gen["Nuclear"].notna().any():
        gen.loc[gen.index > gen["Nuclear"].last_valid_index(), "Nuclear"] = 0.0
    out = pd.DataFrame(index=gen.index)
    for col, members in FUEL_GROUPS.items():
        present = gen.reindex(columns=members)
        out[col] = present.sum(axis=1, min_count=len(members))  # NaN if any member missing
    for col, ptype in ACTUALS.items():
        out[col] = gen.get(ptype)
    return out


def add_calendar(panel: pd.DataFrame, tz: str) -> pd.DataFrame:
    """Add local calendar columns; the index stays in UTC."""
    local = panel.index.tz_convert(tz)
    return panel.assign(
        local_time=local,
        local_date=local.tz_localize(None).normalize(),
        local_hour=local.hour,  # 23/25 hours on clock-change days; hour 2 repeats in autumn
        day_of_week=local.day_of_week,  # Monday = 0
        month=local.month,
    )


def build(cfg: Config) -> pd.DataFrame:
    """Assemble the hourly panel from the cached raw files (no API calls except fills)."""
    tz = cfg["market"]["timezone"]
    switch_utc = day_bounds(cfg["market"]["mtu_switch"], tz)[0]

    # Prices: File Library first, then API cache for later timestamps, then listed fills.
    prices = sdac_prices(_fms(cfg, "prices"))
    for f in sorted((cfg.path("raw") / "entsoe" / "prices").glob("*.parquet")):
        api = pd.read_parquet(f)[["price_eur_mwh"]].assign(source="entsoe_api")
        api["minutes"] = [60 if t < switch_utc else 15 for t in api.index]
        prices = pd.concat([prices, api[~api.index.isin(prices.index)]])
    for day in cfg["download"]["price_fallback"].get("fill_days", []):
        s, e = (t.tz_convert(tz) for t in day_bounds(day, tz))
        cache = cfg.path("raw") / "energy_charts" / f"prices_{day}.parquet"
        if not cache.exists():  # fetch once, so later builds are offline and reproducible
            cache.parent.mkdir(parents=True, exist_ok=True)
            energy_charts.fetch_prices(s, e).to_parquet(cache)
        fill = pd.read_parquet(cache).assign(minutes=15 if s >= switch_utc else 60)
        log.info("prices %s: %d rows filled from Energy-Charts (no SDAC price on ENTSO-E)",
                 day, len(fill))  # fmt: skip
        prices = pd.concat([prices[(prices.index < s) | (prices.index >= e)], fill])
    prices = prices.sort_index()
    steps = (60 // prices["minutes"]).groupby(prices.index.floor("h")).max()
    hourly_price = to_hourly(prices[["price_eur_mwh"]], steps)
    price_source = prices["source"].groupby(prices.index.floor("h")).agg(
        lambda s: ",".join(sorted(set(s))))  # fmt: skip

    load_fc = fifteen_min(_fms(cfg, "load_forecast"), "TotalLoad[MW]")
    load_act = fifteen_min(_fms(cfg, "load_actual"), "TotalLoad[MW]")
    ws = fifteen_min(_fms(cfg, "wind_solar_forecast"), "DayAheadGenerationForecast[MW]",
                     by="ProductionType")  # fmt: skip
    fund = pd.concat({
        "load_forecast_mw": load_fc["TotalLoad[MW]"],
        "wind_onshore_forecast_mw": ws["Wind Onshore"],
        "wind_offshore_forecast_mw": ws["Wind Offshore"],
        "solar_forecast_mw": ws["Solar"],
        "load_actual_mw": load_act["TotalLoad[MW]"],
    }, axis=1)  # fmt: skip
    # Daily updates: the API cache (current year) fills timestamps the File Library does not
    # have yet, e.g. today's and tomorrow's forecasts. File Library values always win.
    for name in ("load", "wind_solar_forecast"):
        for f in sorted((cfg.path("raw") / "entsoe" / name).glob("*.parquet")):
            api = pd.read_parquet(f).reindex(columns=fund.columns)
            fund = fund.combine_first(api)
    hourly_fund = to_hourly(fund, 4)

    # Actual generation per production type: File Library first, API cache for recent days
    # (its columns are gen_<snake name>_mw), then hourly per type, then fuel groups.
    gen = fifteen_min(_fms(cfg, "generation"), "ActualGenerationOutput[MW]", by="ProductionType")
    api_names = {f"gen_{_snake(t)}_mw": t for t in gen.columns}
    for f in sorted((cfg.path("raw") / "entsoe" / "generation").glob("*.parquet")):
        api = pd.read_parquet(f).rename(columns=api_names).reindex(columns=gen.columns)
        gen = gen.combine_first(api)
    hourly_gen = fuel_groups(to_hourly(gen, 4))

    start = day_bounds(cfg["period"]["start"], tz)[0]
    end = prices.index.max().floor("h") + pd.Timedelta(hours=1)
    grid = pd.date_range(start, end, freq="h", inclusive="left", name="timestamp_utc")
    panel = pd.concat([hourly_price, hourly_fund, hourly_gen], axis=1).reindex(grid)
    panel["residual_load_forecast_mw"] = residual_load(panel)
    panel["price_source"] = price_source.reindex(grid)
    return add_calendar(panel[[*COLUMNS, "price_source"]], tz)


def main() -> int:
    """Build the panel and write it with a column summary to reports/tables."""
    cfg = load_config()
    setup_logging(cfg.path("logs"), "panel")
    t0 = time.perf_counter()
    log.info("start")
    panel = build(cfg)
    out = cfg.path("processed") / "panel_hourly.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    panel.to_parquet(out)
    summary = pd.DataFrame([{
        "column": c, "unit": u, "feature_before_gate_closure": ok,
        "first_utc": panel[c].first_valid_index(), "last_utc": panel[c].last_valid_index(),
        "missing_hours": int(panel[c].isna().sum()),
    } for c, (u, ok) in COLUMNS.items()])  # fmt: skip
    summary.to_csv(cfg.path("reports") / "tables" / "panel_columns.csv", index=False)
    log.info("panel: %d hours, %s .. %s\n%s", len(panel), panel.index.min(), panel.index.max(),
             summary.to_string(index=False))  # fmt: skip
    log.info("end: %.1f s", time.perf_counter() - t0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
