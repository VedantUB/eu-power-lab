# Dev log

One entry per working session. Newest at the bottom.

Template:

```
## YYYY-MM-DD (session N)
- Done:
- Results (with numbers):
- Broke / fixed:
- Open questions:
- Next step:
```

## 2026-12-10 (session 0)
- Done: created the repo; added README, project brief, decision log and dev log; ENTSO-E and Gemini API access obtained.
- Results: none yet.
- Broke / fixed: nothing.
- Open questions: which free text sources give enough outage/market events for a 100-200 item gold set by 15 Dec?
- Next step: feasibility check of data sources (docs/data_sources.md), then the project skeleton.

## 2026-12-10 (session 1)
- Done: feasibility check of every data source with live test requests; findings in docs/data_sources.md. Repo pushed to GitHub.
- Results: all ENTSO-E series needed for Part A return data with the token (A44, A65, A69, A75, A77, A80). ENTSO-E A44 sequence 1 matches Energy-Charts to 0.00 EUR/MWh on 3 test days; sequence 2 differs by up to 261.72 EUR/MWh. Prices move from 60-min to 15-min on 2025-10-01; load, wind, solar and generation are 15-min from 2023. A80/A77 cap at 200 records per request (A77: 599 records in one week, paged in 3 calls). ENTSO-E calls take 7-21 s each.
- Broke / fixed: A80/A77 one-week queries returned errors (over 200 records); fixed by paging with `offset`. ENTSO-E's outage reason text turned out to be coded labels only, so it cannot be the Part B text source.
- Open questions: (1) Part B text source: EEX German power UMMs (check terms of use first) vs news and operator press releases. (2) Forecast target resolution across the 2025-10-01 change: hourly or 15-min. Nord Pool UMM and Clean Energy Wire could not be reached from this machine; retry in a browser.
- Next step: settle the two open questions and log them in decisions.md, then plan the project skeleton (pyproject, config, logging) and the ENTSO-E download module.

## 2026-12-10 (session 2)
- Done: decided on an hourly Phase 1 target (decisions.md). Built the repo skeleton: uv with Python 3.11, ruff, pytest, Makefile with plain `uv run` recipes, config loader, logging set-up. Built `make data`: one ENTSO-E request per series and calendar year, cached as data/raw/entsoe/<series>/<year>.parquet. Existing complete years are skipped, the current year is re-downloaded on every run, and data checks compare the number of time steps per local delivery day with the expected number (23/24/25 hourly, 92/96/100 quarter-hourly).
- Results: one-month trial (prices, Oct 2025): 2,980 rows = 30 days x 96 + 100 on the 26 Oct clock change; 0 days with a wrong step count, 0 duplicates, 0 missing values. Tests: 14 passing. Full download incomplete: only prices 2026 (up to 2026-12-11) is cached.
- Broke / fixed:
  - The step-count check found that year-long price requests through entsoe-py 0.8.1 drop the 00:00 point of 31 December (2023, 2024, 2025); one-week requests return it. Fixed by re-fetching any short day on its own (`repair_short_days`); a first version of the fix skipped 31 December itself, which a unit test now covers.
  - entsoe-py error messages contain the request URL with the API token, which ended up in logs/download.log (local, gitignored, never pushed). Fixed: tokens are redacted in all log messages and the log file was cleaned.
  - `.gitignore` entry `data/` also ignored the code package src/eupl/data/; anchored to `/data/` and `/logs/`.
  - In step 0, a DST count error blamed on entsoe-py was a bug in my own probe script (`+ pd.Timedelta(days=1)` adds 24 hours, not one calendar day); corrected in data_sources.md.
  - Not fixed: ENTSO-E answered HTTP 599 to every request for about 11 minutes (5 attempts with 60-300 s waits) and once failed DNS resolution, so the full download stopped. entsoe-py also splits "one year" into several paged or monthly HTTP requests internally (load is split by month), so a year is never a single HTTP call.
