"""LLM wrapper and translation helpers, without any network call."""

import json

import pytest

from eupl.collect.translate import is_german
from eupl.llm import LLM, Answer, Declined


class FakeCfg:
    """Minimal stand-in for Config: the llm block and a cache folder."""

    def __init__(self, tmp, provider="gemini"):
        self.raw = {"llm": {"provider": provider, "model": "m", "anthropic_model": "a",
                            "temperature": 0,
                            "max_retries": 0, "backoff_seconds": 0}}  # fmt: skip
        self.tmp = tmp

    def __getitem__(self, k):
        return self.raw[k]

    def path(self, key):
        return self.tmp / key


def test_cache_hit_needs_no_call(tmp_path):
    llm = LLM(FakeCfg(tmp_path))
    key = llm._key("hello", None)
    (llm.cache / f"{key}.json").write_text(
        json.dumps({"text": "hi", "input_tokens": 1, "output_tokens": 2}), encoding="utf-8"
    )
    a = llm.complete("hello", "test_v1")
    assert a.text == "hi" and a.cached and a.output_tokens == 2


def test_key_changes_with_model_and_system(tmp_path):
    llm = LLM(FakeCfg(tmp_path))
    k = llm._key("p", None)
    assert k != llm._key("p", "be brief")
    llm.c = {**llm.c, "model": "other"}
    assert k != llm._key("p", None)


def test_unknown_provider_refused(tmp_path):
    with pytest.raises(ValueError):
        LLM(FakeCfg(tmp_path, provider="other")).complete("x", "v1")


def test_provider_switch_routes_and_caches(tmp_path, monkeypatch):
    llm = LLM(FakeCfg(tmp_path, provider="anthropic"))
    calls = []

    def fake(prompt, system):
        calls.append(prompt)
        return Answer('{"ok": true}', 10, 3, False)

    monkeypatch.setattr(llm, "_call_anthropic", fake)
    assert llm.complete("x", "v1").text == '{"ok": true}'
    assert llm.complete("x", "v1").cached and len(calls) == 1  # second answer from disk


def test_declined_is_not_retried(tmp_path, monkeypatch):
    cfg = FakeCfg(tmp_path)
    cfg.raw["llm"]["max_retries"] = 3
    llm = LLM(cfg)
    calls = []

    def fake(prompt, system):
        calls.append(1)
        raise Declined("no")

    monkeypatch.setattr(llm, "_call_gemini", fake)
    with pytest.raises(Declined):
        llm.complete("x", "v1")
    assert len(calls) == 1


def test_is_german():
    de = "Die Anlage wird für die Wartung und mit der Netzanbindung nicht verfügbar sein. " * 3
    assert is_german(de) and not is_german("The plant is offline for maintenance. " * 5)
