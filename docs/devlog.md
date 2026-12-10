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
