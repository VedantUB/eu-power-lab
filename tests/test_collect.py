"""Collector logic that needs no browser: record cleaning, file names, sample selection."""

from eupl.collect.eex_umm import file_name, select_new, to_record


def raw(i, fuel="Fossil Gas", planned="Planned", remarks=None):
    return {"companyName": f"Co - Unit {i}", "fuelType": fuel, "unavailabilityType": planned,
            "installedCapacity": "1,054.0", "availableCapacity": "", "nonAvailableCapacity": "54",
            "remarks": remarks, "messageId": f"0000{i}_0#8370_{i:03d}"}  # fmt: skip


def test_to_record_parses_numbers_and_version():
    r = to_record(raw(7, remarks="  "))
    assert r["installed_mw"] == 1054.0  # thousands comma removed
    assert r["available_mw"] is None and r["unavailable_mw"] == 54.0
    assert r["event_id"] == "00007_0#8370" and r["version"] == 7
    assert r["remarks"] is None  # blank text counts as no text


def test_file_name_is_safe():
    assert file_name("0000_0#8370_041") == "0000_0_8370_041.json"


def test_select_new_rich_first_dedup_cap_and_cache():
    long = "Turbine fault, 300 MW out until Friday"
    recs = [to_record(raw(i, remarks=long)) for i in range(3)]  # same text three times
    recs += [to_record(raw(10 + i, fuel=f, planned=p)) for i, (f, p) in
             enumerate([("Gas", "Planned")] * 5 + [("Wind", "Unplanned")] * 2)]  # fmt: skip
    out = select_new(recs, cached=set(), cap=4, min_chars=30, seed=0)
    # Rich text comes first, once; its two copies only compete in the stratified sample,
    # where round robin takes one from each fuel x planned group before a second from any.
    assert out[0]["remarks"] == long
    assert len({(r["fuel"], r["planned"]) for r in out[1:4]}) == 3
    assert len(out) == 4
    again = select_new(recs, cached={r["message_id"] for r in out}, cap=100, min_chars=30, seed=0)
    assert not {r["message_id"] for r in again} & {r["message_id"] for r in out}
    assert len(again) == len(recs) - 4


# --- news shortlist -------------------------------------------------------------------
from eupl.collect.news import article_text, score, shortlist  # noqa: E402


def test_score_weights_outage_words_double():
    assert score("Lignite unit outage after turbine fault") == 2 + 2 + 1  # outage, fault, lignite
    assert score("Coalition agrees budget") == 0  # "coal" inside "Coalition" must not count
    assert score("Coal exit delayed") == 1


def test_shortlist_fills_to_total_with_negatives():
    items = [{"url": f"u{i}", "title": "Power plant outage", "date": f"2026-0{i}-01"}
             for i in range(1, 4)]  # fmt: skip
    items += [{"url": f"n{i}", "title": "Electricity market news", "date": "2026-05-01"}
              for i in range(10)]  # fmt: skip
    items.append(dict(items[0]))  # duplicate URL is listed once
    out = shortlist(items, n_event=5, n_neg=2, seed=0)
    assert [i["candidate"] for i in out] == ["event"] * 3 + ["negative"] * 4
    assert out[0]["date"] == "2026-03-01"  # ties: newest first


def test_article_text_keeps_prose_only():
    html = "<nav><p>Menu</p></nav><article><p>short</p><p>" + "x" * 50 + "</p></article>"
    assert article_text(html) == "x" * 50
