"""Helpers for the market EDA notebook (02): calendar types, profiles, binned curves, plotting.

Everything here is descriptive analysis on the hourly panel. Nothing is a model feature.
"""

from __future__ import annotations

from pathlib import Path

import holidays
import matplotlib.pyplot as plt
import pandas as pd

# Month -> season: winter Dec-Feb, spring Mar-May, summer Jun-Aug, autumn Sep-Nov.
SEASONS = {m: s for s, ms in {"winter": (12, 1, 2), "spring": (3, 4, 5), "summer": (6, 7, 8),
                               "autumn": (9, 10, 11)}.items() for m in ms}  # fmt: skip
SEASON_ORDER = ["winter", "spring", "summer", "autumn"]
DAY_TYPES = ["weekday", "weekend", "holiday"]

# Colours (validated with the dataviz palette checker: CVD and normal-vision separation pass).
YEAR_COLORS = {2023: "#257de0", 2024: "#f47230", 2025: "#00b894", 2026: "#f2a600"}
SEASON_COLORS = {"winter": "#257de0", "spring": "#00b894", "summer": "#f2a600",
                 "autumn": "#ec4647"}  # fmt: skip
CATEGORICAL = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2",
               "#ec4647"]  # fmt: skip
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"


def add_day_info(panel: pd.DataFrame) -> pd.DataFrame:
    """Add year, season, day type and hour-of-week, all from local (Europe/Berlin) time.

    Day type: "holiday" for German nationwide public holidays (state-only holidays such as
    Corpus Christi are not included), else "weekend" for Saturday and Sunday, else "weekday".
    ``week_hour`` runs 0..167 from Monday 00:00 to Sunday 23:00 local.
    """
    out = panel.copy()
    days = out["local_date"]
    years = sorted(days.dt.year.unique())
    national = holidays.Germany(years=years)  # nationwide holidays only (no subdivision)
    is_holiday = days.dt.date.map(lambda d: d in national)
    out["year"] = days.dt.year
    out["season"] = pd.Categorical(days.dt.month.map(SEASONS), SEASON_ORDER, ordered=True)
    out["day_type"] = pd.Categorical(
        ["holiday" if h else "weekend" if w >= 5 else "weekday"
         for h, w in zip(is_holiday, out["day_of_week"], strict=True)],
        DAY_TYPES,
    )  # fmt: skip
    out["week_hour"] = out["day_of_week"] * 24 + out["local_hour"]
    return out


def profile(df: pd.DataFrame, value: str, by: list[str], x: str = "local_hour") -> pd.DataFrame:
    """Mean of ``value`` per ``x`` (rows) and per combination of ``by`` (columns).

    On the 25-hour autumn day local hour 2 occurs twice and both hours enter its mean; the
    23-hour spring day has no hour 2. Eight such days in four years barely move the means.
    """
    return df.groupby([*by, x], observed=True)[value].mean().unstack(by)


def binned_curve(
    x: pd.Series, y: pd.Series, width: float, min_count: int = 20, smooth: int = 3
) -> pd.Series:
    """Median of ``y`` in bins of ``x`` (bin centres as index), lightly smoothed.

    Bins with fewer than ``min_count`` points are dropped (too noisy); a centred rolling mean
    over ``smooth`` bins removes bin-to-bin jitter without changing the shape.
    """
    d = pd.DataFrame({"x": x, "y": y}).dropna()
    centre = (d["x"] // width) * width + width / 2
    g = d.groupby(centre)["y"]
    med = g.median()[g.size() >= min_count]
    return med.rolling(smooth, center=True, min_periods=1).mean()


def style(ax: plt.Axes, title: str | None = None, ylabel: str | None = None,
          xlabel: str | None = None) -> plt.Axes:  # fmt: skip
    """Recessive grid and axes, title on the left: one look for every chart."""
    if title:
        ax.set_title(title, loc="left", fontsize=10, color=INK)
    if ylabel:
        ax.set_ylabel(ylabel, color=MUTED, fontsize=9)
    if xlabel:
        ax.set_xlabel(xlabel, color=MUTED, fontsize=9)
    ax.grid(color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=MUTED, labelsize=8)
    return ax


def save(fig: plt.Figure, folder: Path, name: str, dpi: int = 72) -> Path:
    """Save a figure as a small PNG and close it.

    Charts use few colours, so the PNG is reduced to a 256-colour palette: it looks the same
    but is several times smaller, which keeps both the repo and the notebook light.
    """
    from PIL import Image  # Pillow ships with matplotlib

    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.png"
    fig.savefig(path, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    with Image.open(path) as img:
        small = img.convert("RGB").quantize(colors=256, method=Image.Quantize.FASTOCTREE)
    small.save(path, optimize=True)
    return path


def show(path: Path):
    """Display a saved PNG in the notebook (the same small file that is in reports/figures)."""
    from IPython.display import Image as IPyImage

    return IPyImage(filename=str(path))
