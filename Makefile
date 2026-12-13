# Every recipe is a plain `uv run ...` or `echo` command, so it works the same in
# Windows cmd and in a Unix shell. Run `make <target>` from the repo root.
# A leading `-` lets make continue if that command fails (the ENTSO-E API is often down).

.PHONY: setup data features backtest battery extract evaluate report test lint

setup:      ## create .venv with Python 3.11 and install all dependencies
	uv sync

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

extract:
	@echo "extract: not implemented yet"

evaluate:
	@echo "evaluate: not implemented yet"

report:
	@echo "report: not implemented yet"

test:
	uv run pytest

lint:       ## check style and likely bugs, then check formatting
	uv run ruff check src tests
	uv run ruff format --check src tests
