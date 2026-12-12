"""Naive baselines: the price of the same local hour k days earlier (k = 1 or 7)."""

from __future__ import annotations

import pandas as pd


class NaiveLag:
    """Forecast each hour of day D with the price of the same local hour on day D-k.

    Parameters
    ----------
    days : int
        The lag in days: 1 ("same hour yesterday") or 7 ("same hour last week").

    Notes
    -----
    "Same hour" is matched by local hour, so the daily pattern stays aligned across clock
    changes. If D-k is a 23-hour day, its missing hour 2 is taken from hour 1 of the same day;
    if D-k is a 25-hour day, its two hour-2 prices are averaged.
    """

    def __init__(self, days: int):
        self.days = days
        self.name = f"naive_D-{days}"

    def fit(self, history: pd.DataFrame) -> NaiveLag:
        """Nothing to learn; kept so every model has the same interface."""
        return self

    def predict(self, info: pd.DataFrame, day: pd.Timestamp) -> pd.Series:
        """Return forecasts for the hours of local day ``day``, indexed by UTC timestamp.

        ``info`` is ``available(panel, day)``: prices of day D and later are already NaN.
        """
        source_day = pd.Timestamp(day) - pd.Timedelta(days=self.days)
        src = info[info["local_date"] == source_day]
        by_hour = src.groupby("local_hour")["price_eur_mwh"].mean()  # averages a doubled hour 2
        by_hour = by_hour.reindex(range(24)).ffill()  # a missing hour 2 takes hour 1's price
        target = info[info["local_date"] == pd.Timestamp(day)]
        return pd.Series(by_hour.loc[target["local_hour"]].to_numpy(), index=target.index,
                         name=self.name)  # fmt: skip
