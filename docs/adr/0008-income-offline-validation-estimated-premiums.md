---
status: accepted
---

# Validate Income variants offline with haircutted Black-Scholes premiums into a `Backtested (estimated premiums)` tier

Bamendjou stores multi-year daily stock bars (`ohlcv_daily`: Tiingo/Alpaca store raw OHLC requiring multiplication by `adj_factor` at read time; yfinance stores adjusted OHLC with `adj_factor = 1`) and CBOE VIX history, but zero historical option chains (`#689` is not started), and the 8 single-stock 2x leveraged ETFs in `income_rules.yaml` (`NVDL`, `TSLL`, `AAPU`, `MSFU`, `AMZU`, `GGLL`, `FBL`, `AVL`) only launched in 2022–2024. Kenneth decided (2026-12-25, `/grill-with-docs` for `#915` Stage 2) to validate **Income mode** per **Income variant** via an offline, read-only study (`INCOME-STAGE2-STUDY`, `#1140`) on real bars only—reporting a 17-year full-cycle track (`2009–2026`, with `2009–2024` purged evaluation and sealed `2025–2026` holdout) alongside a post-2022 live-swap track—using VIX-scaled Black-Scholes put chains with an 8% bid-ask spread haircut and `$0.65`/leg fees. Variants clearing the 4-part **Income adoption bar** graduate from **Unvalidated (Income)** to **Backtested (estimated premiums)**, unblocking Stage 3 paper-order trials for those variants only while keeping live-chain uncertainty visible.

## Considered Options

- **Wait for `#689` option-chain snapshots before any validation** — rejected: requires years of live collection and cannot cover historical crash regimes (2011, 2018-Q4, 2020-Q1, 2022).
- **Build an in-app backtest tab like Stocks `step-6-backtest` or grant full `Validated` status** — rejected: synthetic flat-smile Black-Scholes quotes miss real bid-ask spreads, put skew and earnings IV crush, so displaying them as live-chain proof overstates confidence (same limit noted in `#712`).
- **Synthesize pre-launch 2x daily-reset ETF bars back to 2009** — rejected: fabricates price history; instead, unswappable pre-launch `<50%` IV mega-caps drop cleanly in the put-proxy track while an all-14-symbol underlying study tests Gates 1, 3, 4 and 5 across all 17 years.

## Consequences

- Each of the four **Income variants** (*Monthly churn*, *Low-risk weekly*, *Set-and-forget*, *Aggressive assignment*) earns or fails **Backtested (estimated premiums)** independently; failing or inconclusive variants stay **Unvalidated (Income)**.
- Phase 2A ships only the pre-registered protocol, historical macro/VIX CSV manifest, read-only study script and synthetic fixture tests (`Door: two-way`), touching no live scan behaviour or labels.
- Phase 2B runs read-only on the mini PC after setting `scheduling.history_years` to `19` (keeps full calendar `2009` through `2027-12-29`) or `20` (through `2028-12-28`, max allowed; default `17` omits `2009`, `18` begins pruning `2009-01-02` on `2026-12-30`, and `ingestion_scheduler._run_nightly` passes `history_years()` to `_prune_old_rows`, which deletes rows older than `today - years * 365` globally across `ohlcv_daily`). Because raising `history_years` does not backfill the newly exposed `2009` prefix for already-stored symbols, run a one-time `POST /api/data/ingest` with the same `years` (`19` or `20`) and `"force_backfill": true` for the 14 non-index ETFs and leveraged partners plus `SPY` and the 6 pre-2010 mega-caps (`NVDA`, `AAPL`, `MSFT`, `AMZN`, `GOOGL`, `AVGO`); graduation and Stage 3 paper-order eligibility (`#1015`) apply only to variants Kenneth adopts from that report.
