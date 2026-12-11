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

## Target
- **Phase 1:** the hourly SDAC day-ahead price (23, 24 or 25 values per local delivery day). Before 2025-10-01 the auction cleared per hour; from 2025-10-01 it clears per quarter-hour, and the four quarter-hour prices of each hour are averaged.
- **Phase 2:** a 15-minute model on post-switch data.

## Data (free, public)
- **History: ENTSO-E File Library** (monthly CSV extracts, Transparency Platform login): day-ahead prices, total load and day-ahead load forecast, day-ahead wind and solar forecasts, actual generation per type. Only DE-LU rows are kept; a month is downloaded again when ENTSO-E updates it.
- **Daily updates: ENTSO-E REST API** (token): refreshes the current year only, because long API requests proved unreliable.
- **Price fallback: Energy-Charts** (Fraunhofer ISE): used only for prices that ENTSO-E does not have, after matching ENTSO-E on 2026; every price row carries a `source` column. Currently one day: 2026-11-21.
- **Market and outage text for Part B:** EEX Transparency German power UMMs plus hand-collected news and press releases (see docs/data_sources.md).
- All inputs are combined into an hourly panel, `data/processed/panel_hourly.parquet` (UTC index, local calendar columns).

## Models (Part A)
1. **Naive baselines:** same hour yesterday, same hour last week.
2. **LEAR:** a Lasso-regularised linear autoregressive model, the open benchmark of Lago, Marcjasz, De Schutter and Weron (2021), *Forecasting day-ahead electricity prices: A review of state-of-the-art algorithms, best practices and an open-access benchmark*, Applied Energy 293.
3. **LightGBM:** gradient-boosted trees on the same inputs.

Every model runs in the same walk-forward backtest and only counts if it beats the baselines on the same test period.

**Known Phase 1 limitation:** no fuel prices. Gas (TTF) and carbon (EUA) prices drive much of the price level in thermal hours and are not in the Phase 1 inputs. They are the first Phase 2 upgrade, together with a correction for the bias of the TSO day-ahead load forecast (it over-forecasts by about 1,150 MW around midday; notebook 01).

## Notebooks
Each analysis step has a numbered notebook in notebooks/: `01_data_quality`, `02_market_eda`, `03_baselines`, `04_models` (LEAR, then LightGBM), `05_battery`, `06_partb_extraction`. Final numbers come from scripts in src/; notebooks explain and explore.

## Phases

| Phase | Part A | Part B | Target date |
|---|---|---|---|
| 1. Minimum version | Hourly panel with quality checks; naive baselines; LEAR and LightGBM in a walk-forward test; battery P&L as % of perfect foresight | 100-200 texts; LLM extraction into a fixed JSON schema; precision, recall and hallucination rate against a hand-labelled gold set, cross-checked with ENTSO-E records where they match | 16 Dec 2026 |
| 2. Improvements | Fuel prices (TTF gas, EUA carbon); TSO load-forecast bias correction; 15-minute model; model comparison table; error analysis in R | Prompt iterations with scores tracked per version; outage MW as a forecast feature | 4 Jan 2027 |
| 3. Extensions | Small dashboard; stress test with synthetic data | Daily market brief; weekly market notes; a small agent that answers "why did prices move yesterday?" using the repo's tools | Feb 2027 |

## Phase 1 schedule

| Day | Work |
|---|---|
| 12 Dec 2026 | Market EDA (02) and naive baselines (03) |
| 13 Dec 2026 | LEAR and LightGBM (04) |
| 14 Dec 2026 | Battery (05) and Part B data (texts, gold-set labelling) |
| 15 Dec 2026 | Part B extraction and evaluation (06) |
| 16 Dec 2026 | README with results; tag `v0.1` |

## Key design rules
- **No look-ahead:** every feature must be known before day-ahead gate closure (12:00 CET on D-1). Only day-ahead forecasts are inputs; actuals (load, generation) are for analysis only.
- **Beat the baselines:** a model only counts if it beats the naive baselines on the same test period.
- **Reproducible numbers:** every figure in the README comes from a file in reports/ produced by a script.
- **Battery set-up (Phase 1):** 1 MW / 2 MWh, 90% round-trip efficiency, one cycle per day, schedule from the forecast, compared with perfect foresight.

## Phase 1 headline numbers to produce
1. Forecast MAE of LEAR and LightGBM vs both baselines on the 2025-26 test period, overall and by hour of day.
2. Battery P&L capture rate (% of perfect-foresight P&L).
3. Part B extraction precision, recall and hallucination rate.
