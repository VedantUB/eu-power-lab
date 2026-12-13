import numpy as np
import pandas as pd
import pytest

from eupl.forecast.availability import available
from eupl.forecast.evaluate import dm_test, regime
from eupl.forecast.features import build_features, day_flags, feature_names, for_day
from eupl.forecast.gbm import BASE_PARAMS, LightGBMForecaster
from eupl.forecast.lear import LEAR, AsinhScaler
from eupl.forecast.walkforward import walk_forward
from tests.test_walkforward import TZ, UsesEverything, make_panel, scramble_future

SMALL_GBM = {**BASE_PARAMS, "num_leaves": 7, "learning_rate": 0.1, "n_trees": 20,
             "min_data_in_leaf": 5}  # fmt: skip


@pytest.mark.parametrize("day", ["2025-04-02", "2025-03-30"])
def test_features_for_d_are_the_same_from_the_masked_or_the_full_panel(day):
    """Features for D only use data known at gate closure: masking cannot change them."""
    p = make_panel()
    full = build_features(p)
    full = full[full["local_date"] == pd.Timestamp(day)][feature_names()]
    masked = for_day(available(p, day, TZ), day)[feature_names()]
    pd.testing.assert_frame_equal(full, masked)


def test_feature_values_by_hand():
    p = make_panel()
    f = build_features(p).set_index("local_date", append=True)
    row = f.xs(pd.Timestamp("2025-04-10"), level="local_date").iloc[5]  # local hour 5
    prices = p.set_index(["local_date", "local_hour"])["price_eur_mwh"]
    assert row["p_d1_h23"] == prices[(pd.Timestamp("2025-04-09"), 23)]
    assert row["p_d7"] == prices[(pd.Timestamp("2025-04-03"), 5)]
    day = p[p["local_date"] == pd.Timestamp("2025-04-10")]
    assert row["load_fc_day_max"] == day["load_forecast_mw"].max()
    assert row["hour"] == 5


def test_bridge_day_and_holiday_flags():
    dates = pd.Series(pd.to_datetime(["2024-05-09", "2024-05-10", "2024-05-13", "2023-10-02"]))
    flags = day_flags(dates)
    assert flags["is_holiday"].tolist() == [1, 0, 0, 0]  # Ascension 2024 is 9 May
    assert flags["is_bridge_day"].tolist() == [0, 1, 0, 1]  # Fri after it; Mon before 3 Oct


def test_asinh_scaler_round_trip_with_negative_prices():
    x = pd.DataFrame({"p": [-50.0, 0.0, 40.0, 80.0, 900.0]})
    s = AsinhScaler().fit(x)
    back = s.inverse(s.transform(x)["p"], "p")
    assert np.allclose(back, x["p"])
    assert s.transform(x)["p"].abs().max() < 10  # the 900 spike is compressed


@pytest.mark.parametrize("day", ["2025-04-12"])
def test_no_look_ahead_with_lear_and_lightgbm(day):
    """The scramble test from session 7, now with the real models."""
    p = make_panel(start="2025-01-01", end="2025-04-20")
    models = lambda: [LEAR(), LightGBMForecaster(SMALL_GBM), UsesEverything()]  # noqa: E731
    clean = walk_forward(p, models(), day, day, TZ)
    dirty = walk_forward(scramble_future(p, day), models(), day, day, TZ)
    cols = ["LEAR", "LightGBM", "uses_everything"]
    pd.testing.assert_frame_equal(clean[cols], dirty[cols])


def test_lear_recovers_a_simple_rule():
    """If each price is 0.9 x the same hour yesterday plus noise, LEAR should rely on D-1 prices."""
    p = make_panel(start="2025-01-01", end="2025-04-20", seed=1)
    rng = np.random.default_rng(1)
    days = sorted(p["local_date"].unique())
    prev = {h: 100.0 for h in range(24)}
    for d in days:  # build the series day by day so the rule really holds
        rows = p["local_date"] == d
        hours = p.loc[rows, "local_hour"].to_numpy()
        vals = [0.9 * prev[h] + 10 + rng.normal(0, 3) for h in hours]
        p.loc[rows, "price_eur_mwh"] = vals
        prev.update(dict(zip(hours, vals, strict=True)))
    m = LEAR().fit(p[p["local_date"] < pd.Timestamp("2025-04-01")])
    for h in (3, 12, 20):  # each hour's model puts its largest weight on its own D-1 hour
        model, _, _, _, cols = m.models[h]
        weights = pd.Series(model.coef_, index=cols).abs()
        assert weights.idxmax() == f"p_d1_h{h:02d}"


def test_dm_test_detects_a_clearly_better_forecast():
    rng = np.random.default_rng(0)
    days = pd.Series(np.repeat(pd.date_range("2025-01-01", periods=200), 24))
    e_bad = pd.Series(rng.normal(0, 20, len(days)))
    e_good = pd.Series(rng.normal(0, 10, len(days)))
    assert dm_test(e_bad, e_good, days)["p_value"] < 0.01  # good beats bad
    assert dm_test(e_good, e_bad, days)["p_value"] > 0.99  # and not the other way round
    same = dm_test(e_bad, e_bad + 1e-9 * rng.normal(size=len(days)), days)
    assert 0.0 <= same["p_value"] <= 1.0


def test_regime_labels():
    a = pd.Series(
        [-5.0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 130, 140, 150, 160, 170, 180, 500]
    )
    r = regime(a)
    assert r.iloc[0] == "negative" and r.iloc[-1] == "top 5%" and (r.iloc[1:-1] == "other").all()


def test_perturbation_only_at_prediction_and_never_from_nearby_days():
    from eupl.forecast.audit import PerturbedForecasts

    p = make_panel(start="2025-01-01", end="2025-04-20")
    idx = p.index
    local = idx.tz_convert(TZ)
    rev = pd.DataFrame({"wind_onshore_forecast_mw": 1000.0, "wind_offshore_forecast_mw": 0.0,
                        "solar_forecast_mw": 0.0, "local_date": local.tz_localize(None).normalize(),
                        "local_hour": local.hour}, index=idx)  # fmt: skip
    day = pd.Timestamp("2025-04-12")
    near = (rev["local_date"] - day).abs() <= pd.Timedelta(days=7)
    rev.loc[near, "wind_onshore_forecast_mw"] = 99999.0  # would be visible if a near day were used

    class Spy(UsesEverything):
        def predict(self, info, d):
            self.seen = info.loc[info["local_date"] == d, "wind_onshore_forecast_mw"].copy()
            return super().predict(info, d)

    spy = Spy()
    walk_forward(p, [PerturbedForecasts(spy, rev, seed=0)], day, day, TZ)
    clean = p.loc[spy.seen.index, "wind_onshore_forecast_mw"]
    assert np.allclose(spy.seen - clean, 1000.0)  # shifted by a far day's revision, not 99999
    assert not np.allclose(p["wind_onshore_forecast_mw"], 0)  # the panel itself is unchanged
