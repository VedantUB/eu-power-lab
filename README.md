# eu-power-lab

Forecasting and market-intelligence tools for the German-Luxembourg (DE-LU) power market.

**Part A** forecasts next-day (day-ahead) hourly prices from information available before the 12:00 auction gate closure, tests the forecasts in a walk-forward backtest over 709 days (2025-01-01 to 2026-12-10) against naive baselines, and turns them into a 1 MW / 2 MWh battery schedule. **Part B** uses an LLM to extract outage and market events from text (EEX urgent market messages and news) into a fixed JSON schema, and measures accuracy and hallucination against structured and hand-labelled gold data. Phase 1 (this release, v0.1) is a complete minimum version; every number below comes from a file in `reports/` written by a script.

| Headline | Result |
|---|---|
| Price forecast (LEAR + LightGBM average) | rMAE **0.37**: MAE **15.0** vs 30.6 EUR/MWh for the naive "same hour yesterday" forecast |
| Battery dispatch on that forecast | **97.6 %** of perfect-foresight profit captured, vs 88.1 % on the naive forecast |
| LLM extraction (prompt v2) | **92.1 %** of messages with all fields correct (task a); **0 / 59** false positives on news without events |

![MAE by hour of day for all models](reports/figures/04_mae_by_hour.png)

## Part A results: price forecasts

Walk-forward backtest, 17,016 hours. rMAE = MAE relative to the naive D-7 forecast (same hour last week). `reports/tables/models_overall.csv`, `models_dm_pvalues.csv`.

| Model | MAE (EUR/MWh) | RMSE | rMAE |
|---|---|---|---|
| Naive D-1 (same hour yesterday) | 30.64 | 50.33 | 0.77 |
| Naive D-7 (same hour last week) | 39.91 | 63.43 | 1.00 |
| LEAR (24 hourly Lasso models, asinh-scaled) | 16.92 | 30.61 | 0.42 |
| LightGBM (one global gradient-boosted model) | 15.35 | 28.64 | 0.38 |
| **LEAR + LightGBM average** | **14.96** | **28.28** | **0.37** |

Diebold-Mariano tests on daily losses: both models beat both naive forecasts (p < 0.0001), LightGBM beats LEAR (p < 0.0001), and the average beats LightGBM (p = 0.0075).

**Information-set caveat.** TSO wind and solar day-ahead forecasts are fixed at 18:00 on D-1, after gate closure, so the backtest uses slightly better wind and solar inputs than a trader would have had. Perturbing them by the typical 18:00 → 08:00 revision raises MAE by 0.8 % (LEAR) and 2.4 % (LightGBM); without wind and solar inputs at all, rMAE would be 0.55-0.58 (`audit_sensitivity.csv`). The features are kept, with this caveat.

## Part A results: battery

1 MW / 2 MWh, 90 % round-trip efficiency, one cycle per day; each day is planned on the forecast and valued at actual prices (`battery_overall.csv`).

| Forecast used | Capture rate | EUR per MW per year | Days losing money |
|---|---|---|---|
| Perfect foresight | 100 % | 87,232 | 0 |
| Naive D-1 | 88.1 % | 76,847 | 15 |
| LEAR | 96.8 % | 84,457 | 2 |
| LightGBM | 97.2 % | 84,764 | 0 |
| **LEAR + LightGBM** | **97.6 %** | **85,119** | 1 |

Forecast accuracy and trading value are not the same thing: halving the MAE (30.6 → 15.0) adds only 9.5 points of capture, because a battery needs the right cheap and expensive hours, not exact price levels; the gap is largest in winter (naive 65.4 % vs average 93.6 %, `battery_by_season.csv`).

## Part B results: LLM extraction

Model gemini-3.5-flash-lite, temperature 0. Prompt v2 was written only from errors on a 30 % dev split; v1 and v2 are compared on the 70 % test split. The three tasks are never pooled (`reports/tables/partb_metrics.csv`).

| Task (test split) | v1 | v2 |
|---|---|---|
| (a) whole message as text, gold = its structured fields (216): all fields correct | 79.2 % | **92.1 %** |
| (b) remarks text only (122): valid schema answers | 23.8 % | **99.2 %** |
| (b) MW given where the remark states none (hallucination) | 3 / 87 | **0 / 87** |
| (b) MW found where the remark states it (recall) | 0 / 24 | 1 / 24 |
| News (60 hand-labelled, 59 without an event): false positives | 2 / 59 | **0 / 59** |

**The trade-off in (b):** v2's "null unless stated" rules removed MW hallucinations completely but made the model too cautious: it reports the event yet leaves MW empty in almost every remark that does state it. High precision, very low recall; the next prompt version has to recover recall without bringing hallucinations back. The single news item with events (a commissioning) was missed by both versions.

