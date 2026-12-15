"""Cross-check the UMM gold against ENTSO-E unavailability records (an independent source).

Usage: ``uv run python -m eupl.eval.crosscheck``. The UMM structured fields are the gold for
tasks (a) and (b); this asks how far a second publisher confirms them. For every collected
UMM it looks for an ENTSO-E record of generation-unit unavailability (document type A80)
with the same unit name and an overlapping period, then compares the MW lost. Output:
reports/tables/partb_entsoe_crosscheck.csv, counts per fuel and per planned/unplanned only.
"""

from __future__ import annotations

import json
import logging
import re

import pandas as pd

from eupl.config import load_config
from eupl.data.download import get_secret, redact
from eupl.extract.tasks import FUEL_MAP
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.crosscheck")
WINDOW = ("2026-09-01", "2027-01-01")  # covers the 3 months of messages plus their events


def norm(s: str) -> str:
    """Compare unit names on letters and digits only, lower case."""
    return re.sub(r"[^0-9a-zäöüß]", "", str(s).lower())


def entsoe_outages(cfg) -> pd.DataFrame:
    """ENTSO-E A80 records for DE-LU in WINDOW, downloaded once and cached as parquet."""
    path = cfg.path("raw") / "entsoe_unavailability_a80.parquet"
    if path.exists():
        return pd.read_parquet(path)
    from entsoe import EntsoePandasClient

    c = EntsoePandasClient(api_key=get_secret("ENTSOE_TOKEN"))
    s, e = (pd.Timestamp(x, tz="Europe/Berlin") for x in WINDOW)
    try:
        df = c.query_unavailability_of_generation_units("DE_LU", start=s, end=e)
    except Exception as ex:  # noqa: BLE001 - report without the token-bearing URL
        raise RuntimeError(f"ENTSO-E query failed: {redact(ex)}") from None
    df = df.reset_index(drop=True)
    for col in ("avail_qty", "nominal_power"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df.to_parquet(path)
    return df


def match(umm: dict, ent: pd.DataFrame) -> pd.Series | None:
    """Best ENTSO-E record for one UMM: same unit name, overlapping time, closest start."""
    name = norm(umm["unit"])
    if not name:
        return None
    s = pd.Timestamp(umm["start_utc"])
    e = pd.Timestamp(umm["end_utc"])
    cand = ent[ent["_name"].map(lambda n: bool(n) and (n in name or name in n))]
    cand = cand[(cand["start"] < e) & (cand["end"] > s)]  # periods overlap
    if cand.empty:
        return None
    return cand.loc[(cand["start"] - s).abs().idxmin()]


def crosscheck(umms: list[dict], ent: pd.DataFrame) -> pd.DataFrame:
    """One row per UMM (no names): fuel, planned, matched, MW lost on both sides."""
    ent = ent.copy()
    ent["_name"] = ent["production_resource_name"].map(norm)
    for col in ("start", "end"):
        ent[col] = pd.to_datetime(ent[col], utc=True)
    rows = []
    lo, hi = (pd.Timestamp(x, tz="UTC") for x in WINDOW)
    for u in umms:
        if not (pd.Timestamp(u["start_utc"]) < hi and pd.Timestamp(u["end_utc"]) > lo):
            continue  # outside the downloaded window: cannot be checked
        m = match(u, ent)
        ent_mw = None if m is None else m["nominal_power"] - m["avail_qty"]
        rows.append({"fuel": FUEL_MAP.get(u["fuel"], "unknown") if u["fuel"] else "unknown",
                     "planned": u["planned"].lower(), "matched": m is not None,
                     "umm_mw": u["unavailable_mw"], "entsoe_mw": ent_mw})  # fmt: skip
    return pd.DataFrame(rows)


def summary(df: pd.DataFrame, covered: set[str]) -> pd.DataFrame:
    """Match rate and MW agreement per fuel, per planned flag, overall and on covered fuels.

    ``covered`` holds the fuels that appear in the ENTSO-E download at all (A80 for DE-LU
    has no wind, solar or battery records), so the covered rate separates "ENTSO-E does not
    publish this kind of unit" from "the names or periods do not agree".
    """
    df = df.assign(mw_within_5pct=lambda d: (d["entsoe_mw"] - d["umm_mw"]).abs()
                   <= 0.05 * d["umm_mw"].clip(lower=1))  # fmt: skip

    def agg(g: pd.DataFrame) -> pd.Series:
        m = g[g["matched"]]
        return pd.Series({"umm_messages": len(g), "matched": len(m),
                          "match_rate": round(len(m) / len(g), 3) if len(g) else None,
                          "mw_within_5pct": int(m["mw_within_5pct"].sum()),
                          "mw_agreement_rate": round(m["mw_within_5pct"].mean(), 3)
                          if len(m) else None})  # fmt: skip

    parts = [df.groupby("fuel").apply(agg, include_groups=False).assign(group="fuel"),
             df.groupby("planned").apply(agg, include_groups=False).assign(group="planned"),
             agg(df).to_frame("all").T.assign(group="overall"),
             agg(df[df["fuel"].isin(covered)]).to_frame("covered_fuels").T
             .assign(group="overall")]  # fmt: skip
    out = pd.concat(parts).rename_axis("value").reset_index()
    return out[["group", "value", "umm_messages", "matched", "match_rate", "mw_within_5pct",
                "mw_agreement_rate"]]  # fmt: skip


def main() -> None:
    """Download (once), match and write the aggregate table."""
    cfg = load_config()
    setup_logging(cfg.path("logs"), "crosscheck")
    umms = [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted((cfg.path("text") / "eex_umm").glob("*.json"))]  # fmt: skip
    ent = entsoe_outages(cfg)
    log.info("ENTSO-E A80 records: %d; UMMs: %d", len(ent), len(umms))
    covered = {FUEL_MAP[t] for t in ent["plant_type"].dropna().unique() if t in FUEL_MAP}
    log.info("fuels with ENTSO-E records: %s", sorted(covered))
    res = summary(crosscheck(umms, ent), covered)
    res.to_csv(cfg.path("reports") / "tables" / "partb_entsoe_crosscheck.csv", index=False)
    log.info("match rate: all %s, covered fuels %s",
             *res.loc[res["group"] == "overall", "match_rate"].tolist())  # fmt: skip


if __name__ == "__main__":
    main()