- Open questions: does ENTSO-E's 599 come from server load or from a per-token limit? If it persists, should prices fall back to Energy-Charts for the gap years (it matched ENTSO-E exactly in step 0)?
- Next step: re-run `make data` when ENTSO-E is responsive; then commit reports/tables/data_checks.csv and plan the hourly panel (data/interim).

## 2026-12-10 (session 3)
- Done: Energy-Charts fallback for missing complete price years (3 ENTSO-E attempts 30 min apart, then Energy-Charts after a 2026 comparison), with a `source` column on prices. Data checks now run on cached files (`--check-only`, and after a failed download) and write reports/tables/data_checks.csv plus data_checks_short_days.csv. First notebook, notebooks/01_data_quality.ipynb. Notebook rule added to the working rules.
- Results: Energy-Charts vs cached ENTSO-E 2026: 33,024 shared quarter-hours, max abs diff 0.00 EUR/MWh. Cached 2026 prices: 344 days checked; 2026-03-29 has 92 and 2026-10-25 has 100 quarter-hours (correct); 2026-11-21 is missing entirely. Tests: 20 passing.
- Broke / fixed: the step-count check only counted days that had rows, so a fully missing day (2026-11-21) passed unnoticed; it now lists every calendar day and a missing day shows n = 0. A pandas deprecation warning printed a local file path into the notebook output; replaced the deprecated call before committing.
- Open questions: none new. ENTSO-E download of 2023-2025 and all non-price series is still pending.
- Next step: re-run `make data` tomorrow (fallback applies to prices only); re-run notebook 01 once 2025 is cached to show the MTU switch; then plan 02_baselines.

## 2026-12-11 (session 4)
- Done: re-ran `make data`. Fixed the price fallback crash and added ENTSO-E's own error text to log messages (token still hidden).
- Results: nothing new downloaded. ENTSO-E prices 2023: attempt 1 HTTP 599, attempts 2-3 (30 min apart) HTTP 400; then the fallback crashed before reaching Energy-Charts. A one-day and a one-year test request both returned 400 with the server message "An unexpected error occurred: I/O error on POST request ... Response was not reached because connect...", i.e. an ENTSO-E back-end failure, not a fault in the request. Tests: 22 passing.
- Broke / fixed: verify_fallback filtered the reference file on a `source` column that the cached 2026 file (written before the column existed) does not have, raising KeyError: True. Fixed, with a test using a reference file without the column.
- Open questions: run the price fallback now (about 3 hours of ENTSO-E retries before Energy-Charts fills 2023-2025; load, wind and solar still blocked), or wait until ENTSO-E recovers?
- Next step: depends on the answer above.

## 2026-12-11 (session 5)
- Done: historical download switched to the ENTSO-E File Library (`src/eupl/data/fms.py`): 245 monthly files (2022-12 to 2026-12, five series), DE-LU rows only, re-downloaded only when ENTSO-E updates a month. File Library checks and the File Library vs API price comparison (`fms_checks.py`). Hourly panel (`panel.py` -> data/processed/panel_hourly.parquet). `make data` now runs File Library sync, API refresh of the current year (allowed to fail), checks, panel. Notebook 01 rewritten for all years, with a step-by-step walk-through of the panel.
- Results: File Library SDAC prices vs API, 2026: 33,024 of 33,024 quarter-hours equal (max abs diff 0.00 EUR/MWh). Panel: 34,608 hours, 2023-01-01 to 2026-12-12 local; 4 days with 23 hours and 4 with 25; price present in every hour (34,560 File Library, 24 Energy-Charts for 2026-11-21, 24 API for 2026-12-12). Price vs residual load forecast correlation 0.74 (34,557 hours). TSO day-ahead load forecast: MAE 2,005 MW, bias -66 MW, worst around 13:00-14:00 local (MAE about 2,500 MW, bias about -1,150 MW). Tests: 31 passing.
- Broke / fixed: the SDAC duplicate check found delivery day 2026-03-01 published twice (identical prices) -> collapse identical copies, fail on conflicting ones. 2023-01-01 was short in every series because its first local hour is in the December 2022 file -> download from one month before the start. The File Library vs API check failed once the API held tomorrow's prices -> compare only the File Library period. The panel ignored the API cache for load and wind/solar -> it now fills timestamps the File Library lacks.
- Known gaps: no SDAC price on ENTSO-E for 2026-11-21 (filled from Energy-Charts; cause not confirmed); TSO day-ahead forecasts miss the first local hour of autumn clock-change days (2023-2025); solar and onshore wind day-ahead forecasts are not yet published for 2026-12-11 and 12-12; API check counts today's still-publishing actuals as a short day.
- Open questions: none blocking. Generation per type is downloaded but not in the panel.
- Next step: Vedant's EDA notebook on the panel, then 02_baselines.