**Cross-check of the gold against ENTSO-E** (outage records, A80): 17.7 % of messages match overall, because ENTSO-E publishes no wind, solar or battery units for DE-LU; on the fuels it covers, 48.1 % match by unit name and period, and 24 of the 37 matches agree on MW lost within 5 % (`partb_entsoe_crosscheck.csv`).

## Data and licensing

- **ENTSO-E Transparency Platform** (prices, load, wind and solar forecasts, generation, outages): data © ENTSO-E, reused under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The data was aggregated (quarter-hours to hours) and transformed (features, forecasts, error statistics); only derived tables are published here.
- **Energy-Charts** (Fraunhofer ISE): one day of prices (2026-11-21) that ENTSO-E lacks, and price cross-checks; [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). **SMARD** (Bundesnetzagentur, CC BY 4.0) was evaluated as a backup source; no SMARD data is used in the published results.
- **EEX Transparency** urgent market messages: a small sample was collected politely for personal, non-commercial research, as EEX's terms allow; the texts and per-message labels are **not redistributed**. A production system would need EEX's licensed Transparency Data API. The repo contains only aggregate results and three clearly marked synthetic examples (`docs/examples/`).
- News items (Clean Energy Wire, Bundesnetzagentur, LEAG): not redistributed; only aggregate metrics are published.

Details: [docs/data_sources.md](docs/data_sources.md).

## Limitations and phase 2

- No fuel or carbon prices (TTF gas, EUA) as inputs: price-level shifts driven by fuel costs are learned only indirectly.
- Hourly, not 15-minute, products: since the 15-minute day-ahead switch (2025-10-01) a perfect-foresight battery earns 5.7 % more at 15-minute resolution (`battery_quarter_hour_upside.csv`).
- The TSO load forecast is biased (it over-forecasts midday load in spring), and the models inherit that bias.
- Part B: a small news set (60 items, only 1 with events, so news recall is not measurable); 8 of the 60 news labels were proposed by the AI assistant and confirmed by the labeller (recorded in the label file and `docs/decisions.md`); very low MW recall in task (b); one LLM provider; the stated/absent classing of remark fields is a heuristic.
- Phase 2: fuel and carbon inputs, 15-minute forecasts and dispatch, a larger news set with more event items, a prompt v3 written from a fresh dev split, and a second LLM provider.

## How to run

Requirements: [uv](https://docs.astral.sh/uv/) and GNU make (uv installs Python 3.11 itself).

```bash
cp .env.example .env   # then fill in ENTSOE_TOKEN, ENTSOE_USER, ENTSOE_PASSWORD (ENTSO-E), GEMINI_API_KEY (Part B)
make setup             # create .venv, install dependencies and Chromium (for the EEX collector)
make data              # ENTSO-E File Library history + API refresh, data checks, hourly panel
make backtest          # walk-forward backtests: baselines, LEAR, LightGBM -> reports/
make battery           # battery backtest on the saved forecasts
make collect           # Part B texts: EEX UMMs and news (kept local, never committed)
make label             # hand-label the news gold set (resumable)
make extract           # LLM extraction, prompts v1 and v2 (cached)
make evaluate          # Part B metrics and ENTSO-E cross-check
make test              # pytest
make lint              # ruff lint and format check
```

Settings are in `configs/default.yaml`.

## Repository layout

```
configs/            settings (zone, dates, paths, models, LLM)
src/eupl/data/      downloads (ENTSO-E API and File Library, Energy-Charts), checks, hourly panel
src/eupl/forecast/  information set (no look-ahead), features, baselines, LEAR, LightGBM, evaluation, audit
src/eupl/battery/   daily battery optimisation and backtest
src/eupl/collect/   polite text collection (EEX UMMs, news) and translation
src/eupl/extract/   Part B schema, tasks, prompts, extraction runner
src/eupl/eval/      labelling tool, metrics, evaluation, ENTSO-E cross-check
src/eupl/llm.py     the single LLM wrapper (provider switch, disk cache, retries, logging)
notebooks/          01-06 analysis notebooks (outputs committed)
reports/            result tables and figures written by the scripts
docs/               methodology, data sources, decision log, dev log
tests/              pytest suite
```

Notebooks: [01 data quality](notebooks/01_data_quality.ipynb) · [02 market EDA](notebooks/02_market_eda.ipynb) · [03 baselines](notebooks/03_baselines.ipynb) · [04 models](notebooks/04_models.ipynb) · [05 battery](notebooks/05_battery.ipynb) · [06 Part B extraction](notebooks/06_partb_extraction.ipynb)

Docs: [methodology](docs/methodology.md) · [data sources](docs/data_sources.md) · [decision log](docs/decisions.md) · [dev log](docs/devlog.md) · [project brief](docs/project_brief.md)

## Development notes

Scaffolding and code were written with AI coding assistance; the design decisions, alternatives and validation steps are documented in [docs/decisions.md](docs/decisions.md).
