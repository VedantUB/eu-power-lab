import copy

import pandas as pd
import pytest

import eupl.data.download as dl
from eupl.config import Config, load_config
from eupl.data.energy_charts import compare

TZ = "Europe/Berlin"


def _prices(start: str, end: str, value: float, source: str) -> pd.DataFrame:
    idx = pd.date_range(
        pd.Timestamp(start, tz=TZ), pd.Timestamp(end, tz=TZ), freq="15min", inclusive="left"
    ).tz_convert("UTC")
    return pd.DataFrame({"price_eur_mwh": value, "source": source}, index=idx)


@pytest.fixture
def cfg(tmp_path):
    raw = copy.deepcopy(load_config().raw)
    raw["download"]["price_fallback"]["spacing_minutes"] = 0  # no real waiting in tests
    (tmp_path / "data" / "raw" / "entsoe" / "prices").mkdir(parents=True)
    (tmp_path / "reports" / "tables").mkdir(parents=True)
    ref = _prices("2026-01-01", "2026-01-08", 50.0, "entsoe")
    ref.to_parquet(tmp_path / "data" / "raw" / "entsoe" / "prices" / "2026.parquet")
    return Config(raw=raw, root=tmp_path)


def _entsoe_down(*args, **kwargs):
    raise RuntimeError("599 Server Error")


def test_compare_requires_full_coverage_and_tolerance():
    a = _prices("2026-01-01", "2026-01-02", 50.0, "entsoe")["price_eur_mwh"]
    assert compare(a, a + 0.005)["match"]
    assert not compare(a, a + 0.5)["match"]
    assert not compare(a, a.iloc[:-1])["match"]  # one timestamp not covered


def test_falls_back_to_energy_charts_after_entsoe_fails_and_sources_match(cfg, monkeypatch):
    calls = []
    monkeypatch.setattr(dl, "fetch", lambda *a, **k: calls.append(k["waits"]) or _entsoe_down())
    monkeypatch.setattr(
        dl.energy_charts,
        "fetch_prices",
        lambda s, e: _prices(str(s.date()), str(e.date()), 50.0, "energy_charts"),
    )
    start, end = pd.Timestamp("2024-01-01", tz=TZ), pd.Timestamp("2024-01-03", tz=TZ)
    df = dl.prices_with_fallback(cfg, None, start, end)
    assert calls == [[0, 0]]  # 3 ENTSO-E attempts: two waits between them
    assert (df["source"] == "energy_charts").all() and len(df) == 192
    check = pd.read_csv(cfg.root / "reports" / "tables" / "price_source_check.csv")
    assert bool(check.loc[0, "match"])


def test_refuses_energy_charts_when_it_does_not_match_reference(cfg, monkeypatch):
    monkeypatch.setattr(dl, "fetch", lambda *a, **k: _entsoe_down())
    monkeypatch.setattr(
        dl.energy_charts,
        "fetch_prices",
        lambda s, e: _prices(str(s.date()), str(e.date()), 51.0, "energy_charts"),
    )
    start, end = pd.Timestamp("2024-01-01", tz=TZ), pd.Timestamp("2024-01-03", tz=TZ)
    with pytest.raises(RuntimeError, match="does not match"):
        dl.prices_with_fallback(cfg, None, start, end)


def test_check_cache_reports_a_missing_day_in_a_cached_file(cfg):
    folder = cfg.root / "data" / "raw" / "entsoe" / "prices"
    year = _prices("2024-01-01", "2025-01-01", 1.0, "entsoe")
    hourly = year[year.index.minute == 0]  # 2024 is before the 15-min switch
    day = pd.Timestamp("2024-11-21", tz=TZ)
    gap = (hourly.index >= day) & (hourly.index < day + pd.DateOffset(days=1))
    hourly[~gap].to_parquet(folder / "2024.parquet")
    (folder / "2026.parquet").unlink()
    out = dl.check_cache(cfg, ["prices"])
    assert out.loc[0, "days_wrong_step_count"] == 1 and out.loc[0, "days_missing"] == 1
    short = pd.read_csv(cfg.root / "reports" / "tables" / "data_checks_short_days.csv")
    assert short["day"].tolist() == ["2024-11-21"] and short["n"].tolist() == [0]


def test_fallback_works_with_reference_cached_before_source_column(cfg, monkeypatch):
    ref_path = cfg.root / "data" / "raw" / "entsoe" / "prices" / "2026.parquet"
    pd.read_parquet(ref_path).drop(columns="source").to_parquet(ref_path)  # old file format
    monkeypatch.setattr(dl, "fetch", lambda *a, **k: _entsoe_down())
    monkeypatch.setattr(
        dl.energy_charts,
        "fetch_prices",
        lambda s, e: _prices(str(s.date()), str(e.date()), 50.0, "energy_charts"),
    )
    start, end = pd.Timestamp("2024-01-01", tz=TZ), pd.Timestamp("2024-01-03", tz=TZ)
    assert (dl.prices_with_fallback(cfg, None, start, end)["source"] == "energy_charts").all()


def test_redact_adds_server_reason_and_still_hides_token():
    class Resp:
        text = "<Reason><code>999</code><text>No matching data found</text></Reason>"

    err = RuntimeError("400 Bad Request for url: https://x/api?securityToken=abc-123&a=1")
    err.response = Resp()
    out = dl.redact(err)
    assert "abc-123" not in out and "No matching data found" in out
