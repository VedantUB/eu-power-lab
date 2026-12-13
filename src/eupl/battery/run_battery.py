"""Battery backtest for every forecast strategy; writes reports/tables/battery_*.csv and charts.

Run with ``make battery`` (``uv run python -m eupl.battery.run_battery``).
"""

from __future__ import annotations

import logging
import time

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from eupl.battery.backtest import capture, diagnose_day, run_days
from eupl.battery.optimizer import Battery, schedule
from eupl.config import load_config
from eupl.data.panel import _fms, sdac_prices
from eupl.eda import CATEGORICAL, MUTED, SEASONS, save, style
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.battery.run_battery")
STRATEGIES = {"perfect_foresight": None, "naive_D-1": "naive_D-1", "LEAR": "LEAR",
              "LightGBM": "LightGBM", "LEAR+LightGBM": "LEAR_plus_LightGBM"}  # fmt: skip
COSTS = [0.0, 5.0, 10.0]  # EUR per MWh discharged (simple degradation cost)


def load(cfg, name: str | None) -> pd.DataFrame:
    """Forecast file of a strategy; perfect foresight uses the actual price as its forecast."""
    base = pd.read_parquet(cfg.path("processed") / "forecasts" / "LightGBM.parquet")
    if name is None:
        return base.assign(forecast=base["actual"])
    return pd.read_parquet(cfg.path("processed") / "forecasts" / f"{name}.parquet")


def quarter_hour_upside(cfg, tz: str, cost: float = 0.0) -> pd.DataFrame:
    """Perfect-foresight profit on 15-minute vs hourly prices, per day since 2025-10-01."""
    q = sdac_prices(_fms(cfg, "prices"))
    q = q[q["minutes"] == 15]["price_eur_mwh"]
    local = q.index.tz_convert(tz)
    frame = pd.DataFrame({"p": q.to_numpy(), "local_date": local.tz_localize(None).normalize(),
                          "hour": q.index.floor("h")}, index=q.index)  # fmt: skip
    rows = []
    for day, g in frame.groupby("local_date"):
        if len(g) % 4 or len(g) < 92:  # incomplete day (e.g. 2026-11-21 has no SDAC price)
            continue
        hourly = g.groupby("hour")["p"].mean()
        rows.append({"local_date": day,
                     "pf_quarter_hour": schedule(g["p"], step_h=0.25, cost_per_mwh=cost)["profit"],
                     "pf_hourly": schedule(hourly, cost_per_mwh=cost)["profit"]})  # fmt: skip
    return pd.DataFrame(rows)


