# Data sources

Feasibility check run on 2026-12-10 with live test requests against each source. "Checked" means a real request returned data; anything not yet tested is marked _unchecked_.

## Summary

| Data | Source | Access | Resolution | Status | Known quirks |
|---|---|---|---|---|---|
| Day-ahead prices DE-LU | ENTSO-E A44 | Token | PT60M until 30 Sep 2025, PT15M from 1 Oct 2025 (delivery day) | Checked: 2023 full year, Sep/Oct 2025, Dec 2026 | Two price series per day; only sequence 1 is SDAC (see below). Compressed curves (A03). |
| Actual load | ENTSO-E A65, processType A16 | Token | PT15M (already in 2023) | Checked: 30 Jun 2023, 2 Oct 2025 | |
| Day-ahead load forecast | ENTSO-E A65, processType A01 | Token | PT15M (already in 2023) | Checked: 30 Jun 2023, 2 Oct 2025 | |
| Wind and solar day-ahead forecast | ENTSO-E A69, processType A01 | Token | PT15M (already in 2023) | Checked: 30 Jun 2023, 2 Oct 2025 | Returned psrTypes B16 (solar), B18 (wind offshore), B19 (wind onshore). |
| Actual generation per type | ENTSO-E A75, processType A16 | Token | PT15M (already in 2023) | Checked: 30 Jun 2023, 2 Oct 2025 | 17 series (16 psrTypes) in one day. Large responses (≈220 kB per day). |
| Generation unit unavailability | ENTSO-E A80 | Token | Event-based | Checked: 1-7 Oct 2025 | Max 200 records per request; page with `offset`. Returned as a zip of XML files. |
| Production unit unavailability | ENTSO-E A77 | Token | Event-based | Checked: 1-7 Oct 2025, paged with offset 0/200/400 = 599 records | Same 200-record limit and paging as A80. |
| Backup prices and generation | Energy-Charts API (Fraunhofer ISE) | No key | 15 min after 1 Oct 2025, 60 min before | Checked | Matches ENTSO-E sequence 1 exactly. Response has `license_info` and `deprecated` fields: record both when caching. |
| Backup prices | SMARD (Bundesnetzagentur), filter 4169, region DE-LU | No key | Hourly and quarter-hourly files, one per week | Checked: latest quarter-hour file, 15-min steps, values up to 2026-12-11 22:45 UTC | Each weekly file has empty (null) slots for future times. |
| Outage and market text (Part B) | _to decide_: see below | | | | |

ENTSO-E: every request took 7-21 s, including a full year of prices in one call (6.6 MB). The full 2023-to-now pull is therefore a few hundred requests, so it should be cached to `data/raw/` and never re-downloaded on each run.

## Historical data: ENTSO-E File Library (since 2026-12-11)

The REST API was unstable (HTTP 599 and 400 back-end errors for hours, dropped points and whole days in year-long requests), so history now comes from the **ENTSO-E File Library (FMS)**. The API is kept for daily refreshes of the current year.

| Item | Detail (as used in `src/eupl/data/fms.py`) |
|---|---|
| Login | Keycloak token endpoint `https://keycloak.tp.entsoe.eu/realms/tp/protocol/openid-connect/token`, `grant_type=password`, `client_id=tp-fms-public`, Transparency Platform user and password (`.env`: `ENTSOE_USER`, `ENTSOE_PASSWORD`). Token lifetime 900 s. |
| Listing | `POST https://fms.tp.entsoe.eu/listFolder` with `path=/TP_export/<folder>/`; returns file name, `fileId`, size and `lastUpdatedTimestamp`. |
| Download | `POST https://fms.tp.entsoe.eu/downloadFileContent` with `fileIdList`, `topLevelFolder=TP_export`, `downloadAsZip=true`; returns a zip of CSVs. Batches capped at 100 files and 60 MB zipped; requests spaced 0.7 s (under 100 per minute). |
| Files | One tab-separated CSV per dataset and month (`2026_11_EnergyPrices_12.1.D_r3.1.csv`), all European areas, timestamps in UTC (`DateTime(UTC)`). DE-LU rows: `AreaCode = 10Y1001A1001A82H`, `AreaTypeCode = BZN`. |
| Folders used | `EnergyPrices_12.1.D_r3.1`, `DayAheadTotalLoadForecast_6.1.B_r3`, `ActualTotalLoad_6.1.A_r3`, `GenerationForecastsForWindAndSolar_14.1.D_r3`, `AggregatedGenerationPerType_16.1.B_C_r3` |
| Cache | `data/raw/entsoe_fms/<series>/YYYY_MM.parquet` (DE-LU rows only, about 36 MB for 2022-12 to 2026-12) plus `manifest.csv`. A month is downloaded again only when its `lastUpdatedTimestamp` changes, so ENTSO-E revisions are picked up. |
| Size | 245 monthly files (49 per series, from 2022-12), about 560 MB zipped; the full download took 6 minutes. |

