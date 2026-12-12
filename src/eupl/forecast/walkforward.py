"""Walk-forward backtest: expanding training window, weekly refits, one forecast per day."""

from __future__ import annotations

import logging
from typing import Protocol

import pandas as pd

from eupl.forecast.availability import available, cutoffs

log = logging.getLogger("eupl.forecast.walkforward")


class Forecaster(Protocol):
    """What the harness needs from a model."""

    name: str

    def fit(self, history: pd.DataFrame) -> Forecaster:
        """Learn from ``history``: everything known at gate closure for the block's first day."""
        ...

    def predict(self, info: pd.DataFrame, day: pd.Timestamp) -> pd.Series:
        """Forecast the hours of ``day`` from ``info`` = available(panel, day)."""
        ...


def walk_forward(
    panel: pd.DataFrame,
    models: list[Forecaster],
    test_start: str,
    test_end: str | None,
    tz: str,
    refit_days: int = 7,
) -> pd.DataFrame:
    """Run every model over the test period and return actual and forecast prices per hour.

    For each block of ``refit_days`` delivery days, each model is refitted on everything
    known at gate closure for the block's first day (an expanding window: all history since
    the start of the panel). Then, for each day D in the block, the model predicts from
    ``available(panel, D)`` only.

    Returns
    -------
    pd.DataFrame
        Indexed by UTC hour: ``actual`` plus one column per model, and the calendar columns.
    """
    days = pd.date_range(test_start, test_end or panel["local_date"].max(), freq="D")
    days = days[days.isin(panel["local_date"].unique())]
    rows = []
    for b in range(0, len(days), refit_days):
        block = days[b : b + refit_days]
        history = available(panel, block[0], tz)
        history = history[history.index < cutoffs(block[0], tz)["prices_D-1"]]  # known targets
        for m in models:
            m.fit(history)
        for day in block:
            info = available(panel, day, tz)
            preds = pd.concat([m.predict(info, day) for m in models], axis=1)
            rows.append(preds)
    out = pd.concat(rows)
    cal = ["local_date", "local_hour", "day_of_week", "month"]
    out = (
        panel.loc[out.index, ["price_eur_mwh", *cal]]
        .rename(columns={"price_eur_mwh": "actual"})
        .join(out)
    )
    log.info("walk-forward: %d days, %d hours, %d refits, models %s", len(days), len(out),
             -(-len(days) // refit_days), [m.name for m in models])  # fmt: skip
    return out
