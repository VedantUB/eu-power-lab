"""What is known when the forecast for delivery day D is made (before 12:00 on D-1, local time).

Every model sees the panel only through ``available(panel, day)``, which blanks each value
that would not yet be known at gate closure. This is the single place where look-ahead is
prevented, and tests/test_walkforward.py proves it by scrambling everything after the cut-off.
"""

from __future__ import annotations

import pandas as pd

from eupl.data.checks import day_bounds

GATE_CLOSURE_HOUR = 12  # SDAC gate closure: 12:00 local (CET/CEST) on D-1

# Column -> when its values become known, relative to delivery day D:
#   "prices_D-1": the day-ahead price of every hour of D-1 (cleared in the D-2 auction and
#                 published around 12:45 on D-2, so fully known at 12:00 on D-1);
#   "forecast_D": TSO day-ahead forecasts for D (published before gate closure on D-1);
#   "gate_closure": measurements (actual load and generation) up to 12:00 on D-1.
AVAILABILITY = {
    "price_eur_mwh": "prices_D-1",
    "price_source": "prices_D-1",  # metadata of the price, hidden together with it
    "load_forecast_mw": "forecast_D",
    "wind_onshore_forecast_mw": "forecast_D",
    "wind_offshore_forecast_mw": "forecast_D",
    "solar_forecast_mw": "forecast_D",
    "residual_load_forecast_mw": "forecast_D",
    "load_actual_mw": "gate_closure",
    "wind_onshore_actual_mw": "gate_closure",
    "wind_offshore_actual_mw": "gate_closure",
    "solar_actual_mw": "gate_closure",
    "gen_lignite_mw": "gate_closure",
    "gen_hard_coal_mw": "gate_closure",
    "gen_gas_mw": "gate_closure",
    "gen_nuclear_mw": "gate_closure",
    "gen_hydro_mw": "gate_closure",
    "gen_biomass_mw": "gate_closure",
    "gen_other_mw": "gate_closure",
}


def cutoffs(day: pd.Timestamp | str, tz: str) -> dict[str, pd.Timestamp]:
    """Return the UTC cut-off per availability rule for delivery day ``day``.

    A value is known if its timestamp is strictly before the cut-off.
    """
    d_start, d_end = day_bounds(day, tz)  # delivery day D in UTC
    prev = (pd.Timestamp(day).normalize() - pd.DateOffset(days=1)).tz_localize(tz)
    gate = (prev + pd.Timedelta(hours=GATE_CLOSURE_HOUR)).tz_convert("UTC")
    return {"prices_D-1": d_start, "forecast_D": d_end, "gate_closure": gate}


def available(panel: pd.DataFrame, day: pd.Timestamp | str, tz: str) -> pd.DataFrame:
    """Return the panel as it is known at gate closure for delivery day ``day``.

    Rows after the end of D are dropped (nothing about D+1 is needed); in the rest, every
    value at or after its column's cut-off is set to NaN. Columns not listed in
    ``AVAILABILITY`` are calendar columns (known in advance) and are kept as they are.
    Raises if a numeric column has no availability rule, so a new column cannot slip in
    without a decision about when it is known.
    """
    cut = cutoffs(day, tz)
    out = panel[panel.index < cut["forecast_D"]].copy()
    unknown = [c for c in out.select_dtypes("number") if c not in AVAILABILITY and not _calendar(c)]
    if unknown:
        raise KeyError(f"no availability rule for columns {unknown}")
    for col, rule in AVAILABILITY.items():
        if col in out:
            out.loc[out.index >= cut[rule], col] = float("nan")
    return out


def _calendar(col: str) -> bool:
    return col in {"local_hour", "day_of_week", "month", "year", "week_hour"}
