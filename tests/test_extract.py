"""Part B schema, task building and metrics, on invented records only (no real text)."""

from eupl.eval.metrics import match_events, same, score_news, score_remarks
from eupl.extract.schema import parse_answer
from eupl.extract.tasks import gold_umm, local, remark_state, render_umm, split_of

REC = {"unit": "Musterstadt 2", "fuel": "Fossil Hard coal",
       "event_type": "Production unavailability",
       "planned": "Unplanned", "start_utc": "2026-11-03T05:00:00.000Z",
       "end_utc": "2026-11-05T17:30:00.000Z", "installed_mw": 750.0, "available_mw": 300.0,
       "unavailable_mw": 450.0, "reason": "Outage", "remarks": None,
       "message_id": "X_1#1_001", "event_id": "X_1#1"}  # fmt: skip


def test_parse_answer_fence_unknown_and_errors():
    ex, err = parse_answer('```json\n{"has_event": true, "events": [{"fuel": "unknown", '
                           '"capacity_mw": 450, "start": "2026-11-03"}]}\n```')  # fmt: skip
    assert err is None and ex.events[0].fuel is None and ex.events[0].capacity_mw == 450
    assert parse_answer("no json here") == (None, "no_json")
    assert parse_answer('{"has_event": true, "events": [{"start": "3 Nov"}]}') == (None, "schema")
    assert parse_answer('{"has_event": true, "events": [], "extra": 1}') == (None, "schema")


def test_local_time_and_gold():
    assert local("2026-11-03T05:00:00.000Z") == "2026-11-03 06:00"  # CET = UTC+1 in November
    assert local("2026-07-03T05:00:00.000Z") == "2026-07-03 07:00"  # CEST = UTC+2 in summer
    g = gold_umm(REC)
    assert g["fuel"] == "hard_coal" and g["capacity_mw"] == 450.0 and g["planned"] == "unplanned"
    assert "Unavailable capacity: 450.0 MW" in render_umm(REC)


def test_split_is_stable():
    assert split_of("X_1#1") == split_of("X_1#1") and split_of("X_1#1") in ("dev", "test")


def test_remark_state():
    s = remark_state({**REC, "remarks": "Störung Kesselrohr, 450 MW nicht verfügbar"})
    assert s == {"capacity_mw": "stated", "start": "absent", "end": "absent", "planned": "stated"}
    s = remark_state({**REC, "remarks": "Leistung auf 300 MW reduziert bis 05.11."})
    # 300 MW is what remains, not what is lost: unclear, so neither rewarded nor punished.
    assert s["capacity_mw"] == "unclear" and s["end"] == "stated" and s["planned"] == "absent"


def test_same_tolerances():
    assert same("capacity_mw", 1054, 1054.4) and not same("capacity_mw", 300, 450)
    assert same("start", "2026-11-03 07:00", "2026-11-03 06:00", date_only=True)
    assert not same("start", "2026-11-03 07:00", "2026-11-03 06:00")
    assert same("asset", "Musterstadt Block 2", "musterstadt block-2")


def test_remarks_hallucination_counted():
    item = {"gold": {"events": [gold_umm(REC)]},
            "state": {"capacity_mw": "absent", "start": "absent", "end": "absent",
                      "planned": "stated"}}  # fmt: skip
    p = {"has_event": True, "events": [{"capacity_mw": 450.0, "planned": "unplanned"}]}
    s = score_remarks(item, p)
    assert s["capacity_mw"]["filled"] and not s["capacity_mw"]["ok"]  # absent but filled
    assert s["planned"]["ok"]


def test_news_negative_and_matching():
    neg = {"gold": {"has_event": False, "events": []}}
    s = score_news(neg, {"has_event": False, "events": [{"capacity_mw": 900.0}]})
    assert s["pred_has"] and s["pred_events"] == 1 and s["matched"] == 0
    gold = [{"asset": "Wind farm A", "fuel": "wind_onshore"}, {"asset": "Solar park B"}]
    pred = [{"asset": "solar park B"}, {"asset": "wind farm A", "fuel": "wind_onshore"}]
    assert sorted(match_events(pred, gold)) == [(0, 1), (1, 0)]
