# Decision log

One entry per decision. Newest at the bottom.

Template:

```
## YYYY-MM-DD: <short title>
- Decision:
- Alternatives considered:
- Why:
- Revisit when:
```

## 2026-12-10: Market and scope
- Decision: DE-LU bidding zone, 2023 to now, backtest on 2025 onward.
- Alternatives considered: GB (N2EX / EPEX GB), France, Nordics; Indian IEX data (already analysed in an earlier project).
- Why: DE-LU is Europe's largest and most liquid power market, with free, detailed public data (prices, load, wind and solar forecasts, outages).
- Revisit when: adding cross-border features or a second market.

## 2026-12-10: One repo, two connected parts
- Decision: forecasting (Part A) and LLM text extraction (Part B) live in one repo; Part B's output later becomes a Part A feature.
- Alternatives considered: two separate projects.
- Why: shared data layer and one coherent story; less duplicated setup.
- Revisit when: never, unless Part B grows into a separate product.

## 2026-12-10: Price source for the forecast target
- Decision: ENTSO-E A44, classification sequence 1 only, is the day-ahead price for DE-LU. Energy-Charts is the independent cross-check; SMARD is the fallback.
- Alternatives considered: Energy-Charts as the main source (no key, simpler JSON); keeping both A44 sequences.
- Why: sequence 1 matched Energy-Charts to 0.00 EUR/MWh on three test days (2023-06-30, 2025-09-29, 2025-10-02); sequence 2 differed by up to 261.72 EUR/MWh, so it is a different product. ENTSO-E is the official transparency source and serves all the other inputs, so one parser covers everything.
- Revisit when: ENTSO-E changes the A44 layout, or the cross-check stops matching.

## 2026-12-10: Phase 1 forecast target at hourly resolution
- Decision: Phase 1 forecasts the hourly DE-LU day-ahead price (23, 24 or 25 values per delivery day). From 2025-10-01 the target is the mean of the four quarter-hour SDAC prices in each hour. How the 15-minute fundamentals (load, wind, solar) are brought to hourly is decided in the features step. A 15-minute model on post-switch data is a Phase 2 extension.
- Alternatives considered: a 15-minute target for the whole period, with each pre-switch hourly price repeated across its four quarter-hours.
- Why (trade-off):
  1. Hourly gives one consistent target over all of 2023-2026, so the model trains on about 3 years of real prices; a 15-minute target has only about 14 months of true quarter-hour prices.
  2. The cost: hourly averaging hides the intra-hour price shape since October 2025, which is real value a battery could capture, so the capture rate is a conservative lower bound.
  3. Hourly matches the Phase 1 battery set-up (one cycle a day, hourly schedule) and keeps the baselines and the backtest simple; 15-minute becomes worth it once there is enough post-switch history to train on.
- Revisit when: Phase 2, or when about 18 months of post-switch quarter-hour data exist.

## 2026-12-10: Part B text sources
- Decision: the main source is EEX Transparency German power UMMs (REMIT inside-information messages with free-text reason and remarks), subject to EEX's terms of use. The second source is hand-collected news articles and operator press releases about German plant outages and market events.
- Alternatives considered: ENTSO-E A80 reason text (only coded labels such as "Other"); Nord Pool UMM (mostly Nordic assets, not reachable in the check); LLM-generated texts (rejected: the model would be scored on text it wrote itself).
- Why: UMMs are written by plant operators, cover the same units as ENTSO-E A80, and so allow a structured cross-check. News adds messier, less formal text, which is a fairer test of extraction.
- Revisit when: EEX's terms forbid automated collection (then collect UMMs by hand from the public page), or the two sources give fewer than 100 usable items.