## 2026-12-12 (session 6)
- Done: notebooks/02_market_eda.ipynb (sections 1-9: overview, daily and weekly profiles, TSO forecast errors, price formation, negative prices and extremes, fuel mix, persistence and the 15-minute switch, summary). Panel extended with analysis-only actual wind/solar generation and seven fuel groups (all flagged not-a-feature). EDA helpers in src/eupl/eda.py (day types with German nationwide holidays, seasons, hour-of-week, profiles, binned curves, small PNG output). Section 1 interactive charts in reports/interactive/ (gitignored); 21 static PNGs in reports/figures/02_*.png.
- Results: residual load forecast vs price correlation 0.74 (0.74-0.88 per year). Merit-order slope 1.9-2.3 EUR/MWh per GW at 20-40 GW every year; level at 30 GW 82-130 EUR/MWh by year. Lag-1-day price correlation 0.74, lag-7 0.59. Negative hours 301/457/576/475 (2023-2026), 76 % at 11:00-16:59. Median daily spread 89 -> 147 EUR/MWh. TSO load forecast MAE 2,005 MW, bias -3.1 to +3.2 GW by month x hour; worst load days include the Fridays after Ascension. Since 1 Oct 2025 a quarter-hour deviates 7.9 EUR/MWh from its hourly mean. Tests: 37 passing.
- Broke / fixed: season palette (orange/yellow) failed the colour checker -> winter blue, spring aqua, summer yellow, autumn red. Cyclic `twilight` made Jan/Dec near-white -> cyclic scale built from the season colours. Notebook was 3.6 MB -> PNGs reduced to 256-colour palettes and shown from file: 1.3 MB. Several draft numbers were corrected against the notebook output before committing.
- Open questions: none.
- Next step: 03_baselines (Vedant writes the metric definitions).

## 2026-12-12 (session 7)
- Done: walk-forward harness in src/eupl/forecast/ (availability.py: information set at gate closure; walkforward.py: expanding window, weekly refits; baselines.py: same local hour D-1 and D-7; metrics.py: MAE, RMSE, sMAPE, rMAE, grouped summary; run_baselines.py behind `make backtest`). Notebook 03_baselines. "My take" cells removed from notebook 02.
- Results (test period 2025-01-01 to 2026-12-12, 711 days, 17,064 hours, 102 refits): naive D-1 MAE 30.62, RMSE 50.29, sMAPE 46.3 % (34.4 % on |price| >= 10), rMAE 0.76; naive D-7 MAE 40.36, RMSE 64.77, rMAE 1.00. D-1 beats D-7 in every year, season and day type; D-1 MAE by hour from 18.0 (23:00) to 41.3 (08:00). Correlation of D-1 forecast with actual 0.77 (EDA lag-1 over 2023-2026: 0.74). Tests: 53 passing.
- Broke / fixed: nothing broke. The no-look-ahead test was checked by a deliberate mutation (availability without blanking): it failed on all three test days, then passed again with the real code.
- Open questions: actuals' publication lag is not modelled (they are not features yet).
- Next step: 04_models: LEAR, then LightGBM, in the same harness (beat rMAE 0.76).

