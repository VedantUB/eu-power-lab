"""Battery backtest: schedule on forecast prices, value at actual prices (concepts.md > battery)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from eupl.battery.optimizer import Battery, schedule, value

DEFAULT_BATTERY = Battery()


def run_days(df: pd.DataFrame, battery: Battery = DEFAULT_BATTERY, cost: float = 0.0,
             step_h: float = 1.0) -> pd.DataFrame:  # fmt: skip
    """Schedule each local day on ``forecast`` and value it at ``actual``.

    ``df`` has ``actual``, ``forecast`` and ``local_date`` columns, in time order. Days with a
    missing actual or forecast are skipped. Returns one row per day with the realised profit,
    the planned profit (at the forecast prices), the perfect-foresight profit and the hours
    the strategy and perfect foresight charged and discharged.
    """
    rows = []
    for day, g in df.sort_index().groupby("local_date"):
        if g[["actual", "forecast"]].isna().any().any():
            continue
        plan = schedule(g["forecast"], battery, step_h, cost)
        best = schedule(g["actual"], battery, step_h, cost)
        rows.append({
            "local_date": day,
            "steps": len(g),
            "profit": value(g["actual"], plan["charge"], plan["discharge"], step_h, cost),
            "planned_profit": plan["profit"],
            "pf_profit": best["profit"],
            "charge_steps": tuple(np.flatnonzero(plan["charge"] > 1e-6)),
            "discharge_steps": tuple(np.flatnonzero(plan["discharge"] > 1e-6)),
            "pf_charge_steps": tuple(np.flatnonzero(best["charge"] > 1e-6)),
            "pf_discharge_steps": tuple(np.flatnonzero(best["discharge"] > 1e-6)),
            "forecast_spread": g["forecast"].max() - g["forecast"].min(),
            "actual_spread": g["actual"].max() - g["actual"].min(),
        })  # fmt: skip
    return pd.DataFrame(rows)


def capture(days: pd.DataFrame) -> float:
    """Capture rate: total realised profit / total perfect-foresight profit (on the same days)."""
    return float(days["profit"].sum() / days["pf_profit"].sum())


def diagnose_day(day: pd.DataFrame, battery: Battery = DEFAULT_BATTERY) -> str:
    """Explain a bad day: wrong spread (traded volume) or wrong hours (timing).

    Compares the strategy's schedule (from ``forecast``) with perfect foresight (from
    ``actual``). If the discharged volume differs by more than 10 %, the forecast misjudged the
    price difference (the spread) and traded too much, too little or not at all: "wrong
    spread". Otherwise the volume was right and the money was lost by charging or discharging
    in the wrong hours: "wrong hours", listing them.
    """
    day = day.sort_index()
    plan, best = schedule(day["forecast"], battery), schedule(day["actual"], battery)
    hours = day["local_hour"].to_numpy()
    vol, pf_vol = plan["discharge"].sum(), best["discharge"].sum()
    if pf_vol > 0 and abs(vol / pf_vol - 1) > 0.10:
        f_spread, a_spread = np.ptp(day["forecast"]), np.ptp(day["actual"])
        return (f"wrong spread: traded {vol:.1f} vs {pf_vol:.1f} MWh (forecast spread "
                f"{f_spread:.0f} vs actual {a_spread:.0f} EUR/MWh)")  # fmt: skip
    parts = []
    for name, key in [("charged", "charge"), ("discharged", "discharge")]:
        got = sorted(int(h) for h in hours[plan[key] > 1e-6])
        want = sorted(int(h) for h in hours[best[key] > 1e-6])
        if got != want:
            parts.append(f"{name} at {got} instead of {want}")
    return "wrong hours: " + "; ".join(parts) if parts else "right hours and volume"