def main() -> int:
    """Run all strategies and write tables and charts."""
    cfg = load_config()
    setup_logging(cfg.path("logs"), "battery")
    tz = cfg["market"]["timezone"]
    tables, figs = cfg.path("reports") / "tables", cfg.path("reports") / "figures"
    t0 = time.perf_counter()
    bat = Battery()
    log.info("start: battery %s, strategies %s, costs %s", bat, list(STRATEGIES), COSTS)

    results = {}
    for cost in COSTS:
        for s, f in STRATEGIES.items():
            d = run_days(load(cfg, f), bat, cost)
            d["strategy"], d["cost"] = s, cost
            results[(s, cost)] = d
    days = pd.concat(results.values(), ignore_index=True)
    days.drop(columns=[c for c in days if c.endswith("_steps")]).to_parquet(
        cfg.path("processed") / "battery_daily.parquet")  # fmt: skip

    base = days[days["cost"] == 0].copy()
    base["year"] = base["local_date"].dt.year
    base["season"] = base["local_date"].dt.month.map(SEASONS)
    base["month"] = base["local_date"].dt.to_period("M").astype(str)
    n_years = base["local_date"].nunique() / 365.25 / 1  # strategies share the same days

    def table(by):
        groups = [("all", base)] if by is None else list(base.groupby(by))
        out = []
        for key, g in groups:
            for s, gs in g.groupby("strategy", sort=False):
                out.append({"group": key, "strategy": s, "days": len(gs),
                            "profit_eur": gs["profit"].sum(),
                            "pf_profit_eur": gs["pf_profit"].sum(),
                            "capture_rate": capture(gs),
                            "days_losing_money": int((gs["profit"] < 0).sum())})  # fmt: skip
        return pd.DataFrame(out)

    overall = table(None)
    overall["eur_per_mw_per_year"] = overall["profit_eur"] / n_years / bat.power_mw
    overall.to_csv(tables / "battery_overall.csv", index=False)
    for name, by in [("by_year", "year"), ("by_season", "season"), ("by_month", "month")]:
        table(by).to_csv(tables / f"battery_{name}.csv", index=False)

    sens = pd.DataFrame([{"strategy": s, "cost_eur_per_mwh": c, "capture_rate": capture(d),
                          "profit_eur": d["profit"].sum(), "pf_profit_eur": d["pf_profit"].sum()}
                         for (s, c), d in results.items()])  # fmt: skip
    sens.to_csv(tables / "battery_cost_sensitivity.csv", index=False)

    daily_cap = base[base["pf_profit"] > 1].assign(cap=lambda x: x["profit"] / x["pf_profit"])
    dist = daily_cap.groupby("strategy", sort=False)["cap"].describe(
        percentiles=[0.05, 0.25, 0.5, 0.75, 0.95])  # fmt: skip
    dist.to_csv(tables / "battery_daily_capture_distribution.csv")

    models = ["naive_D-1", "LEAR", "LightGBM", "LEAR+LightGBM"]
    best = (
        overall[overall["strategy"].isin(models)].sort_values("capture_rate").iloc[-1]["strategy"]
    )
    worst = results[(best, 0.0)].assign(shortfall=lambda x: x["pf_profit"] - x["profit"])
    worst = worst.nlargest(5, "shortfall")
    fc_best = load(cfg, STRATEGIES[best])
    worst["diagnosis"] = [diagnose_day(fc_best[fc_best["local_date"] == d], bat)
                          for d in worst["local_date"]]  # fmt: skip
    worst[
        [
            "local_date",
            "profit",
            "planned_profit",
            "pf_profit",
            "shortfall",
            "forecast_spread",
            "actual_spread",
            "diagnosis",
        ]
    ].to_csv(tables / "battery_worst_days.csv", index=False)

    qh = quarter_hour_upside(cfg, tz)
    qh_summary = pd.DataFrame([{"days": len(qh), "from": qh["local_date"].min().date(),
                                "to": qh["local_date"].max().date(),
                                "pf_hourly_eur": qh["pf_hourly"].sum(),
                                "pf_quarter_hour_eur": qh["pf_quarter_hour"].sum(),
                                "uplift_pct": 100 * (qh["pf_quarter_hour"].sum()
                                                     / qh["pf_hourly"].sum() - 1)}])  # fmt: skip
    qh_summary.to_csv(tables / "battery_quarter_hour_upside.csv", index=False)

    # Charts: cumulative profit, capture by month, an example day.
    fig, ax = plt.subplots(figsize=(10, 3.8))
    for i, s in enumerate(STRATEGIES):
        d = base[base["strategy"] == s].sort_values("local_date")
        ax.plot(d["local_date"], d["profit"].cumsum() / 1000, color=CATEGORICAL[i], linewidth=2,
                label=s)  # fmt: skip
    style(ax, "Cumulative battery profit, 1 MW / 2 MWh, one cycle per day", "thousand EUR")
    ax.legend(frameon=False, fontsize=8)
    save(fig, figs, "05_cumulative_profit")

    bm = table("month")
    piv = bm.pivot(index="group", columns="strategy", values="capture_rate")[models]
    fig, ax = plt.subplots(figsize=(11, 3.8))
    for i, s in enumerate(models, start=1):
        ax.plot(range(len(piv)), piv[s], color=CATEGORICAL[i], linewidth=2, marker="o",
                markersize=3, label=s)  # fmt: skip
    ax.set_xticks(range(0, len(piv), 2), piv.index[::2], rotation=45, fontsize=7)
    ax.axhline(1, color=MUTED, linewidth=0.8)
    style(ax, "Capture rate by month (realised / perfect-foresight profit)", "capture rate")
    ax.set_ylim(0, 1.05)
    ax.legend(frameon=False, fontsize=8, ncol=4)  # noqa: E702
    save(fig, figs, "05_capture_by_month")

    ex = pd.Timestamp("2025-07-09")
    fc = load(cfg, STRATEGIES[best])
    g = fc[fc["local_date"] == ex].sort_index()
    plan = schedule(g["forecast"], bat)
    hours = g.index.tz_convert(tz).hour
    fig, axes = plt.subplots(
        2, 1, figsize=(9, 5.5), sharex=True, gridspec_kw={"height_ratios": [2, 1]}
    )
    axes[0].plot(hours, g["actual"], color="#191919", linewidth=2, label="actual price")
    axes[0].plot(hours, g["forecast"], color=CATEGORICAL[3], linewidth=2, label=f"{best} forecast")
    style(axes[0], f"Example day {ex:%Y-%m-%d}: prices and the schedule from the {best} forecast",
          "EUR/MWh")  # fmt: skip
    axes[0].legend(frameon=False, fontsize=8)
    axes[1].bar(hours, plan["discharge"] - plan["charge"], color=np.where(
        plan["discharge"] > 0, CATEGORICAL[1], CATEGORICAL[0]), width=0.8)  # fmt: skip
    style(axes[1], "battery power (+ discharge / - charge)", "MW", "local hour")
    axes[1].axhline(0, color=MUTED, linewidth=0.8)
    fig.tight_layout()
    save(fig, figs, "05_example_day")

    log.info("overall:\n%s", overall.round(3).to_string(index=False))
    log.info("cost sensitivity:\n%s", sens.round(3).to_string(index=False))
    log.info(
        "worst days (%s):\n%s",
        best,
        worst[["local_date", "shortfall", "diagnosis"]].to_string(index=False),
    )
    log.info("15-minute upside:\n%s", qh_summary.round(2).to_string(index=False))
    log.info("end: %.1f s", time.perf_counter() - t0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
