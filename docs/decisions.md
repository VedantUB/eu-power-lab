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

## 2026-12-10: Energy-Charts as fallback for missing price years
- Decision: if ENTSO-E still fails for a complete year of prices after 3 attempts spaced 30 minutes apart (about an hour), fill that year from the Energy-Charts API. Each price row has a `source` column (`entsoe` or `energy_charts`). Energy-Charts is used only after it matches the cached ENTSO-E prices for 2026 on every timestamp (tolerance 0.01 EUR/MWh); the comparison is written to reports/tables/price_source_check.csv. Load, wind, solar and their forecasts stay ENTSO-E only. The current year never falls back: if its refresh fails, the cached copy is kept.
- Alternatives considered: keep retrying ENTSO-E only (blocks Phase 1 on an unreliable API); SMARD (weekly files, more requests); using Energy-Charts for everything (it is a secondary aggregator, and ENTSO-E is the official source for the other series).
- Why: in the feasibility check Energy-Charts matched ENTSO-E sequence 1 exactly (0.00 EUR/MWh) on three days, and on all 33,024 shared quarter-hours of 2026. It returns a full year in one request in 4-16 s. The source column keeps the origin of every row visible to later steps.
- Revisit when: ENTSO-E becomes reliable again (re-download those years from ENTSO-E), or the 2026 comparison stops matching.

## 2026-12-11: Historical data from the ENTSO-E File Library
- Decision: download 2023-to-now history from the ENTSO-E File Library (monthly CSV extracts, DE-LU rows kept) instead of the REST API; keep the API for daily refreshes of the current year. `make data` runs: File Library sync, API refresh (allowed to fail), checks, panel.
- Alternatives considered: keep retrying the REST API (down for hours, drops points and days on long requests); Energy-Charts for everything (secondary source, prices only verified).
- Why: one file per dataset and month, 245 files in 6 minutes, and the prices equal the API's SDAC prices exactly on 2026. `lastUpdatedTimestamp` lets us re-download revised months.
- Revisit when: the File Library changes format or folder names (the r3 / r3.1 suffixes are versions).

## 2026-12-11: Fill 2026-11-21 from Energy-Charts
- Decision: delivery day 2026-11-21 has no SDAC price on ENTSO-E (API or File Library); take its 96 quarter-hours from Energy-Charts, marked `price_source = "energy_charts"`, listed in `configs/default.yaml` (`fill_days`).
- Alternatives considered: leave the day empty (24 NaN target hours); use ENTSO-E sequence 2 (a different series).
- Why: Energy-Charts matched ENTSO-E SDAC prices exactly on every other 2026 quarter-hour; an explicit fill list keeps every non-ENTSO-E day visible.
- Revisit when: ENTSO-E publishes SDAC prices for that day.

## 2026-12-11: Hourly panel rules
- Decision: one row per UTC hour from 2023-01-01 (local). A value is the mean of its quarter-hours only if all of them exist (4 after the price switch and for all forecasts; 1 for hourly prices before 2025-10-01), else NaN. Wind and solar use the day-ahead forecast only. Residual load = load forecast - wind onshore - wind offshore - solar forecasts, NaN if any term is missing. Actual load is kept for analysis only.
- Alternatives considered: averaging whatever quarter-hours exist (hides gaps); intraday or "current" wind and solar forecasts (published after gate closure, so look-ahead); filling gaps by interpolation (invents data; left to the modelling step).
- Why: no silent gaps and no look-ahead in the inputs; missing values stay visible for the modelling step to handle explicitly.
- Revisit when: Phase 2 moves to 15-minute modelling.

## 2026-12-11: Project brief updated to the current plan
- Decision: project_brief.md now states (1) history from the ENTSO-E File Library, the REST API for daily updates only, Energy-Charts as a price fallback with a `source` column; (2) an hourly Phase 1 target with quarter-hours averaged after 2025-10-01; (3) notebooks 01_data_quality, 02_market_eda, 03_baselines, 04_models, 05_battery, 06_partb_extraction; (4) models in order: naive baselines, LEAR (Lago et al. 2021), LightGBM; (5) the Phase 1 schedule from 12 to 16 Dec 2026.
- Alternatives considered: the original brief (REST API as the main source, one LightGBM model, no EDA notebook, no dated schedule).
- Why: the brief must match what the repo does. LEAR is added because it is the published open benchmark for day-ahead price forecasting: a strong, explainable linear model between the naive baselines and LightGBM, so LightGBM's gain is measured against a serious reference. A separate EDA notebook comes before the baselines so modelling choices rest on looked-at data.
- Revisit when: the schedule slips, or Phase 2 starts.

