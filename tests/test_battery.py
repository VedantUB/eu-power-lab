import numpy as np
import pytest

from eupl.battery.optimizer import Battery, schedule, value

ETA = np.sqrt(0.9)


def test_simple_day_by_hand():
    # Charge 1 MW in hours 0-1 (2 MWh from the grid, 2*eta stored), discharge it all in 2-3.
    # Grid energy out = 2 * eta * eta = 1.8 MWh. Profit = 100 * 1.8 - 10 * 2 = 160.
    out = schedule([10, 10, 100, 100])
    assert out["profit"] == pytest.approx(160.0, abs=1e-6)
    assert np.allclose(out["charge"], [1, 1, 0, 0], atol=1e-6)
    assert out["discharge"].sum() == pytest.approx(1.8, abs=1e-6)
    assert out["soc"][-1] == pytest.approx(0.0, abs=1e-9)  # empty at the end


def test_negative_prices_earn_money_when_charging():
    # Charging at -50 earns 50 per MWh: 2 MWh -> +100; selling 1.8 MWh at 20 -> +36.
    assert schedule([-50, -50, 20, 20])["profit"] == pytest.approx(136.0, abs=1e-6)


def test_flat_prices_do_nothing():
    out = schedule([50.0] * 24)
    assert out["profit"] == pytest.approx(0.0, abs=1e-6)
    assert out["charge"].sum() == pytest.approx(0.0, abs=1e-6)


def test_one_cycle_limit():
    # Three cheap and three dear hours: still only one cycle (2 MWh into storage).
    out = schedule([10, 10, 10, 100, 100, 100])
    assert (ETA * out["charge"]).sum() == pytest.approx(2.0, abs=1e-6)
    assert out["discharge"].sum() == pytest.approx(2.0 * ETA, abs=1e-6)


def test_never_charges_and_discharges_in_the_same_hour():
    # At strongly negative prices a plain LP would charge and discharge at once to burn energy.
    out = schedule([-200, -200, -200, 50])
    assert not np.any((out["charge"] > 1e-6) & (out["discharge"] > 1e-6))


def test_value_of_a_schedule_at_other_prices_and_degradation_cost():
    out = schedule([10, 10, 100, 100])
    assert value([10, 10, 100, 100], out["charge"], out["discharge"]) == pytest.approx(
        160.0, abs=1e-6
    )
    # Same schedule, but the actual peak was only 50: 50 * 1.8 - 20 = 70.
    assert value([10, 10, 50, 50], out["charge"], out["discharge"]) == pytest.approx(70.0, abs=1e-6)
    # Degradation cost of 10 EUR per MWh discharged: 160 - 10 * 1.8 = 142.
    assert value(
        [10, 10, 100, 100], out["charge"], out["discharge"], cost_per_mwh=10
    ) == pytest.approx(142.0)


def test_cost_can_make_trading_unprofitable():
    # Spread too small to cover losses plus a 10 EUR/MWh cost: stay idle.
    assert schedule([50, 50, 58, 58], cost_per_mwh=10)["profit"] == pytest.approx(0.0, abs=1e-6)


def test_quarter_hour_steps_and_odd_day_lengths():
    # 15-minute steps: 8 cheap quarter-hours fill 2 MWh (1 MW x 0.25 h x 8), 8 dear ones empty it.
    out = schedule([10] * 8 + [100] * 8, step_h=0.25)
    assert out["profit"] == pytest.approx(160.0, abs=1e-6)
    assert len(schedule([10] * 11 + [100] * 12)["charge"]) == 23  # spring clock change
    with pytest.raises(ValueError):
        schedule([10, np.nan])


def test_bigger_battery_parameters():
    # Free charging: the storage limit binds, not power. 4 MWh stored (4 / eta from the grid at
    # 0 EUR), 4 * eta MWh sold at 100 -> 100 * 4 * eta = 379.47.
    out = schedule([0, 0, 0, 0, 100, 100, 100, 100], Battery(power_mw=2, energy_mwh=4))
    assert out["profit"] == pytest.approx(100 * 4 * ETA, abs=1e-6)


def _day(actual, forecast):
    import pandas as pd

    return pd.DataFrame({"actual": actual, "forecast": forecast, "local_hour": range(len(actual))})


def test_diagnosis_wrong_hours_vs_wrong_spread():
    from eupl.battery.backtest import diagnose_day

    # Same volume, but the forecast puts the peak one hour late: wrong hours.
    msg = diagnose_day(_day([10, 10, 100, 100, 20], [10, 10, 20, 100, 100]))
    assert msg.startswith("wrong hours") and "discharged at [3, 4] instead of [2, 3]" in msg
    # The forecast sees no spread worth trading, but there was one: wrong spread.
    msg = diagnose_day(_day([10, 10, 100, 100], [50, 50, 51, 51]))
    assert msg.startswith("wrong spread") and "traded 0.0 vs 1.8 MWh" in msg
    assert diagnose_day(_day([10, 10, 100, 100], [10, 10, 100, 100])) == "right hours and volume"