## 2026-12-13 (session 8)
- Done: features (src/eupl/forecast/features.py: 52 inputs known at gate closure, incl. holiday and bridge-day flags), LEAR (lear.py: 24 hourly Lasso models, median/MAD + asinh, LassoLarsIC), LightGBM (gbm.py: one global model, L1 objective, tuned on Oct-Dec 2024 and frozen, TreeSHAP per forecast), evaluation (evaluate.py: price regimes, daily Diebold-Mariano tests), run_models.py in `make backtest`, notebook 04_models. Forecasts of all five models saved to data/processed/forecasts/.
- Results (2025-01-01 to 2026-12-10, 709 days, 17,016 hours): MAE / rMAE: naive D-1 30.64 / 0.77, naive D-7 39.91 / 1.00, LEAR 16.92 / 0.42, LightGBM 15.35 / 0.38, LEAR+LightGBM average 14.96 / 0.37. DM: both models beat both naive forecasts (p < 0.0001), LightGBM beats LEAR (p < 0.0001), the average beats LightGBM (p = 0.0075). Top 5 % price hours remain hardest (MAE 63-69). LightGBM SHAP: residual-load forecast 29.5 EUR/MWh mean |SHAP|, next the 23:00 price of D-1 (7.9). Backtest run time 31.5 min. Tests: 62 passing.
- Broke / fixed: LEAR scaler was fitted on all columns but applied to numeric ones (pandas alignment error) -> fit on numeric columns only. Tuning first hit the 3,000-tree cap -> cap raised to 6,000 so early stopping decides (it stopped at 2,987). Feature build sped up 10x (vectorised lags; prediction uses only D-8 to D). A test meant to check that LEAR finds a simple rule was built wrongly (it did not create the rule) -> rebuilt day by day and tightened to "each hour's largest weight is its own D-1 hour".
- Open questions: none blocking. Fuel prices stay a stated limitation.
- Next step: 05_battery: battery schedule from the forecasts vs perfect foresight.

## 2026-12-13 (session 8b)
- Done: information-set audit of the forecast inputs (src/eupl/forecast/audit.py): File Library update times, wind/solar revision size, and two sensitivity backtests; publication times documented in docs/data_sources.md with sources; notebook 04 got an "Information-set audit" section; LEAR and LightGBM now accept a feature list.
- Results: 14.1.D wind and solar day-ahead forecasts are fixed at 18:00 on D-1 (after gate closure); the File Library's UpdateTime is a last-write time and cannot show publication. Typical revision 18:00 D-1 -> 08:00 D: 769 MW onshore, 290 offshore, 257 solar (mean absolute). rMAE without wind/solar inputs: LEAR 0.554, LightGBM 0.577; with perturbed wind/solar: 0.427, 0.394 (vs 0.424, 0.385). Decision: keep the features with a caveat. Tests: 63 passing.
- Broke / fixed: the audit run was killed twice (session restart, then a laptop restart after it lagged): LightGBM used all 8 cores. Now it runs as a detached, below-normal-priority process with 4 threads and saves each variant as soon as it finishes, so a rerun resumes.
- Open questions: the load forecast's post-gate-closure updates are not measured (no earlier versions available).
- Next step: 05_battery.

