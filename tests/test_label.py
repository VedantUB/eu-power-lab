"""Labelling tool: answers are validated and turned into the expected record."""

import json

from eupl.eval.label import Quit, label_item, load_labels


def scripted(answers):
    """Stand-in for input(): returns the next prepared answer each time it is asked."""
    it = iter(answers)
    return lambda prompt: next(it)


def test_event_label_with_retries():
    answers = ["y", "", "1", "maybe", "Jänschwalde block F", "lignite", "abc", "500",
               "2026-13", "2026-11-03", "", "2", "boiler tube leak", ""]  # fmt: skip
    # "maybe" and "abc" and "2026-13" are rejected and asked again; blank end = not stated.
    rec = label_item({"id": "news_001"}, read=scripted(answers))
    ev = rec["events"][0]
    assert rec["has_event"] and rec["n_events"] == 1
    assert ev["event_type"] == "unplanned_outage" and ev["fuel"] == "lignite"
    assert ev["capacity_mw"] == 500.0 and ev["start"] == "2026-11-03" and ev["end"] is None
    assert ev["planned"] == "unplanned" and ev["cause"] == "boiler tube leak"


def test_no_event_label_and_quit():
    rec = label_item({"id": "news_002"}, read=scripted(["n", "policy only"]))
    assert rec == {**rec, "has_event": False, "events": [], "notes": "policy only"}
    try:
        label_item({"id": "news_003"}, read=scripted(["q"]))
        raise AssertionError("q should stop labelling")
    except Quit:
        pass


def test_redo_keeps_latest_line(tmp_path):
    p = tmp_path / "labels.jsonl"
    p.write_text(json.dumps({"id": "a", "v": 1}) + "\n" + json.dumps({"id": "a", "v": 2}) + "\n")
    assert load_labels(p)["a"]["v"] == 2


def test_two_events_are_both_labelled():
    one = ["other", "wind farm A", "wind_onshore", "105", "2026-09-21", "", "unknown", "x"]
    two = ["other", "solar park B", "solar", "", "2026-09-21", "", "unknown", "x"]
    rec = label_item({"id": "news_004"}, read=scripted(["y", "2", *one, *two, ""]))
    assert rec["n_events"] == 2 and len(rec["events"]) == 2
    assert rec["events"][0]["capacity_mw"] == 105.0 and rec["events"][1]["capacity_mw"] is None
