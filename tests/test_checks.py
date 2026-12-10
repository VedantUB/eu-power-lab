import pandas as pd

from eupl.data.checks import check_series, day_bounds, expected_steps, steps_per_day

TZ = "Europe/Berlin"


def local_day_index(day: str, minutes: int) -> pd.DatetimeIndex:
    start, end = day_bounds(day, TZ)
    return pd.date_range(start, end, freq=f"{minutes}min", inclusive="left")


def test_expected_steps_on_normal_and_clock_change_days():
    assert expected_steps("2023-06-30", TZ, 60) == 24
    assert expected_steps("2023-03-26", TZ, 60) == 23  # spring forward
    assert expected_steps("2023-10-29", TZ, 60) == 25  # fall back
    assert expected_steps("2025-10-26", TZ, 15) == 100
    assert expected_steps("2025-03-30", TZ, 15) == 92


def test_day_bounds_are_local_midnights_not_24_hours():
    start, end = day_bounds("2023-03-26", TZ)
    assert end - start == pd.Timedelta(hours=23)
    assert end.tz_convert(TZ).hour == 0


def test_complete_clock_change_days_pass():
    idx = local_day_index("2023-03-26", 60).append(local_day_index("2023-10-29", 60))
    out = steps_per_day(idx, TZ, lambda d: 60).loc[["2023-03-26", "2023-10-29"]]
    assert out["ok"].all()  # the days in between have no rows and are (correctly) not ok
    assert out["n"].tolist() == [23, 25]


def test_missing_step_and_resolution_switch_are_detected():
    switch = pd.Timestamp("2025-10-01")
    idx = local_day_index("2025-09-30", 60).append(local_day_index("2025-10-01", 15)[:-1])
    out = steps_per_day(idx, TZ, lambda d: 60 if d < switch else 15)
    assert out.loc["2025-09-30", "ok"]
    assert not out.loc["2025-10-01", "ok"]  # 95 of 96 quarter-hours
    assert out.loc["2025-10-01", "expected"] == 96


def test_check_series_ignores_last_day_and_counts_duplicates():
    idx = local_day_index("2025-10-02", 15).append(local_day_index("2025-10-03", 15)[:40])
    idx = idx.append(idx[:1])  # one duplicate timestamp
    df = pd.DataFrame({"x": 1.0}, index=idx)
    s = check_series(df, "x", TZ, lambda d: 15)
    assert s["days_wrong_step_count"] == 1  # 2025-10-02 has 97 rows because of the duplicate
    assert s["duplicate_timestamps"] == 1
    assert s["last_day_steps"] == "40/96"


def test_a_day_with_no_rows_is_reported_not_skipped():
    idx = local_day_index("2026-11-20", 15).append(local_day_index("2026-11-22", 15))
    out = steps_per_day(idx, TZ, lambda d: 15)
    assert out.loc["2026-11-21", "n"] == 0
    assert not out.loc["2026-11-21", "ok"]


def test_explicit_window_catches_missing_first_and_last_days():
    idx = local_day_index("2026-01-02", 15)
    out = steps_per_day(idx, TZ, lambda d: 15, first_day="2026-01-01", last_day="2026-01-03")
    assert out["n"].tolist() == [0, 96, 0]