## 2026-12-11: Fuel prices are a known Phase 1 limitation
- Decision: Phase 1 models use no fuel prices. TTF gas and EUA carbon prices are the first Phase 2 upgrade, together with a correction for the TSO day-ahead load forecast bias.
- Alternatives considered: adding TTF and EUA now (needs a reliable free daily source and its own data checks; does not fit the 16 Dec deadline).
- Why: gas and carbon set the cost of thermal plants, so they drive the price level in thermal hours; leaving them out is a stated limitation, not a hidden one. The load forecast bias (about -1,150 MW around 13:00-14:00 local over 2023-2026, notebook 01) is a measured, correctable input error.
- Revisit when: Phase 2 (target 4 Jan 2027).

## 2026-12-12: Information set at gate closure (no look-ahead rule in code)
- Decision: for delivery day D, a model sees the panel only through `available(panel, D)`: prices up to the end of D-1 (the D-1 auction cleared and was published around 12:45 on D-2), TSO day-ahead forecasts up to the end of D (published before gate closure), and actual measurements up to 12:00 local on D-1. Every numeric column must have a rule, or `available()` raises. A test scrambles all later values and requires identical forecasts; a deliberate mutation (no blanking) makes it fail.
- Alternatives considered: building lagged features by hand per model (easy to get wrong silently); a single timestamp cut-off at 12:00 D-1 for all columns (would wrongly hide D-1 evening prices, which are known, and wrongly hide D's forecasts).
- Why: one place enforces availability, so new models cannot leak by accident.
- Revisit when: actuals are used as features. Their real publication lag (about an hour) is not modelled yet, so "up to 12:00 on D-1" is slightly optimistic for them.

## 2026-12-12: Walk-forward set-up and baselines
- Decision: test period from 2025-01-01 to the latest delivery day; models are refitted every 7 days on an expanding window (all history known at gate closure for the block's first day). Baselines: same local hour on D-1 and on D-7. On a 23-hour source day the missing hour 2 takes hour 1's price; on a 25-hour source day the two hour-2 prices are averaged.
- Alternatives considered: a rolling (fixed-length) window (discards 2023 data the models may need for rare regimes); daily refits (7x the cost for little gain with slow-changing models); matching by UTC hour instead of local hour (shifts the daily pattern by an hour across clock changes).
- Why: expanding windows use all available history; weekly refits balance cost and freshness; local-hour matching keeps the daily pattern aligned.
- Revisit when: the 2026 regime shift makes recent data more relevant (then compare with a rolling window or recency weights).

## 2026-12-12: Metrics and sMAPE handling
- Decision: report MAE (primary), RMSE, sMAPE and rMAE, overall and by year, season, day type and hour. sMAPE uses absolute values in the denominator (so negative prices do not flip its sign; it stays within 0-200 %) and counts hours where actual and forecast are both 0 as 0; because hours near zero still inflate it, sMAPE is reported twice: on all hours and on hours with |actual| >= 10 EUR/MWh. rMAE is MAE divided by the MAE of the D-7 naive forecast on the same hours (as in Lago et al. 2021).
- Alternatives considered: MAPE (undefined at 0, explodes near 0, meaningless sign with negative prices); dropping sMAPE entirely (it is still common in the literature, so it is kept with its caveat).
- Why: MAE is in EUR/MWh, robust and directly comparable; rMAE makes results comparable across periods with different price levels.
- Revisit when: never for the definitions; the |actual| threshold of 10 EUR/MWh may be revisited if a reviewer asks for a different one.

## 2026-12-13: Model features
- Decision: 52 inputs per hour, all known at gate closure: the 24 prices of D-1; the same hour on D-2, D-3, D-7; the five day-ahead forecasts for the hour (load, wind onshore, wind offshore, solar, residual load) and each one's daily min, max and mean over D; local hour, weekday, month, holiday flag (nationwide) and bridge-day flag (a Friday after a holiday or a Monday before one). No actuals and no price of D.
- Alternatives considered: the full epftoolbox set (24-hour vectors of D-2, D-3, D-7 prices and of exogenous forecasts for D, D-1, D-7; about 240 inputs), more calendar features (school holidays, state holidays).
- Why: covers the drivers found in the EDA (residual load, recent prices, weekly pattern, holidays and bridge days) with a compact set that both models use; a test proves the features for D are identical when built from the masked frame.
- Revisit when: adding fuel prices (Phase 2) or Part B outage MW.

## 2026-12-13: LEAR set-up
- Decision: 24 Lasso models (one per local hour), robust scaling (median, 1.4826 x MAD) then asinh on every non-binary input and on the target, weekday and month as one-hot dummies, penalty chosen per model and per refit by LassoLarsIC (AIC) on the training window, then a Lasso refit with that penalty. Expanding window and weekly refits, as for every model. Rows with a missing input are dropped from training; a missing input at prediction time is filled with the training median.
- Alternatives considered: time-ordered cross-validation for the penalty (slower, 24 x 102 fits); epftoolbox's fixed calibration windows (56 weeks to 4 years) instead of an expanding window.
- Why: AIC needs no validation split, so the penalty never sees test data; one harness for all models keeps the comparison fair.
- Revisit when: comparing calibration windows (the 2026 regime may favour shorter ones).

## 2026-12-13: LightGBM set-up and tuning
- Decision: one global model, L1 objective (matches MAE, robust to spikes), min_data_in_leaf 50, feature and bagging fraction 0.8. Tuned on a time-ordered block: train on days before 2024-10-01, validate on 2024-10-01 to 2024-12-31, grid num_leaves {15, 31, 63} x learning_rate {0.03, 0.1}, early stopping (100 rounds, cap 6,000). Frozen before the test period: num_leaves 31, learning_rate 0.03, 2,987 trees (validation MAE 16.89).
- Alternatives considered: L2 objective (chases spikes); shuffled k-fold CV (trains on the future); re-tuning during the test period (would use test information).
- Why: tuning on data before 2025 only keeps the test period clean.
- Revisit when: Phase 2 (re-tune with fuel prices; consider a rolling validation block).

## 2026-12-13: Model comparison set-up
- Decision: all five forecasts (naive D-1, naive D-7, LEAR, LightGBM, simple average of LEAR and LightGBM) are evaluated on the same 709 days, 2025-01-01 to 2026-12-10, the last day with a price and a residual-load forecast in every hour. (Notebook 03 used 711 days up to 2026-12-12; the naive numbers differ slightly for that reason.) Price regimes for evaluation: negative actual price, top 5 % of actual prices in the test period, other. Significance: one-sided Diebold-Mariano tests on daily mean absolute errors.
- Alternatives considered: hourly DM tests (24 tests, strongly correlated hours); weighting the average by past accuracy (adds estimation and overfitting risk).
- Why: same hours for every model; daily DM avoids treating correlated hours as independent.
- Revisit when: the test period is extended.

## 2026-12-13: Information-set audit of the forecast inputs
- Finding: ENTSO-E's day-ahead wind and solar forecast (14.1.D) is a snapshot fixed at 18:00 on D-1, six hours after gate closure; the File Library's `UpdateTime` is a last-write time (rows re-saved in bulk) and cannot show the original publication time; the load forecast (6.1.B, due by 10:00) was last written about 15:35 on D-1 on 94 % of recent days. Sources in docs/data_sources.md.
- Test: (a) LEAR and LightGBM without any wind or solar input: rMAE 0.554 and 0.577 (vs 0.424 and 0.385 with them; naive D-1 0.768); (b) full models with each test day's wind and solar inputs shifted at prediction time by the hourly (intraday 08:00 D - day-ahead 18:00 D-1) revision of a day at least a week away in the same month: rMAE 0.427 and 0.394, i.e. MAE +0.8 % and +2.4%.
- Decision: keep the features, with a caveat. Reported errors may be slightly optimistic, by up to about 2-3 % in MAE on this evidence; the load forecast's possible post-gate updates are not measured.
- Alternatives considered: drop wind and solar inputs (costs 0.13-0.19 rMAE for a problem worth about 0.01); build an own 12:00 forecast from weather data (out of Phase 1 scope); shift the inputs to D-1's forecast (loses the right information).
- Why: the extra information in the 18:00 snapshot is weather only, not prices, and its measured effect is small compared with the value of the inputs.
- Revisit when: a source with versioned forecasts (publication timestamps per value) is available, or before quoting results to a trading desk as live-achievable.

## 2026-12-13: Battery backtest set-up
- Decision: 1 MW / 2 MWh, round-trip efficiency 90 % split evenly (sqrt(0.9) per direction), at most 2 MWh charged into storage per delivery day (one cycle), empty at the start and end of each day, hourly steps (23/25 on clock-change days). Each day's schedule is the profit-maximising solution of a small mixed-integer linear program (scipy milp / HiGHS) on the strategy's forecast prices, then valued at actual prices. A binary per hour forbids charging and discharging in the same hour. Capture rate = total realised profit / total perfect-foresight profit on the same days. Degradation cost sensitivity: 5 and 10 EUR per MWh discharged (applied in both planning and valuation).
- Alternatives considered: a plain LP without binaries (at negative prices it charges and discharges at once to burn energy through losses, which a battery cannot do); a heuristic (charge in the cheapest hours, discharge in the dearest; ignores efficiency and the cycle limit); mean of daily capture ratios (explodes on calm days).
- Why: the LP is exact for this set-up and fast; the binary keeps schedules physically possible.
- Revisit when: Phase 2 (15-minute schedules, two cycles per day, intraday re-optimisation).

## 2026-12-13: Bad-day diagnosis by traded volume first
- Decision: a bad day is "wrong spread" if the discharged volume differs from perfect foresight by more than 10 %, otherwise "wrong hours" with the mismatched hours listed.
- Alternatives considered: hour-overlap threshold only (first version: labelled 60-80 % overlap as "wrong spread", but on the worst days the volume was identical and the loss came from one-hour timing shifts).
- Why: with one cycle per day, a spread error only costs money when it changes the traded volume.
- Revisit when: allowing more than one cycle per day.

## 2026-12-14: Part B text licensing and storage
- Decision: EEX UMM texts and news texts, and every per-item label, stay in gitignored folders (`data/raw/text/`, `data/gold/`). The public repo holds the code, aggregate counts and metrics (`reports/tables/partb_*.csv`), and three invented messages marked synthetic (`docs/examples/synthetic_messages.json`).
- Why: EEX Transparency's disclaimer allows one copy downloaded to a personal computer for exclusive personal, non-commercial use and forbids republishing without approval. Its robots.txt does not disallow the UMM pages, so small, polite automated collection for personal research is acceptable.
- Production note: a production system would need EEX's licensed Transparency Data API.
- Replaces: the earlier gold-set plan to commit the labels as a CSV (data_sources.md, 2026-12-10).
- Revisit when: EEX approval or the licensed API is available.

## 2026-12-14: EEX UMM collection method
- Decision: headless Chromium (Playwright) loads the public German power UMM page once per run and sets "Period reported" to the last 3 months through the page's own date-range picker. Typing into the picker is misread, because it reformats the input. The collector then clicks Apply, waits for the filtered data response and checks its status, switches on the hidden columns (Remarks, Installed/Available Capacity, Unit) as the column menu does, and reads all rows of the rendered table. At least 2 s between actions; at most 300 new messages saved per run; cached files are skipped; any HTTP error or challenge text stops the run.
- Sample: one message per distinct informative remark (at least 30 characters) first, then a seeded random sample interleaved across fuel x planned groups. First run: 305 messages, 181 of them with remarks of at least 30 characters.
- Alternatives considered: calling the JSON endpoint the page uses (no public documentation; not the licensed API); scraping all 11,762 messages (more than the evaluation needs; less polite).
- Why: it reads exactly what a visitor sees, with one page load, and the sample covers both the rare free text and every fuel.
- Revisit when: the period or the sample size changes.

## 2026-12-14: Part B task design, given what the UMMs contain
- Finding (`reports/tables/partb_umm_coverage.csv`): of 11,762 German power UMMs reported 2026-09-14 to 2026-12-14, 704 have any remarks and 235 have remarks of at least 30 characters (174 distinct texts). Of those 174 texts, 26 state an MW figure and 43 a date or time. Most remarks are numeric codes or a single word; the longer ones are mostly battery-storage operators. MW, start, end and planned/unplanned are almost always given only in the structured fields.
- Decision: (a) semi-structured parsing is the main task: the LLM reads the whole message rendered as plain text, and the gold labels are the structured fields (automatic, no hand labelling). (b) free text only is run on the informative-remarks subset alone, and each field is scored only where the text states it; fields absent from the text count as correct only if the model returns null (a hallucination test).
- Alternatives considered: (b) on all messages, with the structured fields as gold. Rejected: the text would not contain the answers, so the score would measure guessing, not extraction.
- Why: (a) measures reliability honestly; the restricted (b) measures real free-text extraction and hallucination without demanding information the text does not hold.
- Revisit when: a source with richer operator text is found.

## 2026-12-14: News sources for the hard slice
- Decision: Clean Energy Wire news list, Bundesnetzagentur press releases and LEAG press releases, from 2026-06-14 onward, fetched through a fetcher that obeys robots.txt (Python's robotparser) and Crawl-delay, waits at least 2 s per host, caches pages, and stops a source on 403/429/5xx. Each title is scored by keywords (2 points per outage word, 1 per market-event word); the 40 highest become event candidates and zero-score energy titles become negatives, 60 items in total. CEW "In brief" and "Dispatch" digests are excluded: each bundles many stories from other outlets and cannot be labelled as one item.
- Excluded sources: reNEWS (robots.txt disallows all agents and names Claude agents explicitly), Google News RSS (robots.txt disallows /rss), TenneT, Vattenfall, E.ON, Uniper, Amprion and energate (403), offshorewind.biz (429), RWE (robots.txt disallows), Montel (paywalled, no feed). The 50Hertz, TransnetBW and EnBW press pages load their lists with scripts and showed no parseable news list.
- Result (`reports/tables/partb_news_sources.csv`): 304 items listed; only 30 titles score above zero, so the set is 30 event candidates plus 30 negatives. Most candidates are policy and market news (backup-plant auctions, gas storage, coal exit), not single plant outages.
- Open: allowed free sources do not carry 40 German plant-outage stories in 6 months; see the options in the session 10 devlog.
- Revisit when: the labelling shows how many items really contain an event.

## 2026-12-14: Label fields for news
- Decision: one record per item: has_event (y/n); if yes, the number of distinct events and, for each event (revised 2026-12-15: all events, not only the main one, so a correct second extraction is not scored as a hallucination), its type (unplanned_outage, planned_maintenance, closure_or_reserve, grid_or_interconnector, market_event, other), asset as named, fuel, MW affected, start, end, planned/unplanned/unknown, and cause. Blank means "not stated in the text". The fields mirror the UMM structured fields, so news and UMMs are scored with one schema.
- Alternatives considered: labelling every event in multi-event articles (slow, and rare in this set); free-form notes only (cannot be scored).
- Why: one comparable schema; "not stated" is explicit, so hallucination can be measured.
- Revisit when: the schema is frozen in step 2 (after labelling).

## 2026-12-14: News slice, reporting and text privacy
- Decision: label the 60 news items as collected (30 keyword candidates, 30 negatives). The news slice serves mainly as the hallucination test; real outage prose comes from the 181 UMMs with informative remarks (task b). Results are reported separately for (a) whole-message UMMs, (b) remarks-only UMMs, and the news-and-negatives slice; they are never pooled into one score.
- Privacy: some remarks name people. No message text, names or excerpts appear in notebook outputs, logs, error messages, the devlog or other docs; only aggregates and the synthetic examples are shown.
- Alternatives considered: user-supplied outage article URLs (moved to Phase 2); synthetic outage stories (would test the model on invented text).
- Why: honest scope within the 16 Dec deadline; pooled scores would hide that (a) is near copying while (b) and news are real extraction.
- Revisit when: Phase 2.

## 2026-12-14: Machine translation of German news items (labelling aid only)
- Decision: the 10 German news items (LEAG, Bundesnetzagentur) are translated once by Gemini (`gemini-3.5-flash-lite`, temperature 0, prompt `translate_v1`: keep every number, date and name) through `src/eupl/llm.py`. The labelling tool shows the English text, and `o` shows the original. Translations are cached and gitignored. The extraction model will read the original German.
- Check: all 10 translations contain the same numbers as the originals (one difference is only formatting: German "1.100" vs English "1,100").
- Model: `gemini-3.5-flash` returned repeated 503 (overloaded) errors and `gemini-2.5-flash` is closed to new users; the extraction model is chosen separately in step 2.
- Alternatives considered: Google Translate in the browser (equally good for 10 items, but manual).
- Why: the LLM wrapper is needed in step 2 anyway, and the translation shows inside the tool.
- Revisit when: Part B step 2 (model choice for extraction).

## 2026-12-15: News gold labels, provenance and second check
- Decision: 52 of the 60 news items were labelled by hand. The last 8 (news_052 to news_059) were proposed by Claude with a reason each, read and confirmed by the human labeller, and saved with `labelled_by: claude_proposed_human_confirmed`; records without the field are human-only. Claude also re-read all 52 human labels as a second annotator: agreement on has_event was 52 of 52, so no label changed. Result: 60 items, 1 with events (2 events), 59 negatives.
- Alternatives: label all 60 by hand (cleanest, but slower near the phase 1 deadline); let Claude label the 8 alone (faster, but an LLM would then be scored partly against labels written by an LLM, which inflates agreement).
- Why: every label is still decided by a human, and the field keeps the provenance auditable. The labelling tool now records every event in an item, not only the main one, so a correct second extraction is not scored as a hallucination.
- Consequence: with 1 positive item, the news slice measures false positives and hallucinated fields, not recall; recall comes from the UMM tasks (a) and (b).
- Revisit: in phase 2, if a second human labeller is available, or when the slice is extended with more event items.

## 2026-12-15: Part B schema frozen (schema_v1)
- Decision: one JSON schema for every source: `{has_event, events: [{event_type, asset, fuel, capacity_mw, start, end, planned, cause}]}`, enums shared with the labelling tool (src/eupl/extract/schema.py). Null means "not stated"; "unknown" is stored as null. Times are local (Europe/Berlin), "YYYY-MM-DD" or "YYYY-MM-DD HH:MM". capacity_mw is the capacity lost. Answers are validated strictly (pydantic, extra keys forbidden); an invalid answer counts as no prediction.
- UMM gold mapping: event_type from the planned flag (planned_maintenance / unplanned_outage), fuel through a fixed table (EEX files batteries as "Other", so their gold fuel is "other"), capacity_mw = unavailable capacity, times converted from UTC to local. cause is not scored (free text, no gold).
- Alternatives: separate schemas per source (simpler prompts, but news and UMM results would not be comparable); scoring cause with string similarity (no reliable gold).
- Why: frozen before the first run, so neither gold nor metrics can drift towards model output.
- Revisit: phase 2, if a field proves unscoreable.

## 2026-12-15: Part B scoring rules and dev/test split
- Decision: (a) per-field accuracy (times to the minute; MW within 1 MW or 1 %; asset by normalised name containment) plus all-fields-correct rate. (b) each field of each remark is classed automatically as stated (the gold value is written in the remark), absent (nothing of that kind written: the right answer is null) or unclear (a different value of that kind, e.g. remaining MW): accuracy on stated, hallucination rate on absent, unclear not scored; dates compared at day level. News: item recall, false-positive rate on the 59 negatives, events matched greedily by asset/fuel/MW, field accuracy and hallucination on matched events. UMMs are split 30 % dev / 70 % test by a hash of the event id; prompt v2 is written only from dev error counts; news is all test.
- Alternatives: hand-label which fields each of the 181 remarks states (more exact, but hours of work before the deadline); score (b) on all fields (would reward guessing).
- Why: automatic and reproducible; the unclear class keeps a wrong-field number (e.g. remaining MW) from being counted as an invention. The classing is a heuristic: it misses dates written as words ("next Tuesday"); counted as a limitation.
- Revisit: phase 2, hand-check a sample of the stated/absent classes.

## 2026-12-15: Anthropic provider in the LLM wrapper
- Decision: llm.py supports `anthropic` (claude-opus-5-5, effort low, server-side refusal fallback) next to `gemini`. Opus 5.5 takes no temperature, so reproducibility comes from the disk cache. The runs use Gemini (gemini-3.5-flash-lite) because no Anthropic credential is set.
- Revisit: when a key is available, run the same prompts on both providers and compare.

## 2026-12-15: Prompt v2, test-only run and Part B phase 1 result
- Decision: v2 adds seven rules, each answering one dev error kind of v1 (invalid answers from "unknown" in date fields, batteries called "battery" where the fuel field says "Other", fuels inferred when none was stated, planned/MW filled without a statement). v2 runs on the test split only and v1 vs v2 is reported on test; no further prompt version in phase 1.
- Alternatives: a v3 targeting v2's test weaknesses (low MW recall in remarks, missed commissioning in news) - rejected, because it would be written from test errors; run v2 on dev as well (costs 148 calls against a 500-a-day free quota).
- Why: keeps the test numbers honest; the free tier allows 500 calls a day per model (v1 hit the cap; the run was finished with a second API key, same model).
- Result (test, reports/tables/partb_metrics.csv): (a) all fields correct 79.2 % → 92.1 %; (b) valid answers 23.8 % → 99.2 %, MW hallucination 0/87 in v2 but MW recall 1/24; news false positives 2/59 → 0/59, the single event item missed by both.
- Revisit: phase 2: a fresh dev/test news set with more event items (including commissioning), a v3 written from a new dev split, and the same prompts on a second provider.
