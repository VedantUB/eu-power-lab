"""Backtest naive D-1, naive D-7, LEAR, LightGBM and their average on the same days.

Writes comparison tables to reports/tables/models_*.csv, charts to reports/figures/04_*.png
and every model's forecasts to data/processed/forecasts/. Run with ``make backtest``.
"""

from __future__ import annotations

import json
import logging
import time

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from eupl.config import load_config
from eupl.eda import CATEGORICAL, MUTED, add_day_info, save, style
from eupl.forecast.baselines import NaiveLag
from eupl.forecast.evaluate import dm_matrix, regime
from eupl.forecast.features import build_features
from eupl.forecast.gbm import LightGBMForecaster, tune
from eupl.forecast.lear import LEAR
from eupl.forecast.metrics import summary
from eupl.forecast.walkforward import walk_forward
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.forecast.run_models")
MODELS = ["naive_D-1", "naive_D-7", "LEAR", "LightGBM", "LEAR+LightGBM"]
VALID_START = "2024-10-01"  # LightGBM tuning: train before this, validate until the test start


def last_complete_day(panel: pd.DataFrame) -> pd.Timestamp:
    """Return the last delivery day with a price and a residual-load forecast in every hour."""
    ok = panel.groupby("local_date")[["price_eur_mwh", "residual_load_forecast_mw"]].apply(
        lambda g: g.notna().all().all())  # fmt: skip
    return ok[ok].index.max()


def main() -> int:
    """Tune LightGBM, run the walk-forward for all models and write every output."""
    cfg = load_config()
    setup_logging(cfg.path("logs"), "models")
    tz, test_start = cfg["market"]["timezone"], cfg["period"]["test_start"]
    t0 = time.perf_counter()
    panel = pd.read_parquet(cfg.path("processed") / "panel_hourly.parquet")
    test_end = last_complete_day(panel)
    tables, figs = cfg.path("reports") / "tables", cfg.path("reports") / "figures"
    log.info("start: test %s to %s", test_start, test_end.date())

    # 1. Tune LightGBM on data before the test period only, then freeze the parameters.
    pre_test = panel[panel["local_date"] < pd.Timestamp(test_start)]
    tuned = tune(build_features(pre_test), VALID_START, test_start)
    tuned["table"].to_csv(tables / "models_lightgbm_tuning.csv", index=False)
    (tables / "models_lightgbm_params.json").write_text(json.dumps(tuned["params"], indent=2))

    # 2. Walk-forward for all models on the same days.
    lear, gbm = LEAR(), LightGBMForecaster(tuned["params"])
    fc = walk_forward(panel, [NaiveLag(1), NaiveLag(7), lear, gbm], test_start, test_end, tz)
    fc["LEAR+LightGBM"] = fc[["LEAR", "LightGBM"]].mean(axis=1)
    fc = add_day_info(fc)
    fc["regime"] = regime(fc["actual"])

    out_dir = cfg.path("processed") / "forecasts"
    out_dir.mkdir(parents=True, exist_ok=True)
    for m in MODELS:
        fc[["actual", m, "local_date", "local_hour"]].rename(columns={m: "forecast"}).to_parquet(
            out_dir / f"{m.replace('+', '_plus_')}.parquet")  # fmt: skip

    # 3. Comparison tables.
    for name, by in [("overall", None), ("by_year", "year"), ("by_season", "season"),
                     ("by_hour", "local_hour"), ("by_regime", "regime"),
                     ("by_day_type", "day_type")]:  # fmt: skip
        out = summary(fc, MODELS, naive="naive_D-7", by=by)
        out.to_csv(tables / f"models_{name}.csv", index=False)
        log.info("models %s:\n%s", name, out.round(3).to_string(index=False))
    dm_matrix(fc, MODELS).to_csv(tables / "models_dm_pvalues.csv")
    lear.nonzero_share().rename("share_of_fits_nonzero").to_csv(tables / "models_lear_nonzero.csv")
    shap = pd.concat(gbm.shap)
    inputs = pd.concat(gbm.inputs)
    shap.abs().mean().sort_values(ascending=False).rename("mean_abs_shap").to_csv(
        tables / "models_lightgbm_shap.csv")  # fmt: skip

    # 4. Charts.
    by_hour = summary(fc, MODELS, naive="naive_D-7", by="local_hour").pivot(
        index="group", columns="model", values="MAE")[MODELS]  # fmt: skip
    fig, ax = plt.subplots(figsize=(9, 3.8))
    for i, m in enumerate(MODELS):
        ax.plot(by_hour.index, by_hour[m], color=CATEGORICAL[i], linewidth=2, marker="o",
                markersize=3, label=m)  # fmt: skip
    title = f"MAE by local hour, all models (test {test_start} to {test_end:%Y-%m-%d})"
    style(ax, title, "EUR/MWh", "local hour")
    ax.set_xticks(range(0, 24, 3))
    ax.set_ylim(0, None)
    ax.legend(frameon=False, fontsize=8, ncol=3)  # noqa: E702
    save(fig, figs, "04_mae_by_hour")

    weeks = {"winter": "2026-02-02", "summer": "2025-07-07"}  # Monday to Sunday
    fig, axes = plt.subplots(2, 1, figsize=(12, 6.5))
    for ax, (season, start) in zip(axes, weeks.items(), strict=True):
        s = pd.Timestamp(start)
        w = fc[(fc["local_date"] >= s) & (fc["local_date"] < s + pd.Timedelta(days=7))]
        x = w.index.tz_convert(tz)
        ax.plot(x, w["actual"], color="#191919", linewidth=2, label="actual")
        for i, m in [(0, "naive_D-1"), (2, "LEAR"), (3, "LightGBM")]:
            ax.plot(x, w[m], color=CATEGORICAL[i], linewidth=1.3, label=m)
        ax.axhline(0, color=MUTED, linewidth=0.6)
        style(ax, f"Actual vs forecast, {season} week from {start} (local time)", "EUR/MWh")
        ax.legend(frameon=False, fontsize=8, ncol=4)
    fig.tight_layout()
    save(fig, figs, "04_example_weeks")

    top = shap.abs().mean().sort_values(ascending=False).head(15).index[::-1]
    fig, axes = plt.subplots(1, 2, figsize=(13, 5), gridspec_kw={"width_ratios": [1, 1.5]})
    axes[0].barh(top, shap[top].abs().mean(), color="#257de0")
    style(axes[0], "LightGBM: mean |SHAP| (top 15)", None, "EUR/MWh")
    rng = np.random.default_rng(0)
    sample = rng.choice(len(shap), size=min(4000, len(shap)), replace=False)
    for i, feat in enumerate(top):
        vals = inputs[feat].to_numpy()[sample].astype(float)
        rank = pd.Series(vals).rank(pct=True).to_numpy()  # colour = feature value percentile
        axes[1].scatter(shap[feat].to_numpy()[sample], i + rng.uniform(-0.3, 0.3, len(sample)), s=3,
                        c=rank, cmap="coolwarm", alpha=0.5, linewidths=0)  # fmt: skip
    axes[1].set_yticks(range(len(top)), top)
    axes[1].axvline(0, color=MUTED, linewidth=0.8)  # noqa: E702
    style(axes[1], "SHAP value per forecast (colour: feature value, blue low, red high)", None,
          "effect on forecast (EUR/MWh)")  # fmt: skip
    fig.tight_layout()
    save(fig, figs, "04_shap_summary")

    log.info("end: %.1f s, %d forecast hours, %d LEAR fits", time.perf_counter() - t0, len(fc),
             lear.n_fits)  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
