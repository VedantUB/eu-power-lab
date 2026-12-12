"""Backtest the naive baselines; write results to reports/tables and the chart to reports/figures.

Run with ``make backtest`` (``uv run python -m eupl.forecast.run_baselines``).
"""

from __future__ import annotations

import logging
import time

import matplotlib

matplotlib.use("Agg")  # no screen needed: the script only writes files
import matplotlib.pyplot as plt
import pandas as pd

from eupl.config import load_config
from eupl.eda import CATEGORICAL, add_day_info, save, style
from eupl.forecast.baselines import NaiveLag
from eupl.forecast.metrics import summary
from eupl.forecast.walkforward import walk_forward
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.forecast.run_baselines")
MODELS = ["naive_D-1", "naive_D-7"]


def main() -> int:
    """Run the walk-forward backtest for both baselines and write all outputs."""
    cfg = load_config()
    setup_logging(cfg.path("logs"), "backtest")
    tz = cfg["market"]["timezone"]
    t0 = time.perf_counter()
    panel = pd.read_parquet(cfg.path("processed") / "panel_hourly.parquet")
    test_start = cfg["period"]["test_start"]
    log.info("start: models=%s test_start=%s refit_days=7", MODELS, test_start)
    fc = walk_forward(panel, [NaiveLag(1), NaiveLag(7)], test_start, cfg["period"]["end"], tz)
    fc = add_day_info(fc.assign(local_date=fc["local_date"]))  # adds year, season, day_type
    fc.to_parquet(cfg.path("processed") / "forecasts_baselines.parquet")

    tables = cfg.path("reports") / "tables"
    for name, by in [("overall", None), ("by_year", "year"), ("by_hour", "local_hour"),
                     ("by_season", "season"), ("by_day_type", "day_type")]:  # fmt: skip
        out = summary(fc, MODELS, naive="naive_D-7", by=by)
        out.to_csv(tables / f"baselines_{name}.csv", index=False)
        log.info("baselines %s:\n%s", name, out.round(3).to_string(index=False))

    by_hour = summary(fc, MODELS, naive="naive_D-7", by="local_hour").pivot(
        index="group", columns="model", values="MAE")  # fmt: skip
    fig, ax = plt.subplots(figsize=(8, 3.4))
    for i, m in enumerate(MODELS):
        ax.plot(by_hour.index, by_hour[m], color=CATEGORICAL[i], linewidth=2, marker="o",
                markersize=3, label=m.replace("naive_", "same hour, "))  # fmt: skip
    style(ax, f"Naive baselines: MAE by local hour, test period from {test_start}", "EUR/MWh",
          "local hour")  # fmt: skip
    ax.set_xticks(range(0, 24, 3))
    ax.set_ylim(0, None)
    ax.legend(frameon=False, fontsize=8)
    save(fig, cfg.path("reports") / "figures", "03_baselines_mae_by_hour")
    log.info("end: %.1f s, %d forecast hours", time.perf_counter() - t0, len(fc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
