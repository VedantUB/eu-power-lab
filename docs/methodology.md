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
- Schema: to be frozen after labelling (asset, fuel, event type, MW, start, end, planned, cause).
- Gold set and labelling rules (news):
  - has_event = y only for a concrete event affecting a named asset, the grid or the market at a stated or implied time (an outage, maintenance, closure or reserve move, grid or interconnector event, or market event such as a price spike). Policy plans, auctions announced for the future and reports are n.
  - Label the main event; record how many distinct events the text has.
  - MW: the capacity affected (lost), not the capacity remaining. If only remaining capacity is given and installed capacity is stated, write installed minus remaining in the notes.
  - Dates: as stated (local date); blank if not stated. An open-ended end is blank.
  - Blank always means "not stated in the text". Never fill a field from outside knowledge.
- Reporting: (a), (b) and the news-and-negatives slice are reported separately, never pooled. Only aggregates are shown; no message text, names or excerpts.
- Metrics (precision, recall, hallucination rate) and how they are computed:
- Cross-check with ENTSO-E records:
