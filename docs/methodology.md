# Methodology

_Filled in as each part is built._

## Part A: price forecast and backtest
- Target:
- Features (and when each is known relative to gate closure):
- Baselines:
- Model:
- Walk-forward scheme:
- Metrics:
- Battery strategy:

## Part B: text extraction
- Sources: German power UMMs from the public EEX Transparency page (last 3 months, 305 messages) and 60 news items (Clean Energy Wire, Bundesnetzagentur, LEAG). Details and licence: data_sources.md.
- Tasks: (a) the whole UMM rendered as text, with the structured fields as gold; (b) the remarks text only (informative subset), scored only on fields the text states; news, against hand labels.
- Schema (frozen 2026-12-15, schema_v1): `{has_event, events: [{event_type, asset, fuel, capacity_mw, start, end, planned, cause}]}`; null = not stated; local times; capacity_mw = capacity lost. Answers are validated strictly; an invalid answer counts as no prediction.
- Gold set and labelling rules (news):
  - has_event = y only for a concrete event affecting a named asset, the grid or the market at a stated or implied time (an outage, maintenance, closure or reserve move, grid or interconnector event, or market event such as a price spike). Policy plans, auctions announced for the future and reports are n.
  - Label every distinct event in the text, one record each.
  - MW: the capacity affected (lost), not the capacity remaining. If only remaining capacity is given and installed capacity is stated, write installed minus remaining in the notes.
  - Dates: as stated (local date); blank if not stated. An open-ended end is blank.
  - Blank always means "not stated in the text". Never fill a field from outside knowledge.
- Reporting: (a), (b) and the news-and-negatives slice are reported separately, never pooled. Only aggregates are shown; no message text, names or excerpts.
- Model and prompts: gemini-3.5-flash-lite, temperature 0, every call cached on disk. Prompt v1 states the task and schema only; v2 adds one rule per error kind counted on the dev split (30 % of UMMs, by event-id hash). v1 vs v2 is compared on the test split; news is never used for prompt writing.
- Metrics:
  - (a): per-field accuracy (MW within 1 MW or 1 %, times to the minute, asset by normalised name) and all-fields-correct rate.
  - (b): each field of each remark is classed automatically as stated, absent or unclear; accuracy on stated fields, hallucination rate (a value given) on absent fields, precision on filled fields; unclear fields are not scored; dates compared by day.
  - News: item recall on the event items, false-positive rate on the negatives, events paired greedily by asset/fuel/MW, field accuracy and hallucination on paired events.
  - Every number is stored with its numerator and denominator (reports/tables/partb_metrics.csv).
- Cross-check with ENTSO-E records: each UMM is matched to an ENTSO-E A80 generation-unit unavailability record by unit name and overlapping period, and MW lost is compared (within 5 %). Rates are reported overall and on the fuels ENTSO-E publishes for DE-LU (no wind, solar or battery records exist in A80); reports/tables/partb_entsoe_crosscheck.csv.
