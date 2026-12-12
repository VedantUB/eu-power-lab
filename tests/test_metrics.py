import math

import numpy as np
import pandas as pd
import pytest

from eupl.forecast.metrics import mae, rmae, rmse, smape, summary

Y = [10.0, 20.0, 30.0, 40.0]
F = [12.0, 18.0, 33.0, 36.0]  # errors: +2, -2, +3, -4


def test_mae_by_hand():
    assert mae(Y, F) == pytest.approx((2 + 2 + 3 + 4) / 4)  # 2.75


def test_rmse_by_hand():
    assert rmse(Y, F) == pytest.approx(math.sqrt((4 + 4 + 9 + 16) / 4))  # sqrt(8.25)


def test_smape_by_hand():
    # |e| / ((|y| + |f|) / 2) per hour: 2/11, 2/19, 3/31.5, 4/38
    expected = 100 * (2 / 11 + 2 / 19 + 3 / 31.5 + 4 / 38) / 4
    assert smape(Y, F) == pytest.approx(expected)


def test_smape_negative_prices_and_zero():
    # y=-10, f=10: |e|=20, denom=(10+10)/2=10 -> 200 %, the maximum; y=f=0 -> 0 (not NaN)
    assert smape([-10.0, 0.0], [10.0, 0.0]) == pytest.approx((200 + 0) / 2)
    assert 0 <= smape([-50.0, 5.0], [40.0, -3.0]) <= 200


def test_smape_min_abs_drops_near_zero_hours():
    y, f = [1.0, 100.0], [5.0, 110.0]  # the 1 EUR/MWh hour alone gives 4/3 = 133 %
    assert smape(y, f) > 60
    assert smape(y, f, min_abs=10) == pytest.approx(100 * 10 / 105)


def test_rmae_by_hand_and_nan_alignment():
    naive = [15.0, 15.0, 35.0, 35.0]  # errors 5, 5, 5, 5 -> MAE 5
    assert rmae(Y, F, naive) == pytest.approx(2.75 / 5)
    # a NaN in any series drops that hour from all three
    assert rmae([*Y, 1.0], [*F, np.nan], [*naive, 99.0]) == pytest.approx(2.75 / 5)


def test_metrics_ignore_nan_hours():
    assert mae([1.0, np.nan, 3.0], [2.0, 5.0, np.nan]) == pytest.approx(1.0)


def test_summary_groups_and_rmae_of_naive_is_one():
    df = pd.DataFrame({"actual": Y, "a": F, "naive": [15.0, 15.0, 35.0, 35.0], "g": [0, 0, 1, 1]})
    out = summary(df, ["a", "naive"], naive="naive", by="g")
    assert set(out["group"]) == {0, 1}
    assert (out.loc[out["model"] == "naive", "rMAE"] == 1.0).all()
    assert out.loc[(out["group"] == 0) & (out["model"] == "a"), "MAE"].iloc[0] == pytest.approx(2.0)
