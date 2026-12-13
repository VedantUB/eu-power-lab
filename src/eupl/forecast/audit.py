"""Information-set audit: when were the stored forecasts published, and does it matter.

1. Update times: share of delivery days whose stored File Library row was last written after
   12:00 local on D-1 (gate closure), per series and year.
2. Revision size: the gap between the day-ahead (18:00 D-1) and intraday (08:00 D) wind and
   solar forecasts, a proxy for how much a forecast changes when it is updated.
3. Sensitivity backtests: (a) LEAR and LightGBM without wind and solar inputs; (b) the full
   models, with the wind and solar forecasts of each test day perturbed at prediction time by a
   revision drawn from another day of the same month.

Run with ``uv run python -m eupl.forecast.audit``.
"""

from __future__ import annotations

import json
import logging
import os
import time

import numpy as np
import pandas as pd

from eupl.config import Config, load_config
from eupl.data.panel import _fms, fifteen_min, residual_load, to_hourly
from eupl.forecast.features import feature_names
from eupl.forecast.gbm import LightGBMForecaster
from eupl.forecast.lear import LEAR
from eupl.forecast.metrics import mae, rmae
from eupl.forecast.run_models import last_complete_day
from eupl.forecast.walkforward import walk_forward
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.forecast.audit")
WS = {"Wind Onshore": "wind_onshore_forecast_mw", "Wind Offshore": "wind_offshore_forecast_mw",
      "Solar": "solar_forecast_mw"}  # fmt: skip
WIND_SOLAR_FEATURES = [f for f in feature_names()
                       if f.startswith(("wind_on_", "wind_off_", "solar_", "resid_"))]  # fmt: skip


def update_times(cfg: Config) -> pd.DataFrame:
    """Share of delivery days whose stored row was last updated after gate closure."""
    tz, rows = cfg["market"]["timezone"], []
    for name in ["load_forecast", "wind_solar_forecast"]:
        r = _fms(cfg, name)
        r["series"] = r["ProductionType"] if "ProductionType" in r else "Load"
        t = pd.to_datetime(r["DateTime(UTC)"]).dt.tz_localize("UTC")
        upd = pd.to_datetime(r["UpdateTime(UTC)"]).dt.tz_localize("UTC")
        day = t.dt.tz_convert(tz).dt.tz_localize(None).dt.normalize()
        gate = (day - pd.Timedelta(hours=12)).dt.tz_localize(tz).dt.tz_convert("UTC")  # 12:00 D-1
        lead = (upd - gate).dt.total_seconds() / 3600
        d = pd.DataFrame({"series": r["series"], "day": day, "lead_h": lead})
        rows.append(d.groupby(["series", "day"])["lead_h"].max().reset_index())
    d = pd.concat(rows)
    d = d[d["day"] >= pd.Timestamp(cfg["period"]["start"])]
    d["year"] = d["day"].dt.year
    out = d.groupby(["series", "year"])["lead_h"].agg(
        days="size", share_after_gate_closure=lambda x: (x > 0).mean(),
        share_after_18h_D1=lambda x: (x > 6).mean(), median_hours_after_gate=lambda x: x.median(),
    ).reset_index()  # fmt: skip
    return out


def revisions(cfg: Config) -> pd.DataFrame:
    """Hourly intraday minus day-ahead forecast per wind/solar series (MW), by local date/hour."""
    raw = _fms(cfg, "wind_solar_forecast")
    da = to_hourly(fifteen_min(raw, "DayAheadGenerationForecast[MW]", by="ProductionType"), 4)
    intra = to_hourly(fifteen_min(raw, "IntradayGenerationForecast[MW]", by="ProductionType"), 4)
    rev = (intra - da)[list(WS)].rename(columns=WS)
    local = rev.index.tz_convert(cfg["market"]["timezone"])
    rev["local_date"] = local.tz_localize(None).normalize()
    rev["local_hour"] = local.hour
    return rev.dropna()


