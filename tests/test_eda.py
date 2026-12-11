import numpy as np
import pandas as pd

from eupl.data.panel import add_calendar
from eupl.eda import add_day_info, binned_curve, profile

TZ = "Europe/Berlin"


def _panel(start: str, end: str) -> pd.DataFrame:
    s = pd.Timestamp(start, tz=TZ).tz_convert("UTC")
    e = pd.Timestamp(end, tz=TZ).tz_convert("UTC")
    idx = pd.date_range(s, e, freq="h", inclusive="left")
    return add_calendar(pd.DataFrame({"v": np.arange(len(idx), dtype=float)}, index=idx), TZ)


def test_day_types_seasons_and_week_hour():
    p = add_day_info(_panel("2025-12-24", "2025-12-29"))  # Wed..Sun, with Christmas
    day = p.groupby("local_date")["day_type"].first()
    assert day[pd.Timestamp("2025-12-24")] == "weekday"  # Christmas Eve is not a public holiday
    assert day[pd.Timestamp("2025-12-25")] == "holiday"
    assert day[pd.Timestamp("2025-12-26")] == "holiday"
    assert day[pd.Timestamp("2025-12-27")] == "weekend"
    assert (p["season"] == "winter").all()
    first = p.iloc[0]
    assert first["week_hour"] == 2 * 24  # Wednesday 00:00 local
    assert p["week_hour"].max() == 6 * 24 + 23  # Sunday 23:00


def test_profile_counts_the_repeated_autumn_hour_in_its_mean():
    p = _panel("2025-10-26", "2025-10-27")  # 25 hours, local hour 2 twice
    prof = profile(p.assign(one=1.0, k="x"), "v", ["k"])
    assert len(prof) == 24
    vals = p.loc[p["local_hour"] == 2, "v"]
    assert len(vals) == 2 and prof.loc[2, "x"] == vals.mean()


def test_binned_curve_takes_median_per_bin_and_drops_sparse_bins():
    x = pd.Series([1, 2, 3, 11, 12, 13, 25])
    y = pd.Series([10, 20, 30, 100, 200, 300, 999])
    out = binned_curve(x, y, width=10, min_count=3, smooth=1)
    assert out.to_dict() == {5.0: 20.0, 15.0: 200.0}  # the bin with one point is dropped
