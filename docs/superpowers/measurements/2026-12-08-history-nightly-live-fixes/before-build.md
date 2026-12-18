# HISTORY-NIGHTLY-LIVE-FIXES: measurements before the build (2026-12-08)

Read-only: `SELECT`s on the local Postgres and Alpaca market-data requests. No write anywhere.

## Feed (SIP vs IEX)
- SIP with `end` = today: 403 "subscription does not permit querying recent SIP data". With `end` = now - 20 min: 200, including the latest day.
- 30 symbols since 2020-07: IEX lacks 2021-10-25 for 20, SIP lacks no day; IEX volume / SIP volume median 0.031 (p5 0.013, p95 0.066); close difference median 0.02 %, p99 0.15 %, max 2.3 %.

## Strategy signals, IEX vs SIP
333 Alpaca-basis symbols, every second trading day of the last 20 up to 2026-12-07 (10 days), both directions, default parameters, adjusted bars from 2020-07-27.

| Signal | Both | Only IEX (today) | Only SIP |
|---|---:|---:|---:|
| Pullback to EMA | 358 | 128 | 62 |
| Breakout from base | 16 | 8 | 8 |
| MA crossover | 636 | 1 | 7 |
| RSI mean reversion | 2 | 0 | 0 |
| Bollinger mean reversion | 97 | 2 | 10 |
| VWAP (daily) mean reversion | 52 | 15 | 17 |
| Pre-breakout setup | 37 | 34 | 28 |
| Fibonacci pullback | 2524 | 58 | 72 |

Stop price where both fire (1,161 cases): median difference 0.11 %, p95 0.46 %, p99 0.79 %.

## Switch replay (244 symbols with a seam)
Prototype of plan section 3 on stored rows against SIP: 233 unchanged (no Tiingo request), 2 unexplained (a dividend whose ex-date bar was not yet settled), 9 non-uniform. One symbol (STX) has a reference close more than 0.5 % from the stored one.

## Reuse of stored history (plan 5.1)
286 single-provider or seam-less symbols: 212 pass the five-date and omitted-day checks (69 seam-less, 31 Tiingo, 112 yfinance). Of those, 180 agree with SIP within 0.1 % on every day. The 7-day freshness and event conditions of 5.1 were not part of this count.
