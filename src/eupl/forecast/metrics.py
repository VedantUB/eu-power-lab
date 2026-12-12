"""Forecast error metrics. Formulas and caveats are in notes/concepts.md (metrics)."""

from __future__ import annotations

import numpy as np
import pandas as pd


def _pair(y, yhat) -> tuple[np.ndarray, np.ndarray]:
    """Align actual and forecast, keeping only hours where both exist."""
    y, yhat = np.asarray(y, dtype=float), np.asarray(yhat, dtype=float)
    ok = ~(np.isnan(y) | np.isnan(yhat))
    return y[ok], yhat[ok]


def mae(y, yhat) -> float:
    """Mean absolute error, in EUR/MWh."""
    y, yhat = _pair(y, yhat)
    return float(np.mean(np.abs(y - yhat)))


def rmse(y, yhat) -> float:
    """Root mean squared error, in EUR/MWh (punishes large misses more than MAE)."""
    y, yhat = _pair(y, yhat)
    return float(np.sqrt(np.mean((y - yhat) ** 2)))


def smape(y, yhat, min_abs: float = 0.0) -> float:
    """Symmetric mean absolute percentage error, in %, between 0 and 200.

    The denominator uses absolute values, so negative prices do not flip its sign. An hour
    where actual and forecast are both exactly 0 counts as a perfect forecast (0/0 -> 0).
    Near-zero prices still give huge terms, so ``min_abs`` drops hours with |actual| below
    it (report both: ``smape(y, f)`` and ``smape(y, f, min_abs=10)``).
    """
    y, yhat = _pair(y, yhat)
    keep = np.abs(y) >= min_abs
    y, yhat = y[keep], yhat[keep]
    denom = (np.abs(y) + np.abs(yhat)) / 2
    terms = np.divide(np.abs(y - yhat), denom, out=np.zeros_like(denom), where=denom > 0)
    return float(100 * np.mean(terms))


def rmae(y, yhat, ynaive) -> float:
    """MAE relative to a naive forecast on the same hours (here the D-7 naive): <1 beats it."""
    y, yhat, ynaive = (np.asarray(a, dtype=float) for a in (y, yhat, ynaive))
    ok = ~(np.isnan(y) | np.isnan(yhat) | np.isnan(ynaive))
    return mae(y[ok], yhat[ok]) / mae(y[ok], ynaive[ok])


def summary(
    df: pd.DataFrame, models: list[str], naive: str, by: str | list | None = None
) -> pd.DataFrame:
    """MAE, RMSE, sMAPE (all hours and |price| >= 10), rMAE and hour count per model and group.

    ``df`` has an ``actual`` column and one forecast column per model (walk_forward output).
    """
    groups = [("all", df)] if by is None else list(df.groupby(by, observed=True))
    rows = []
    for key, g in groups:
        for m in models:
            rows.append({
                "group": key, "model": m, "hours": int(g[[m, "actual"]].dropna().shape[0]),
                "MAE": mae(g["actual"], g[m]), "RMSE": rmse(g["actual"], g[m]),
                "sMAPE_%": smape(g["actual"], g[m]),
                "sMAPE_abs>=10_%": smape(g["actual"], g[m], min_abs=10),
                "rMAE": rmae(g["actual"], g[m], g[naive]),
            })  # fmt: skip
    return pd.DataFrame(rows)