class PerturbedForecasts:
    """Wrap a model: at prediction time only, add another day's forecast revision to day D.

    The model is trained on the stored forecasts; at prediction its wind and solar inputs for
    day D get the hourly (intraday - day-ahead) revision of a random other day in the same
    calendar month, and residual load is recomputed. This mimics being fed an older forecast
    than the one the model was trained on.
    """

    def __init__(self, model, rev: pd.DataFrame, seed: int = 0):
        self.model, self.rev, self.name = model, rev, f"{model.name}_perturbed"
        self.rng = np.random.default_rng(seed)
        self.by_month = {m: g for m, g in rev.groupby(rev["local_date"].dt.month)}

    def fit(self, history: pd.DataFrame):
        """Train the wrapped model on the unperturbed history."""
        self.model.fit(history)
        return self

    def predict(self, info: pd.DataFrame, day: pd.Timestamp) -> pd.Series:
        """Forecast day D from perturbed wind and solar inputs."""
        day = pd.Timestamp(day)
        pool = self.by_month[day.month]
        dates = pool["local_date"].unique()
        # Never day D itself or its neighbours: their revision would carry real information
        # about D's weather. Any day at least a week away is just noise of a realistic size.
        dates = dates[np.abs((dates - day).days) > 7]
        donor = self.rng.choice(dates)
        noise = pool[pool["local_date"] == donor].groupby("local_hour")[list(WS.values())].mean()
        info = info.copy()
        rows = info["local_date"] == day
        hours = info.loc[rows, "local_hour"]
        for col in WS.values():
            add = noise[col].reindex(hours).fillna(0.0).to_numpy()
            info.loc[rows, col] = (info.loc[rows, col] + add).clip(lower=0)  # output >= 0
        info.loc[rows, "residual_load_forecast_mw"] = residual_load(info.loc[rows])
        return self.model.predict(info, day).rename(self.name)


def main() -> int:
    """Run the audit and write reports/tables/audit_*.csv."""
    cfg = load_config()
    setup_logging(cfg.path("logs"), "audit")
    tz, test_start = cfg["market"]["timezone"], cfg["period"]["test_start"]
    tables = cfg.path("reports") / "tables"
    t0 = time.perf_counter()

    upd = update_times(cfg)
    upd.to_csv(tables / "audit_update_times.csv", index=False)
    log.info("update times:\n%s", upd.round(3).to_string(index=False))

    rev = revisions(cfg)
    size = pd.DataFrame({"MAE_of_revision_MW": rev[list(WS.values())].abs().mean(),
                         "std_of_revision_MW": rev[list(WS.values())].std()})  # fmt: skip
    size.to_csv(tables / "audit_revision_size.csv")
    log.info("revision size (intraday 08:00 D minus day-ahead 18:00 D-1):\n%s", size.round(0))

    panel = pd.read_parquet(cfg.path("processed") / "panel_hourly.parquet")
    test_end = last_complete_day(panel)
    params = json.loads((tables / "models_lightgbm_params.json").read_text())
    # Half the cores: the full-speed run made the laptop unusable. Results are unaffected
    # (same trees); only the run time changes.
    params["num_threads"] = max(1, (os.cpu_count() or 2) // 2)
    no_ws = [f for f in feature_names() if f not in WIND_SOLAR_FEATURES]
    models = [
        LEAR(features=no_ws, name="LEAR_no_wind_solar"),
        LightGBMForecaster(params, features=no_ws, name="LightGBM_no_wind_solar"),
        PerturbedForecasts(LEAR(), rev, seed=1),
        PerturbedForecasts(LightGBMForecaster(params), rev, seed=2),
    ]
    out_dir = cfg.path("processed") / "forecasts"
    # Resumable: each variant is saved as soon as it finishes; a rerun skips finished ones.
    parts = []
    for model in models:
        path = out_dir / f"{model.name}.parquet"
        if path.exists():
            log.info("%s: already done, loaded %s", model.name, path.name)
            parts.append(pd.read_parquet(path)["forecast"].rename(model.name))
            continue
        t1 = time.perf_counter()
        one = walk_forward(panel, [model], test_start, test_end, tz)
        one[["actual", model.name]].rename(columns={model.name: "forecast"}).to_parquet(path)
        log.info("%s: done in %.1f min", model.name, (time.perf_counter() - t1) / 60)
        parts.append(one[model.name])
    fc = pd.concat(parts, axis=1)
    fc["actual"] = panel["price_eur_mwh"].reindex(fc.index)
    base = {m: pd.read_parquet(out_dir / f"{m}.parquet")["forecast"]
            for m in ["naive_D-1", "naive_D-7", "LEAR", "LightGBM"]}  # fmt: skip
    for m in base:
        fc[m] = base[m].reindex(fc.index)
    rows = []
    for m in ["naive_D-1", "LEAR", "LightGBM", *[x.name for x in models]]:
        rows.append({"model": m, "MAE": mae(fc["actual"], fc[m]),
                     "rMAE": rmae(fc["actual"], fc[m], fc["naive_D-7"])})  # fmt: skip
    res = pd.DataFrame(rows)
    res.to_csv(tables / "audit_sensitivity.csv", index=False)
    log.info("sensitivity (same %d hours):\n%s", len(fc), res.round(3).to_string(index=False))
    log.info("end: %.1f s; features without wind/solar: %d of %d", time.perf_counter() - t0,
             len(no_ws), len(feature_names()))  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
