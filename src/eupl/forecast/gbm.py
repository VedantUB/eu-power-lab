"""LightGBM: one global gradient-boosted tree model for all hours (hour is a feature).

Hyperparameters are tuned once on a validation block before the test period and then frozen
(``tune``). Theory in notes/concepts.md (models > LightGBM, SHAP).
"""

from __future__ import annotations

import itertools
import logging

import lightgbm as lgb
import numpy as np
import pandas as pd

from eupl.forecast.features import build_features, feature_names, for_day

log = logging.getLogger("eupl.forecast.gbm")
BASE_PARAMS = {
    "objective": "l1",  # trained on absolute error, the primary metric (robust to spikes)
    "min_data_in_leaf": 50,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "seed": 42,
    "num_threads": 6,  # 6 of 8 cores: all 8 made the laptop unusable during long runs
    "verbose": -1,
}


def tune(features: pd.DataFrame, train_end: str, valid_end: str, grid: dict | None = None) -> dict:
    """Pick num_leaves, learning_rate and the number of trees on a time-ordered validation block.

    Train on days before ``train_end``, validate on ``train_end`` <= day < ``valid_end``,
    with early stopping on validation MAE. Returns the frozen parameters and a results table.
    """
    grid = grid or {"num_leaves": [15, 31, 63], "learning_rate": [0.03, 0.1]}
    f = features.dropna(subset=["price_eur_mwh"])
    tr = f[f["local_date"] < pd.Timestamp(train_end)]
    va = f[
        (f["local_date"] >= pd.Timestamp(train_end)) & (f["local_date"] < pd.Timestamp(valid_end))
    ]
    dtr = lgb.Dataset(tr[feature_names()], tr["price_eur_mwh"])
    dva = lgb.Dataset(va[feature_names()], va["price_eur_mwh"], reference=dtr)
    rows = []
    for leaves, lr in itertools.product(grid["num_leaves"], grid["learning_rate"]):
        params = {**BASE_PARAMS, "num_leaves": leaves, "learning_rate": lr, "metric": "l1"}
        booster = lgb.train(params, dtr, num_boost_round=6000, valid_sets=[dva],
                            callbacks=[lgb.early_stopping(100, verbose=False)])  # fmt: skip
        score = booster.best_score["valid_0"]["l1"]
        rows.append({"num_leaves": leaves, "learning_rate": lr,
                     "n_trees": booster.best_iteration, "valid_MAE": score})  # fmt: skip
    table = pd.DataFrame(rows).sort_values("valid_MAE")
    best = table.iloc[0]
    frozen = {**BASE_PARAMS, "num_leaves": int(best["num_leaves"]),
              "learning_rate": float(best["learning_rate"]),
              "n_trees": int(best["n_trees"])}  # fmt: skip
    log.info("LightGBM tuning (train < %s, valid to %s):\n%s\nfrozen: %s", train_end, valid_end,
             table.to_string(index=False), frozen)  # fmt: skip
    return {"params": frozen, "table": table}


class LightGBMForecaster:
    """One global LightGBM model; refitted in the walk-forward with frozen hyperparameters.

    At each prediction the SHAP values of that day's forecasts (LightGBM's built-in TreeSHAP,
    ``pred_contrib=True``) are stored, so the importance plot explains the forecasts that were
    actually made, by the model that made them.
    """

    def __init__(self, params: dict, features: list[str] | None = None, name: str = "LightGBM"):
        self.features = features or feature_names()
        self.name = name
        self.params = {k: v for k, v in params.items() if k != "n_trees"}
        self.n_trees = params["n_trees"]
        self.shap: list[pd.DataFrame] = []
        self.inputs: list[pd.DataFrame] = []

    def fit(self, history: pd.DataFrame) -> LightGBMForecaster:
        """Train on all rows of ``history`` with a known price, using the frozen parameters."""
        f = build_features(history).dropna(subset=["price_eur_mwh"])
        self.booster = lgb.train(self.params, lgb.Dataset(f[self.features], f["price_eur_mwh"]),
                                 num_boost_round=self.n_trees)  # fmt: skip
        return self

    def predict(self, info: pd.DataFrame, day: pd.Timestamp) -> pd.Series:
        """Forecast the hours of ``day`` and store their SHAP values."""
        x = for_day(info, day)[self.features]
        contrib = self.booster.predict(x, pred_contrib=True)  # last column = expected value
        self.shap.append(pd.DataFrame(contrib[:, :-1], index=x.index, columns=self.features))
        self.inputs.append(x)
        return pd.Series(np.asarray(contrib.sum(axis=1)), index=x.index, name=self.name)
