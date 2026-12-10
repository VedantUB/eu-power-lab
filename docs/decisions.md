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
