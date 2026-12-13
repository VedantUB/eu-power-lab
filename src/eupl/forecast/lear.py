"""LEAR: Lasso-estimated autoregressive model, one Lasso per hour of day (Lago et al. 2021).

Theory, formulas and the reasons for each choice are in notes/concepts.md (models > LEAR).
"""

from __future__ import annotations

import warnings
from collections import Counter

import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import Lasso, LassoLarsIC

from eupl.forecast.features import build_features, feature_names, for_day

BINARY = ["is_holiday", "is_bridge_day"]
DUMMIES = {"day_of_week": range(7), "month": range(1, 13)}


class AsinhScaler:
    """Robust scaling (median, MAD) followed by asinh, fitted per column; invertible.

    asinh behaves like a log for large values but is defined for zero and negative prices,
    so spikes and negative prices no longer dominate the squared-error fit.
    """

    def fit(self, x: pd.DataFrame) -> AsinhScaler:
        """Learn the median and MAD of each column."""
        self.median = x.median()
        mad = (x - self.median).abs().median() * 1.4826  # 1.4826: MAD -> std for normal data
        self.mad = mad.where(mad > 1e-9, 1.0)  # constant columns: avoid division by zero
        return self

    def transform(self, x: pd.DataFrame) -> pd.DataFrame:
        """Apply asinh((x - median) / MAD)."""
        return np.arcsinh((x - self.median) / self.mad)

    def inverse(self, z, col: str):
        """Map transformed values of column ``col`` back to the original scale."""
        return np.sinh(z) * self.mad[col] + self.median[col]


def design(feat: pd.DataFrame, names: list[str] | None = None) -> pd.DataFrame:
    """LEAR inputs: numeric features, plus one-hot weekday and month (Lasso needs dummies)."""
    num = [c for c in (names or feature_names()) if c not in ("hour", *DUMMIES, *BINARY)]
    x = feat[num + BINARY].astype(float).copy()
    for col, values in DUMMIES.items():
        for v in values:
            x[f"{col}_{v}"] = (feat[col] == v).astype(float)
    return x


class LEAR:
    """24 hourly Lasso models with asinh-transformed inputs and target.

    The penalty of each hour's model is chosen by LassoLarsIC (AIC) on that training window
    only, then the Lasso is refitted with it (as in epftoolbox). ``nonzero`` counts, over all
    refits and hours, how often each feature received a non-zero weight.
    """

    def __init__(self, features: list[str] | None = None, name: str = "LEAR"):
        self.features = features or feature_names()
        self.name = name
        self.nonzero: Counter = Counter()
        self.n_fits = 0

    def fit(self, history: pd.DataFrame) -> LEAR:
        """Fit one Lasso per local hour on the rows of ``history`` with complete inputs."""
        feat = build_features(history).dropna(subset=["price_eur_mwh"])
        x_all = design(feat, self.features)
        self.models, self.fill = {}, {}
        for h in range(24):
            rows = feat["hour"] == h
            x, y = x_all[rows], feat.loc[rows, ["price_eur_mwh"]]
            ok = x.notna().all(axis=1)  # LassoLarsIC cannot handle missing values
            x, y = x[ok], y[ok]
            # Binary and dummy columns are 0/1: keep them unscaled.
            num = [c for c in x if c not in BINARY and not c.startswith(tuple(DUMMIES))]
            xs, ys = AsinhScaler().fit(x[num]), AsinhScaler().fit(y)
            xt = x.copy()
            xt[num] = xs.transform(x[num])
            yt = ys.transform(y)["price_eur_mwh"]
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", ConvergenceWarning)
                alpha = LassoLarsIC(criterion="aic").fit(xt, yt).alpha_
                model = Lasso(alpha=alpha, max_iter=5000).fit(xt, yt)
            self.models[h] = (model, xs, ys, num, list(x.columns))
            self.fill[h] = x.median()  # used if a forecast input is missing at predict time
            self.nonzero.update(c for c, w in zip(x.columns, model.coef_, strict=True) if w != 0)
            self.n_fits += 1
        return self

    def predict(self, info: pd.DataFrame, day: pd.Timestamp) -> pd.Series:
        """Forecast each hour of ``day`` with that hour's model (missing inputs -> train median)."""
        feat = for_day(info, day)
        x_all = design(feat, self.features)
        out = pd.Series(np.nan, index=feat.index, name=self.name)
        for h in feat["hour"].unique():
            model, xs, ys, num, cols = self.models[h]
            rows = feat["hour"] == h
            x = x_all.loc[rows, cols].fillna(self.fill[h])
            xt = x.copy()
            xt[num] = xs.transform(x[num])
            out[rows] = ys.inverse(model.predict(xt), "price_eur_mwh")
        return out

    def nonzero_share(self) -> pd.Series:
        """Share of the hourly fits in which each feature had a non-zero weight."""
        return (pd.Series(self.nonzero) / max(self.n_fits, 1)).sort_values(ascending=False)