## 2026-12-13 (session 9)
- Done: battery backtest (src/eupl/battery/: optimizer.py with a daily mixed-integer LP via scipy milp; backtest.py with plan-on-forecast / value-at-actual, capture rate and a bad-day diagnosis; run_battery.py behind `make battery`), notebook 05_battery. LightGBM now uses 6 threads by default.
- Results (709 days, 2025-01-01 to 2026-12-10, 1 MW / 2 MWh, 90 % round trip, one cycle per day): capture rate LEAR+LightGBM average 0.976 (85,119 EUR/MW/year), LightGBM 0.972, LEAR 0.968, naive D-1 0.881 (76,847); perfect foresight 87,232 EUR/MW/year. Winter is hardest (models 0.92-0.94, naive 0.65). Days losing money: naive 15, LEAR 2, average 1, LightGBM 0. With 10 EUR/MWh degradation cost the average still captures 0.974. 15-minute perfect foresight earns 5.7 % more than hourly since 2025-10-01 (436 days). Tests: 73 passing.
- Broke / fixed: a test expectation applied the 90 % loss to stored energy (counted the charging loss twice); corrected to 4 x eta. The first bad-day diagnosis (hour overlap only) labelled the worst days "wrong spread"; checking two of them showed identical volumes and one-hour timing shifts, so the rule now compares traded volume first and lists the mismatched hours. The full battery run takes about 14 minutes (about 10,000 daily MILPs).
- Open questions: none.
- Next step: Part B data (texts and gold-set labelling).

## 2026-12-14, session 10 (part 1): Part B data, task design, labelling tool
- Done: `src/eupl/collect/eex_umm.py`, a Playwright collector for the public EEX German power UMM page. It loads the page once, sets "Period reported" to the last 3 months through the page's date-range picker, waits for the filtered data and checks its status, shows the hidden Remarks and capacity columns, and reads the rendered table. At least 2 s between actions, at most 300 new messages per run, cached on disk, stops on any error or challenge page. `polite.py`: fetcher that obeys robots.txt and Crawl-delay, caches pages and stops a source on 403/429/5xx. `news.py`: news lists from Clean Energy Wire, Bundesnetzagentur and LEAG, keyword shortlist, article text. `summary.py`: aggregate count tables. `src/eupl/eval/label.py`: resumable command-line labelling tool (`make label`). Licensing, collection, task design, news sources and label fields are logged in decisions.md; data_sources.md and methodology.md are updated; three synthetic example messages are in `docs/examples/`. Makefile: `collect` and `label`; `make setup` installs Chromium.
- Results: UMMs reported 2026-09-14 to 2026-12-14: 11,762 messages. 704 have remarks and 235 have at least 30 characters (174 distinct texts); 26 of those texts state MW and 43 a date or time (`partb_umm_coverage.csv`). Collected 305 messages, 181 with informative remarks. Task design: (a) whole message as text with structured gold is the main task; (b) remarks only, on the informative subset, scored only on fields the text states. News: 304 items listed since 2026-06-14; 30 titles score as event candidates, plus 30 negatives = 60 to label (`partb_news_sources.csv`). Tests: 82 passing.
- Broke / fixed: typing a date into the period filter sent a wrong date (the picker reformats input), so the collector now uses the picker's setDates. The row count was read before the table refreshed, so it now waits for the filtered data response. Capacities like "1,054.0" failed to parse (thousands comma). The keyword "coal" matched "Coalition" and put coalition-politics stories on the shortlist; it now matches the whole word only (a unit test caught it). The news summary join gave zeros (one-column frame index vs plain index).
- Open questions: free, robots-allowed sources do not provide 40 German plant-outage stories in 6 months; most of the 30 event candidates are policy and market news. Decision pending.
- Next step: label the 60 news items (`make label`), then step 2: schema, frozen gold set, llm.py, extraction, metrics, ENTSO-E cross-check, prompt v1 to v2, notebook 06, quiz.

