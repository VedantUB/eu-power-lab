"""Model features for the hourly day-ahead price, built only from data known at gate closure.

``build_features(frame)`` works on any frame with the panel columns. Called on
``available(panel, D)`` it uses only what is known for day D; tests check that the rows for
D are identical whether built from the masked frame or the full panel.
"""

from __future__ import annotations

import holidays
import pandas as pd

FORECASTS = {
    "load_forecast_mw": "load",
    "wind_onshore_forecast_mw": "wind_on",
    "wind_offshore_forecast_mw": "wind_off",
    "solar_forecast_mw": "solar",
    "residual_load_forecast_mw": "resid",
}
CALENDAR = ["hour", "day_of_week", "month", "is_holiday", "is_bridge_day"]
PRICE_LAGS = [2, 3, 7]  # same hour on D-2, D-3, D-7 (all 24 hours of D-1 come separately)
LOOKBACK_DAYS = 8  # the oldest input is D-7, so a forecast needs days D-8 (margin) to D


def price_matrix(frame: pd.DataFrame) -> pd.DataFrame:
    """Prices as a (local date x local hour 0-23) table.

    On a 25-hour day the two hour-2 prices are averaged; on a 23-hour day hour 2 is taken
    from hour 1, the same rule as the naive baselines.
    """
    m = frame.groupby(["local_date", "local_hour"])["price_eur_mwh"].mean().unstack()
    return m.reindex(columns=range(24)).ffill(axis=1)


def day_flags(dates: pd.Series) -> pd.DataFrame:
    """Holiday and bridge-day flags for local dates (both known long in advance).

    Holiday: German nationwide public holiday. Bridge day: a Friday right after a holiday, or
    a Monday right before one (e.g. the Friday after Ascension, the worst load-forecast day
    in 2023 and 2024).
    """
    years = range(dates.dt.year.min() - 1, dates.dt.year.max() + 2)
    hol = holidays.Germany(years=years)
    d = dates.dt.date
    is_hol = d.map(lambda x: x in hol)
    prev_hol = (dates - pd.Timedelta(days=1)).dt.date.map(lambda x: x in hol)
    next_hol = (dates + pd.Timedelta(days=1)).dt.date.map(lambda x: x in hol)
    dow = dates.dt.day_of_week
    bridge = ~is_hol & (((dow == 4) & prev_hol) | ((dow == 0) & next_hol))
    return pd.DataFrame({"is_holiday": is_hol.astype(int), "is_bridge_day": bridge.astype(int)},
                        index=dates.index)  # fmt: skip


def build_features(frame: pd.DataFrame) -> pd.DataFrame:
    """One row per hour of ``frame``: features for forecasting that hour's price.

    Columns: ``p_d1_h00`` ... ``p_d1_h23`` (all prices of D-1), ``p_d2``, ``p_d3``, ``p_d7``
    (same local hour), the five day-ahead forecasts for the hour, each forecast's daily min,
    max and mean over day D, and the calendar columns. Also returns ``local_date`` and the
    target ``price_eur_mwh`` (NaN where not known) for convenience; they are not features.
    """
    pm = price_matrix(frame)
    dates = frame["local_date"]
    out = pd.DataFrame(index=frame.index)

    d1 = pm.shift(1, freq="D").reindex(dates)  # prices of D-1, all 24 hours
    d1.columns = [f"p_d1_h{h:02d}" for h in d1.columns]
    out[d1.columns] = d1.to_numpy()
    keys = pd.MultiIndex.from_arrays([dates, frame["local_hour"]])
    for k in PRICE_LAGS:
        lagged = pm.shift(k, freq="D").stack(future_stack=True)  # (date, hour) -> price of D-k
        out[f"p_d{k}"] = lagged.reindex(keys).to_numpy()

    for col, short in FORECASTS.items():
        out[f"{short}_fc"] = frame[col]
        daily = frame.groupby("local_date")[col]
        for stat in ("min", "max", "mean"):
            out[f"{short}_fc_day_{stat}"] = daily.transform(stat)

    out["hour"] = frame["local_hour"]
    out["day_of_week"] = frame["day_of_week"]
    out["month"] = frame["month"]
    out[["is_holiday", "is_bridge_day"]] = day_flags(dates).to_numpy()
    out["local_date"] = dates
    out["price_eur_mwh"] = frame["price_eur_mwh"]
    return out


def feature_names() -> list[str]:
    """Return the model inputs, in a fixed order."""
    names = [f"p_d1_h{h:02d}" for h in range(24)] + [f"p_d{k}" for k in PRICE_LAGS]
    for short in FORECASTS.values():
        names += [f"{short}_fc"] + [f"{short}_fc_day_{s}" for s in ("min", "max", "mean")]
    return names + CALENDAR


def for_day(info: pd.DataFrame, day: pd.Timestamp) -> pd.DataFrame:
    """Feature rows for the hours of ``day`` only, built from the last few days of ``info``."""
    day = pd.Timestamp(day)
    recent = info[info["local_date"] >= day - pd.Timedelta(days=LOOKBACK_DAYS)]
    f = build_features(recent)
    return f[f["local_date"] == day]
