# eu-power-lab

Forecasting and market-intelligence tools for the German-Luxembourg (DE-LU) power market.

**Status:** work in progress. Phase 1 (minimum version) is in progress; results will appear here once scripts produce them.

## What this repo does

**Part A: day-ahead price forecasting and battery dispatch**
- Builds a clean hourly / 15-minute dataset of DE-LU day-ahead prices, load and renewable generation from public sources.
- Forecasts next-day prices and tests the forecast with a walk-forward backtest against naive baselines (same hour yesterday, same hour last week).
- Turns the forecast into a simple battery schedule and reports how much of the perfect-foresight profit it captures.

**Part B: structured data from market text**
- Extracts outage and market events (asset, country, fuel, MW, start, end, planned or unplanned) from free text into a fixed schema using an LLM.
- Measures extraction quality (precision, recall, hallucination rate) against a hand-labelled gold set and cross-checks against ENTSO-E structured outage records.

## Results

_To be filled from `reports/` once Phase 1 is complete._

## Data sources

See [docs/data_sources.md](docs/data_sources.md).

## How to run

Requirements: [uv](https://docs.astral.sh/uv/) and GNU make. uv installs Python 3.11 itself.

```bash
cp .env.example .env   # then fill in ENTSOE_TOKEN, ENTSOE_USER, ENTSOE_PASSWORD (ENTSO-E), GEMINI_API_KEY (Part B)
make setup             # create .venv and install dependencies
make data              # ENTSO-E File Library history + API refresh, data checks, hourly panel in data/processed
make collect           # Part B texts: EEX UMMs (Playwright) and news; kept local, never committed
make label             # hand-label the news gold set (resumable)
make extract           # LLM extraction, prompts v1 and v2 (needs GEMINI_API_KEY; cached)
make evaluate          # Part B metrics and ENTSO-E cross-check -> reports/tables/partb_*.csv
make test              # run the test suite
make lint              # ruff lint and format check
```

Settings (bidding zone, dates, paths) are in `configs/default.yaml`.

## Documentation

- [Project brief](docs/project_brief.md): goals, scope and phases
- [Methodology](docs/methodology.md)
- [Decision log](docs/decisions.md): what was chosen, the alternatives, and why
- [Dev log](docs/devlog.md): progress by session