Notes: the File Library Guide (transparencyplatform.zendesk.com) refused automated access (HTTP 403), so the endpoints above were established by test requests, not copied from the guide. December 2022 is downloaded too: files are in UTC, so the first local hour of 2023-01-01 (23:00 UTC on 31 December) is in December's file.

### File Library findings
- **Prices have two day-ahead series per timestamp.** `Sequence` 1 is SDAC: it equals the API prices on all 33,024 shared quarter-hours of 2026 (max abs diff 0.00 EUR/MWh, `reports/tables/fms_vs_api_prices.csv`). Sequence 2 differs by up to 224 EUR/MWh in Nov 2026. Before 2025-10-01 sequence 1 is PT60M and sequence 2 PT15M; from then both are PT15M.
- **Duplicate publication.** Delivery day 2026-03-01 appears twice in sequence 1 (published 2026-03-03 and again 2026-11-19), with identical prices on all 96 quarter-hours. Identical copies are collapsed to the latest publication; copies with different prices stop the panel build.
- **Missing first hour of autumn clock-change days in TSO forecasts.** The day-ahead load forecast (2023-10-29, 2024-10-27) and the solar and onshore wind forecasts (2023, 2024, 2025) have 96 instead of 100 quarter-hours: the first local hour (00:00-01:00) is absent or empty. Actual load has all 100, so the gap is in the published forecasts. These panel hours are NaN.
- **Generation per type** (not in the panel yet): hydro water reservoir (25 short days) and waste (18) have gaps; nuclear ends on 2023-04-14, the day before Germany's last reactors closed. Details in `reports/tables/fms_short_days.csv`.

### Day with no SDAC price on ENTSO-E: 2026-11-21
Neither the API nor the File Library has an SDAC (sequence 1) price for delivery day 2026-11-21 (local time). The File Library's four sequence-1 rows dated 2026-11-21 23:00-23:45 UTC belong to the next local day. Energy-Charts has all 96 quarter-hours; they differ from ENTSO-E sequence 2 by up to 14.14 EUR/MWh. The panel takes this day from Energy-Charts (`price_source = "energy_charts"`; decision of 2026-12-11), cached in `data/raw/energy_charts/`.

**Cause: not confirmed.** EPEX SPOT's market notices list SDAC incidents on 2026-11-20, the trading day for this delivery day ("Delay in preliminary Market Coupling Results Publication", then a delay of the final results). I found no published notice that declares a decoupling or a fallback auction for delivery day 2026-11-21; one third-party report (a GitHub issue) mentions missing ENTSO-E DE-LU prices around 20-21 November, which is not an official source. To settle it, check EPEX's market messages or the NEMO Committee's SDAC notices for 2026-11-20.

## Publication times of the forecast inputs (audit, 2026-12-13)

