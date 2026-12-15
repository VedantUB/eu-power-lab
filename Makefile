# Every recipe is a plain `uv run ...` or `echo` command, so it works the same in
# Windows cmd and in a Unix shell. Run `make <target>` from the repo root.
# A leading `-` lets make continue if that command fails (the ENTSO-E API is often down).

.PHONY: setup data features backtest battery collect label extract evaluate report test lint guide

setup:      ## create .venv with Python 3.11 and install all dependencies
	uv sync
	uv run playwright install chromium

data:       ## File Library history + API refresh of the current year, checks, hourly panel
	uv run python -m eupl.data.fms
	-uv run python -m eupl.data.download
	uv run python -m eupl.data.fms_checks
	uv run python -m eupl.data.panel

features:
	@echo "features: not implemented yet"

backtest:   ## walk-forward backtests: baselines, then LEAR + LightGBM -> reports/, data/processed/forecasts/
	uv run python -m eupl.forecast.run_baselines
	uv run python -m eupl.forecast.run_models

battery:    ## battery backtest on the saved forecasts -> reports/tables/battery_*.csv, figures
	uv run python -m eupl.battery.run_battery

collect:    ## Part B texts: EEX UMMs (<= 300 new per run) and the 60-item news shortlist
	uv run python -m eupl.collect.eex_umm
	uv run python -m eupl.collect.news

label:      ## hand-label the news items (resumable)
	uv run python -m eupl.eval.label

extract:    ## LLM extraction, prompts v1 and v2, all three Part B tasks (cached, resumable)
	uv run python -m eupl.extract.run --version extract_v1
	uv run python -m eupl.extract.run --version extract_v2 --split test

evaluate:   ## Part B metrics and dev error table, ENTSO-E cross-check -> reports/tables/partb_*.csv
	uv run python -m eupl.eval.evaluate
	uv run python -m eupl.eval.crosscheck

report:
	@echo "report: not implemented yet"

test:
	uv run pytest

lint:       ## check style and likely bugs, then check formatting
	uv run ruff check src tests
	uv run ruff format --check src tests

guide:      ## compile the private project guide (notes/project_guide, gitignored) with Tectonic
	cd notes/project_guide && FONTCONFIG_FILE="$$PWD/fonts.conf" tectonic project_guide.tex
