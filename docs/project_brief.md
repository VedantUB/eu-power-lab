# Project brief

## Goal
Build two connected tools for the German-Luxembourg (DE-LU) power market that a trading desk would find useful:

- **Part A:** a day-ahead price forecast, tested honestly with a walk-forward backtest, and turned into a battery trading result.
- **Part B:** an LLM pipeline that turns unstructured outage and market text into structured data, with measured accuracy.

Later, Part B's output (for example, MW of unplanned outages) becomes a feature in Part A.

## Market and period
- Bidding zone: DE-LU.
- Period: 2023-01-01 to the latest available date.
- Test period for the backtest: 2025-01-01 onward. Models never see test data during fitting.

## Data (free, public)
- ENTSO-E Transparency Platform REST API (token required): day-ahead prices, load and load forecast, wind and solar actuals and day-ahead forecasts, generation-unit unavailability.
- Energy-Charts API (Fraunhofer ISE) and SMARD (Bundesnetzagentur): backup and cross-check sources.
- Market and outage text for Part B: sources chosen in docs/data_sources.md.

## Phases

| Phase | Part A | Part B | Target date |
|---|---|---|---|
| 1. Minimum version | Clean panel with quality checks; baselines (same hour yesterday, same hour last week); one LightGBM model in a walk-forward test; battery P&L as % of perfect foresight | 100-200 texts; LLM extraction into a fixed JSON schema; precision, recall and hallucination rate against a hand-labelled gold set, cross-checked with ENTSO-E records where they match | 16 Dec 2026 |
| 2. Improvements | Better features (lags, calendar, residual load); model comparison table; error analysis in R | Prompt iterations with scores tracked per version; outage MW as a forecast feature | 4 Jan 2027 |
| 3. Extensions | Small dashboard; stress test with synthetic data | Daily market brief; weekly market notes; a small agent that answers "why did prices move yesterday?" using the repo's tools | Feb 2027 |

## Key design rules
- **No look-ahead:** every feature must be known before day-ahead gate closure (12:00 CET on D-1).
- **Beat the baselines:** a model only counts if it beats the naive baselines on the same test period.
- **Reproducible numbers:** every figure in the README comes from a file in reports/ produced by a script.
- **Battery set-up (Phase 1):** 1 MW / 2 MWh, 90% round-trip efficiency, one cycle per day, schedule from the forecast, compared with perfect foresight.

## Phase 1 headline numbers to produce
1. Forecast MAE vs both baselines on the 2025-26 test period, overall and by hour of day.
2. Battery P&L capture rate (% of perfect-foresight P&L).
3. Part B extraction precision, recall and hallucination rate.
