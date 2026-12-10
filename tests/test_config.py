import pytest

from eupl.config import ROOT, get_secret, load_config


def test_default_config_loads_and_paths_are_absolute():
    cfg = load_config()
    assert cfg["market"]["zone"] == "DE_LU"
    assert cfg.path("raw") == ROOT / "data" / "raw"
    assert cfg.path("raw").is_absolute()


def test_get_secret_rejects_missing_and_placeholder(monkeypatch):
    monkeypatch.delenv("EUPL_TEST_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="EUPL_TEST_SECRET"):
        get_secret("EUPL_TEST_SECRET")
    monkeypatch.setenv("EUPL_TEST_SECRET", "your-placeholder")
    with pytest.raises(RuntimeError):
        get_secret("EUPL_TEST_SECRET")
    monkeypatch.setenv("EUPL_TEST_SECRET", "abc123")
    assert get_secret("EUPL_TEST_SECRET") == "abc123"