**Wind and solar day-ahead forecasts (14.1.D) are fixed at 18:00 on D-1, six hours after day-ahead gate closure (12:00).**
- ENTSO-E's Detailed Data Descriptions define the 14.1.D day-ahead value as the "day ahead forecast at 18.00" of D-1, a fixed snapshot; an intraday update follows at 08:00 on D ([DDD v3r4](https://eepublicdownloads.entsoe.eu/clean-documents/Transparency/MoP_Ref2_DDD_v3r4.pdf); [ENTSO-E help page 14.1.D](https://transparencyplatform.zendesk.com/hc/en-us/articles/16648445340180-Generation-Forecasts-for-Wind-and-Solar-14-1-D)). Regulation 543/2013, Art. 14(1)(d) requires the forecast for the following day without stating the hour; the 18:00 deadline comes from ENTSO-E's implementation.
- TenneT: the forecast "is based on several wind energy feed-in forecasts estimated at 8 a.m. for the following day" and is "published daily at 6 p.m." ([TenneT transparency page](https://netztransparenz.tennet.eu/electricity-market/transparency-pages/transparency-germany/network-figures/actual-and-forecast-wind-energy-feed-in)). SMARD states the TSOs publish next-day forecasts with the day-ahead data by 18:00 ([SMARD wiki](https://www.smard.de/page/en/wiki-article/5884/206318/forecast-data)). EEX Transparency publishes by 16:00 UTC ([EEX](https://www.eex-transparency.com/power/de/renewables)).
- I found no published estimation time for the forecasts of 50Hertz, Amprion and TransnetBW.

**Load forecast (6.1.B):** Regulation 543/2013, Art. 6(1)(b) requires publication no later than two hours before day-ahead gate closure (10:00), with updates on significant changes.

**What the File Library records:** each row has `UpdateTime(UTC)`, the time the row was last written, not when the value was first published.
- Load forecast: on 94 % of delivery days in Oct-Dec 2026 the row was last written after gate closure, typically 3.6 hours after it (about 15:35 local on D-1); over 2023-2026 almost every row was re-written later, often months after delivery (bulk re-saves). So the stored value may be a post-gate-closure update.
- Wind and solar: the same row also holds the intraday (08:00 D) and "current" forecasts, so its update time (always after gate closure, typically 30-36 hours after it) says nothing about when the day-ahead column was written.
- Details: `reports/tables/audit_update_times.csv` (`src/eupl/forecast/audit.py`).

**Consequence:** the stored wind and solar day-ahead values are not exactly what a trader had at 12:00 on D-1. They contain no price information, but they include up to six more hours of weather information. Notebook 04 ("Information-set audit") measures how much this matters.

## Findings that change the design

### 1. ENTSO-E A44 returns two price series for DE-LU; only sequence 1 is the SDAC price
Each day has two TimeSeries, told apart by `classificationSequence_AttributeInstanceComponent.position`. Compared with Energy-Charts on three days:

| Delivery day | Sequence 1 | Sequence 2 |
|---|---|---|
| 2023-06-30 | PT60M, max abs diff vs Energy-Charts 0.00 EUR/MWh | PT15M, max abs diff 53.95 |
| 2025-09-29 | PT60M, diff 0.00 | PT15M, diff 261.72 |
| 2025-10-02 | PT15M, diff 0.00 | PT15M, diff 56.93 |

Sequence 2 is a different product, not identified in this check. **The parser must filter on sequence 1.** If both are kept, any de-duplication by timestamp gives a silently wrong target. Add a test for this.

### 2. Compressed curves (curveType A03)
ENTSO-E leaves out points whose value equals the previous point. On 2 Oct 2025 sequence 1 had 95 points for 96 quarter-hours. The parser must rebuild the full grid from period start, end and resolution, and carry the previous value forward. Counting points as a completeness check would wrongly flag these days as broken.

### 3. 15-minute market time unit (MTU) from 1 Oct 2025
Prices are hourly up to 30 Sep 2025 and 15-minute from 1 Oct 2025. Load, wind, solar and generation were already PT15M in 2023, so before the change the fundamentals are finer than the price. The backtest test period (2025-01-01 onward) crosses this change, so one forecast target resolution must be chosen. This is a decision to log in decisions.md before modelling.

### 4. Bidding-zone codes and time zones
| Source | DE-LU written as | Timestamps |
|---|---|---|
| ENTSO-E API | EIC `10Y1001A1001A82H` | UTC (`...Z`); a delivery day is 22:00Z-22:00Z in summer and 23:00Z-23:00Z in winter |
| entsoe-py | `"DE_LU"` | Converted to Europe/Berlin |
| Energy-Charts | `bzn=DE-LU` | Unix seconds (UTC) |
| SMARD | region `DE-LU`, filter 4169 | Unix milliseconds; one file per week |

The DE-LU zone exists since the DE-AT-LU split on 2018-10-01, so the whole 2023-to-now period uses one code.

### 5. Clock changes (DST)
A delivery day in local time (Europe/Berlin) has 23 hours (92 quarter-hours) on the last Sunday of March and 25 hours (100 quarter-hours) on the last Sunday of October. Energy-Charts returned exactly these counts (23, 25, 23 and 100) on 2023-03-26, 2023-10-29, 2025-03-30 and 2025-10-26. All internal storage should be in UTC, and Europe/Berlin should be used only for calendar features and for defining the delivery day.

### 6. entsoe-py (version 0.8.1): correct values and timestamps, but returns extra points past the end
Tested against Energy-Charts:
- Normal days (2025-09-29 hourly, 2025-10-02 15-min): exact match (max abs diff 0.00), no duplicate timestamps. entsoe-py picks the SDAC series (sequence 1) and fills the compressed points correctly.
- DST days (2023-03-26, 2023-10-29): timestamps are correct, with 23 and 25 hours in the local day.
- Quirk: for 2023-03-26 it returned 25 points: the 23 hours of the day plus 00:00 and 01:00 of the next day. Results must be trimmed to the requested `[start, end)` window.

Correction: a first version of this check reported wrong counts on DST days. The bug was in the test script, not in entsoe-py. The script set the day end to `start + pd.Timedelta(days=1)`, which adds 24 absolute hours, not one calendar day. On a 23-hour day that end falls at 01:00 the next day, and on a 25-hour day at 23:00 the same day. Use `pd.DateOffset(days=1)` or build day bounds from local dates. The data checks test the number of time steps per day (23/24/25 hours, 92/96/100 quarter-hours) because this mistake is easy to make and silent.

### 7. ENTSO-E is sometimes unavailable
During the check ENTSO-E returned a connection error and then HTTP 599 on a load request, and earlier calls took up to 21 s. Downloads need retries with back-off, monthly chunks, and a cache in `data/raw/`, so a failure part-way does not mean starting again.

### 8. Year-long ENTSO-E requests can lose points or whole days
Found by the per-day step-count check on the cached year files: the 00:00 point of 31 December was missing in 2023, 2024 and 2025, and **the whole of 2026-11-21** was missing in 2026. Short requests (one day or one week) return the missing data. The download re-fetches any short or missing day on its own, and `--check-only` reports short days in cached files (reports/tables/data_checks_short_days.csv).

### 9. Energy-Charts as a fallback for prices
One request per year (4-16 s). Its `start` and `end` parameters are local calendar dates and `end` is included. The 2023 year came back complete (8,760 hours, every day correct, including 31 December). On 2026 it matched ENTSO-E exactly on all 33,024 shared quarter-hours. Licence field: "CC BY 4.0 ... from Bundesnetzagentur | SMARD.de".

### 10. Outage requests need paging
A80 and A77 return an error above 200 records per request (A80: 264 records in 7 days; A77: 599). One day of A80 came back as 165 XML files. Paging with `offset=200` worked.

## Part B: text sources

| Candidate | What it is | Result of the check | Verdict |
|---|---|---|---|
| ENTSO-E A80 reason text | `<text>` field on outage records | Only short coded labels: "Other" (31) and "External Factors" (7) in one day | Not usable as free text. Still the structured cross-check for Part B. |
| EEX Transparency, German power UMMs (eex-transparency.com/power/de/umms/) | Operators' REMIT inside-information messages, including German plants, with Reason and Remarks free-text fields | Collected 2026-12-14 (see "EEX UMMs: collection and contents" below) | Used. Personal, non-commercial copy only; texts not redistributed. |
| Nord Pool UMM | REMIT messages (mostly Nordic and Baltic) | Connection failed from this machine (API and web site) | Retry from a browser; probably few DE assets anyway |
| Clean Energy Wire | English-language German energy news | Loads (2026-12-14); robots.txt allows /news | Used for the news slice (see "News sources") |
| Montel news | Trade press | RSS URL returned 404; articles mostly paywalled | Not suitable |
| ACER REMIT list of inside information platforms | Lists all platforms where UMMs are published | Page loads | Use to find other platforms that publish German UMMs |

Not recommended: generating texts from A80 records with an LLM. The gold set would then test the model on text the model itself wrote, and the hallucination rate would mean little.

Chosen (see decisions.md, 2026-12-10): EEX German power UMMs as the main source, subject to EEX's terms of use; hand-collected news and operator press releases as the second source.

## EEX UMMs: collection and contents (2026-12-14)
- **Terms:** EEX Transparency's disclaimer allows a single copy downloaded to a personal computer for exclusive personal, non-commercial use and forbids republishing without approval. robots.txt allows the UMM pages (it disallows only /typo3/, /typo3conf/, member downloads, `?id=` and `cHash` URLs). Texts stay in `data/raw/text/eex_umm/`, which is gitignored. **Production use would need EEX's licensed Transparency Data API.**
- **How:** `src/eupl/collect/eex_umm.py` (Playwright, headless). The page shows the last 7 days by default (885 messages on 2026-12-14). With "Period reported" set to 2026-09-14 to 2026-12-14 it shows 11,762 messages. Each row is one message in its latest version; earlier versions sit in the row's detail view.
- **Fields:** unit ("company - asset - unit"), fuel, event type, planned/unplanned, start and end (UTC, ISO 8601), installed, available and unavailable MW (the page writes thousands with a comma: "1,054.0"), reason (Maintenance, Outage, Other, External factors), remarks, status, bidding zone, publication time, message ID. The ID's last part after `_` is the version (`..._0#8370_041` = version 41).
- **Remarks content** (`reports/tables/partb_umm_coverage.csv`): 704 of 11,762 messages have remarks; 235 have at least 30 characters (174 distinct texts); 26 of these state MW and 43 a date or time. Common short remarks are numeric codes and single German words for maintenance, failure or "other". Some remarks name people, so no message text, names or excerpts are published anywhere (docs, notebook outputs, logs, error messages); only counts and the synthetic examples.
- **Times in remarks** are written in local time while the structured fields are in UTC, a useful test of time-zone handling.

## News sources (2026-12-14)

| Source | Robots / response | Used |
|---|---|---|
| Clean Energy Wire news list (`/news?page=N`) | allowed; 200 | Yes: 255 items since 2026-06-14, digests excluded |
| Bundesnetzagentur press releases | allowed; 200; date in URL | Yes: 43 items |
| LEAG press releases | allowed; 200 (first page only; pager URLs carry cHash) | Yes: 6 items |
| reNEWS | robots.txt groups `User-agent: *` with `Disallow: /` and names Claude agents | No |
| Google News RSS | robots.txt disallows /rss | No |
| TenneT, Vattenfall, E.ON, Uniper, Amprion, energate | 403 | No |
| offshorewind.biz | 429 | No |
| RWE press | robots.txt disallows | No |
| 50Hertz, TransnetBW, EnBW press | allowed, but the lists load with scripts | No |
| pv magazine (feed) | allowed, Crawl-delay 10 s; solar-only content | No |

Counts per source: `reports/tables/partb_news_sources.csv`. Free, allowed sources contain few reports of single German plant outages; that news is mostly in paywalled trade press.

## Gold set (revised 2026-12-14)

| Slice | Items | Gold labels |
|---|---|---|
| EEX UMMs, task (a): whole message as text | 305 | Structured fields (automatic) |
| EEX UMMs, task (b): informative remarks only | 181 of the 305 | Structured fields, scored only where the text states them |
| News: event candidates | 30 | Hand labels (`src/eupl/eval/label.py`) |
| News: negatives | 30 | Hand labels |

Labels stay in `data/gold/` (gitignored, licence). They are frozen before the first LLM run.

## Open decisions
None for the data step. Target resolution: hourly in Phase 1 (decisions.md). Client: entsoe-py, with trimming to the requested window and per-day step-count checks (finding 6).

## ENTSO-E A80 for the Part B cross-check (2026-12-15)
- One query, DE-LU, 2026-09-01 to 2027-01-01 (entsoe-py `query_unavailability_of_generation_units`, which pages past the 200-record limit itself): 5,814 records, cached in data/raw/entsoe_unavailability_a80.parquet.
- Plant types present: lignite, gas, pumped storage, hard coal, coal-derived gas, hydro reservoir, oil. No wind, solar or battery records, so UMMs for those units cannot be confirmed from A80 (they make up most of the collected UMMs).
- Result table: reports/tables/partb_entsoe_crosscheck.csv (counts per fuel and per planned/unplanned, no unit names).