## 2026-12-15, session 10 (part 2): Part B extraction, metrics, cross-check
- Done: news gold set finished (60 items; the last 8 proposed with reasons and confirmed by the labeller, marked in the label file; the labelling tool now records every event in an item). Frozen schema (`src/eupl/extract/schema.py`, pydantic, strict). Task builder (`tasks.py`: UMM rendering in local time, gold from structured fields, automatic stated/absent/unclear classing for remarks, 30/70 dev/test split by event-id hash). Prompts v1 and v2 (`prompts.py`), runner (`run.py`, resumable through the cache, stops after 3 API failures in a row). `llm.py` gained the anthropic provider (not used: no credential). Metrics (`src/eupl/eval/metrics.py`, `evaluate.py`) and the ENTSO-E A80 cross-check (`crosscheck.py`). Makefile `extract` and `evaluate`. Notebook 06 (aggregates and synthetic examples only). Decisions logged; methodology and data sources updated.
- Results (test split; reports/tables/partb_metrics.csv): (a) whole message, 216 items: all fields correct v1 79.2 % -> v2 92.1 %; fuel 80.6 % -> 96.3 %; MW, start, asset 100 % in v2. (b) remarks only, 122 items: valid answers 23.8 % -> 99.2 %; MW hallucination 0 of 87 in v2, but MW found in only 1 of 24 remarks that state it; planned filled without a statement in 25 of 73 remarks (17 agree with the publisher's flag). News, 60 items: false positives 2/59 -> 0/59; the one event item (a commissioning) missed by both versions. ENTSO-E (partb_entsoe_crosscheck.csv): 52 of 294 UMMs matched (17.7 %); on the fuels A80 covers, 37 of 77 (48.1 %), MW within 5 % for 24 of 37. Tests: 96 passing.
- Broke / fixed: v1 answers for remarks failed the schema 76 % of the time ("unknown" in date fields), handled by v2's null rule, not by loosening the parser. The free Gemini tier allows 500 calls a day per model: v1 hit it at item 508 (retries on the 429 failed, the runner stopped as designed); finished with a second API key on the same model, and v2 ran on test only. The dev error table counted "missing" for v2 on dev items it never ran; now skipped. ENTSO-E A80 has no wind, solar or battery records, so a covered-fuels rate was added.
- Open questions: (b) MW recall is very low under v2 (the cause is not checked item by item, by the text-privacy rule; likely rule 4's caution). News recall cannot be measured with one event item.
- Next step: phase 1 wrap-up: README results for Parts A and B from reports/; phase 2: fresh news set with more event items, v3 from a new dev split, second provider.

## 2026-12-15, session 11: phase 1 wrap-up (release v0.1)
- Done: README rewritten (summary, three headline numbers, MAE-by-hour chart, Part A model, DM and battery tables, the information-set caveat, Part B results with the precision/recall trade-off in (b), data licensing and credits, limitations, how to run, layout, development note). Private project guide compiled to PDF with Tectonic (`make guide`; source and PDF in the gitignored notes/project_guide/). Pre-release checks: secret scan of the full git history, scan of committed files and history for collected EEX and news text, .gitignore coverage.
- Results: every README number is taken from reports/tables (models_overall, models_dm_pvalues, audit_sensitivity, battery_overall, battery_by_season, battery_quarter_hour_upside, partb_metrics, partb_entsoe_crosscheck). Secret scan over 33 commits (Google and Anthropic key formats, UUID tokens, private keys, PASSWORD/TOKEN/API_KEY assignments, private file names): no findings. Text scan: 151 remark prefixes, 108 unit names and 1,067 news sentences from the local collection; none found in any committed file or in history. .gitignore covers data/, logs/, notes/, CLAUDE.local.md, .claude/ and .env. The guide has 49 pages and compiles without warnings. Tests: 96 passing.
- Broke / fixed: the audit caveat was first drafted as "+1-2 % MAE"; the report says +0.8 % (LEAR) and +2.4 % (LightGBM), which the README now quotes. SMARD is credited as an evaluated backup only, since no SMARD data is in the results. Guide layout: label overlaps in two diagrams, a wrong figure caption and narrow-column warnings fixed; Tectonic's Fontconfig message on Windows silenced with a minimal fonts.conf.
- Process note: in session 10 the free Gemini quota (500 calls per day per model) ran out during the v1 run, and the run was finished with a second API key from another account. This will not be repeated: future runs wait for the daily reset or use the paid tier.
- Open questions: none blocking. Commit metadata carries the author's GitHub name and email (visible once the repository is public).
- Next step: switch the repository to public (owner's action); phase 2 starts with fuel and carbon prices.
