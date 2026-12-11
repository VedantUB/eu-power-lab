import numpy as np
import pandas as pd
import pytest

from eupl.data.checks import day_bounds
from eupl.data.panel import add_calendar, residual_load, sdac_prices, to_hourly

TZ = "Europe/Berlin"


def quarter_hours(day: str) -> pd.DatetimeIndex:
    s, e = day_bounds(day, TZ)
    return pd.date_range(s, e, freq="15min", inclusive="left")


@pytest.mark.parametrize("day, hours", [("2025-03-30", 23), ("2025-10-26", 25), ("2025-11-10", 24)])
def test_hourly_panel_has_23_24_25_hours_on_clock_change_days(day, hours):
    qh = pd.DataFrame({"x": 1.0}, index=quarter_hours(day))
    hourly = add_calendar(to_hourly(qh, 4), TZ)
    assert len(hourly) == hours
    assert hourly["local_date"].nunique() == 1
    if hours == 25:  # 02:00-03:00 local happens twice in autumn
        assert (hourly["local_hour"] == 2).sum() == 2


def test_quarter_hours_are_averaged_and_incomplete_hours_become_nan():
    idx = quarter_hours("2026-01-05")[:8]  # two hours
    df = pd.DataFrame({"p": [10.0, 20.0, 30.0, 40.0, 1.0, 2.0, 3.0, 4.0]}, index=idx)
    full = to_hourly(df, 4)
    assert full["p"].tolist() == [25.0, 2.5]
    part = to_hourly(df.drop(idx[5]), 4)  # second hour now has 3 of 4 quarter-hours
    assert part["p"].iloc[0] == 25.0 and np.isnan(part["p"].iloc[1])


def test_hourly_prices_before_switch_need_one_value_per_hour():
    s, _ = day_bounds("2025-09-30", TZ)
    hourly = pd.DataFrame({"p": [5.0, 6.0]}, index=pd.date_range(s, periods=2, freq="h"))
    steps = pd.Series(1, index=hourly.index)
    assert to_hourly(hourly, steps)["p"].tolist() == [5.0, 6.0]


def _fms_prices(rows):
    cols = ["DateTime(UTC)", "ResolutionCode", "ContractType", "Sequence",
            "Price[Currency/MWh]", "UpdateTime(UTC)"]  # fmt: skip
    return pd.DataFrame(rows, columns=cols)


def test_sdac_prices_keep_sequence_1_day_ahead_only():
    raw = _fms_prices([
        ("2026-11-01 00:00:00", "PT15M", "Day-ahead", 1, 251.50, "2026-10-31 13:05:07"),
        ("2026-11-01 00:00:00", "PT15M", "Day-ahead", 2, 233.08, "2026-10-30 10:10:06"),
        ("2026-11-01 00:15:00", "PT15M", "Day-ahead", " 1", 243.85, "2026-10-31 13:05:07"),
        ("2026-11-01 00:15:00", "PT15M", "Intraday", 1, 999.0, "2026-10-31 13:05:07"),
    ])  # fmt: skip
    out = sdac_prices(raw)
    assert out["price_eur_mwh"].tolist() == [251.50, 243.85]
    assert out["minutes"].tolist() == [15, 15]


def test_identical_republication_is_collapsed():
    raw = _fms_prices([
        ("2026-02-28 23:00:00", "PT15M", "Day-ahead", 1, 47.65, "2026-11-19 10:19:45"),
        ("2026-02-28 23:00:00", "PT15M", "Day-ahead", 1, 47.65, "2026-03-03 17:56:18"),
    ])  # fmt: skip
    out = sdac_prices(raw)
    assert len(out) == 1 and out["price_eur_mwh"].iloc[0] == 47.65


def test_conflicting_duplicate_prices_raise():
    raw = _fms_prices([
        ("2026-11-01 00:00:00", "PT15M", "Day-ahead", 1, 251.50, "2026-10-31 13:05:07"),
        ("2026-11-01 00:00:00", "PT15M", "Day-ahead", 1, 251.60, "2026-11-19 10:19:45"),
    ])  # fmt: skip
    with pytest.raises(ValueError, match="conflicting SDAC prices"):
        sdac_prices(raw)


def test_residual_load_is_load_minus_wind_and_solar_forecasts():
    row = pd.DataFrame({
        "load_forecast_mw": [60000.0, 60000.0], "wind_onshore_forecast_mw": [20000.0, 20000.0],
        "wind_offshore_forecast_mw": [3000.0, 3000.0], "solar_forecast_mw": [7000.0, np.nan],
    })  # fmt: skip
    out = residual_load(row)
    assert out.iloc[0] == 30000.0
    assert np.isnan(out.iloc[1])  # a missing term makes the residual missing, not larger
