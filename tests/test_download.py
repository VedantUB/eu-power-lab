import pandas as pd

from eupl.config import load_config
from eupl.data.download import minutes_for, redact, year_window

TZ = "Europe/Berlin"


def test_redact_hides_token_but_keeps_rest_of_url():
    err = RuntimeError("599 for url: https://x/api?documentType=A44&securityToken=abc-123&offset=0")
    text = redact(err)
    assert "abc-123" not in text
    assert "securityToken=***&offset=0" in text


def test_past_year_window_is_complete_local_year():
    start, end, complete = year_window(2024, TZ)
    assert complete
    assert start == pd.Timestamp("2024-01-01", tz=TZ)
    assert end == pd.Timestamp("2025-01-01", tz=TZ)


def test_current_year_window_stops_after_tomorrow():
    year = pd.Timestamp.now(tz=TZ).year
    _, end, complete = year_window(year, TZ)
    today = pd.Timestamp.now(tz=TZ).normalize()
    assert end.tz_localize(None) == today.tz_localize(None) + pd.DateOffset(days=2) or complete


def test_price_resolution_switches_on_mtu_date():
    f = minutes_for("prices", load_config())
    assert f(pd.Timestamp("2025-09-30")) == 60
    assert f(pd.Timestamp("2025-10-01")) == 15
    assert minutes_for("load", load_config())(pd.Timestamp("2023-01-01")) == 15


def _hourly(start: str, end: str) -> pd.DataFrame:
    idx = pd.date_range(
        pd.Timestamp(start, tz=TZ), pd.Timestamp(end, tz=TZ), freq="h", inclusive="left"
    ).tz_convert("UTC")
    return pd.DataFrame({"price_eur_mwh": 1.0}, index=idx)


def test_repair_refetches_missing_dec31_point_in_complete_year(monkeypatch):
    import eupl.data.download as dl

    year = _hourly("2023-01-01", "2024-01-01")
    gap = pd.Timestamp("2023-12-31 00:00", tz=TZ).tz_convert("UTC")
    calls = []

    def fake_fetch(cfg, client, series, start, end):
        calls.append(start.date())
        return _hourly(str(start.date()), str(end.date()))

    monkeypatch.setattr(dl, "fetch", fake_fetch)
    fixed = dl.repair_short_days(load_config(), None, "prices", year.drop(gap), complete=True)
    assert calls == [pd.Timestamp("2023-12-31").date()]
    assert len(fixed) == 8760 and gap in fixed.index


def test_repair_skips_last_day_of_incomplete_year(monkeypatch):
    import eupl.data.download as dl

    partial = _hourly("2023-01-01", "2023-03-02").iloc[:-5]  # last day still being published
    monkeypatch.setattr(dl, "fetch", lambda *a: (_ for _ in ()).throw(AssertionError("fetched")))
    out = dl.repair_short_days(load_config(), None, "prices", partial, complete=False)
    assert len(out) == len(partial)
