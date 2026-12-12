"""Model comparison: price regimes and the Diebold-Mariano test (notes/concepts.md > validation)."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats


def regime(actual: pd.Series, top_share: float = 0.05) -> pd.Series:
    """Label each hour 'negative', 'top 5 %' (actual >= the 95th percentile) or 'other'.

    The labels use the actual price, so they are for evaluation only, never for forecasting.
    """
    high = actual.quantile(1 - top_share)
    out = pd.Series("other", index=actual.index)
    out[actual < 0] = "negative"
    out[actual >= high] = f"top {top_share:.0%}"
    return out


def dm_test(e1: pd.Series, e2: pd.Series, days: pd.Series) -> dict:
    """Test whether forecast 2 is more accurate than forecast 1 (Diebold-Mariano).

    Loss differential per day: d_D = mean_h |e1| - mean_h |e2| (one value per day, as in the
    "multivariate" DM of Lago et al. 2021, which avoids the strong correlation between hours
    of the same day). Statistic: DM = mean(d) / sqrt(var(d) / T). One-sided p-value for
    H1: mean(d) > 0, i.e. forecast 2 has smaller errors.
    """
    d = (e1.abs() - e2.abs()).groupby(days).mean().dropna()
    t = len(d)
    dm = d.mean() / np.sqrt(d.var(ddof=1) / t)
    return {"DM": float(dm), "p_value": float(1 - stats.norm.cdf(dm)), "days": t,
            "mean_daily_diff": float(d.mean())}  # fmt: skip


def dm_matrix(fc: pd.DataFrame, models: list[str]) -> pd.DataFrame:
    """p-values of DM tests: cell (row, column) tests 'column is more accurate than row'."""
    err = {m: fc[m] - fc["actual"] for m in models}
    out = pd.DataFrame(np.nan, index=models, columns=models)
    for a in models:
        for b in models:
            if a != b:
                out.loc[a, b] = dm_test(err[a], err[b], fc["local_date"])["p_value"]
    return out
