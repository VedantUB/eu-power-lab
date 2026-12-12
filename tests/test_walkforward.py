import numpy as np
import pandas as pd
import pytest

from eupl.data.panel import add_calendar
from eupl.forecast.availability import AVAILABILITY, available, cutoffs
from eupl.forecast.baselines import NaiveLag
from eupl.forecast.walkforward import walk_forward

TZ = "Europe/Berlin"


def make_panel(start="2025-03-20", end="2025-04-20", seed=0) -> pd.DataFrame:
    """Hourly panel with every column that has an availability rule (random values)."""
    s = pd.Timestamp(start, tz=TZ).tz_convert("UTC")
    e = pd.Timestamp(end, tz=TZ).tz_convert("UTC")
    idx = pd.date_range(s, e, freq="h", inclusive="left", name="timestamp_utc")
    rng = np.random.default_rng(seed)
    cols = {c: rng.normal(100, 30, len(idx)) for c in AVAILABILITY if c != "price_source"}
    df = pd.DataFrame(cols, index=idx).assign(price_source="entsoe_fms")
    return add_calendar(df, TZ)


class UsesEverything:
    """A test model whose forecast depends on every numeric value it is shown."""

    name = "uses_everything"

    def fit(self, history):
        self.mean = history.select_dtypes("number").mean().sum()
        return self

    def predict(self, info, day):
        target = info[info["local_date"] == pd.Timestamp(day)]
        total = np.nansum(info.select_dtypes("number").to_numpy())
        return pd.Series(total + self.mean, index=target.index, name=self.name)


def scramble_future(panel: pd.DataFrame, day: str) -> pd.DataFrame:
    """Overwrite every value that is NOT known at gate closure for ``day`` with garbage."""
    cut = cutoffs(day, TZ)
    out = panel.copy()
    for col, rule in AVAILABILITY.items():
        late = out.index >= cut[rule]
        out.loc[late, col] = "garbage" if col == "price_source" else -9999.0
    return out


def test_cutoffs_for_a_winter_day():
    cut = cutoffs("2025-01-15", TZ)
    assert cut["prices_D-1"] == pd.Timestamp("2025-01-14 23:00", tz="UTC")  # D starts 00:00 CET
    assert cut["gate_closure"] == pd.Timestamp("2025-01-14 11:00", tz="UTC")  # 12:00 CET on D-1
    assert cut["forecast_D"] == pd.Timestamp("2025-01-15 23:00", tz="UTC")


def test_available_blanks_prices_of_d_and_actuals_after_gate_closure():
    p = make_panel()
    info = available(p, "2025-04-10", TZ)
    cut = cutoffs("2025-04-10", TZ)
    assert info.index.max() < cut["forecast_D"]  # nothing after D
    assert info.loc[info.index >= cut["prices_D-1"], "price_eur_mwh"].isna().all()
    assert info.loc[info.index < cut["prices_D-1"], "price_eur_mwh"].notna().all()  # D-1 known
    assert info.loc[info.index >= cut["gate_closure"], "load_actual_mw"].isna().all()
    assert (
        info.loc[info.index >= cut["prices_D-1"], "load_forecast_mw"].notna().all()
    )  # D's forecast


def test_available_refuses_columns_without_a_rule():
    p = make_panel().assign(mystery_mw=1.0)
    with pytest.raises(KeyError, match="mystery_mw"):
        available(p, "2025-04-10", TZ)


@pytest.mark.parametrize("day", ["2025-03-30", "2025-04-02", "2025-04-12"])  # incl. a DST day
def test_no_feature_uses_later_data(day):
    """Scrambling everything after the cut-offs must not change any forecast for D."""
    p = make_panel()
    models = lambda: [NaiveLag(1), NaiveLag(7), UsesEverything()]  # noqa: E731
    clean = walk_forward(p, models(), day, day, TZ)
    dirty = walk_forward(scramble_future(p, day), models(), day, day, TZ)
    forecasts = ["naive_D-1", "naive_D-7", "uses_everything"]
    pd.testing.assert_frame_equal(clean[forecasts], dirty[forecasts])


def test_naive_lag_takes_same_local_hour_and_handles_clock_changes():
    p = make_panel()
    info = available(p, "2025-04-01", TZ)
    f = NaiveLag(1).predict(info, pd.Timestamp("2025-04-01"))
    src = p[p["local_date"] == pd.Timestamp("2025-03-31")].set_index("local_hour")["price_eur_mwh"]
    assert np.allclose(f.to_numpy(), src.loc[range(24)].to_numpy())
    # D-1 = 2025-03-30 has 23 hours (no hour 2): hour 2 of D takes hour 1 of D-1
    f = NaiveLag(1).predict(available(p, "2025-03-31", TZ), pd.Timestamp("2025-03-31"))
    spring = p[p["local_date"] == pd.Timestamp("2025-03-30")].set_index("local_hour")[
        "price_eur_mwh"
    ]
    assert len(f) == 24 and f.iloc[2] == spring.loc[1]


def test_refits_are_weekly_and_see_only_known_targets():
    seen = []

    class Recorder(NaiveLag):
        def fit(self, history):
            seen.append(history.dropna(subset=["price_eur_mwh"]).index.max())
            return self

    p = make_panel()
    walk_forward(p, [Recorder(1)], "2025-04-01", "2025-04-14", TZ, refit_days=7)
    assert len(seen) == 2  # 14 days, weekly refits
    for last, block_start in zip(seen, ["2025-04-01", "2025-04-08"], strict=True):
        assert last < cutoffs(block_start, TZ)["prices_D-1"]
