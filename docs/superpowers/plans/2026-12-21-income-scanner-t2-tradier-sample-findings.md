# Income scanner T2: live Tradier put-chain sample (findings)

Ticket #920, spec #915. Recorded 2026-12-21 11:52 ET with `backend/scripts/tradier_chain_raw_sample.py` (GET only, production API, `/v1/markets/clock` state `open`). 2,410 rows over NVDA, NVDL, QQQ, AAPL, IWM, SMH, two expiries each. Sanitized subset: `backend/tests/fixtures/income/tradier_put_chain_in_session_2026-12-21.json` (raw Tradier rows, no credentials). The full capture stays local (`backend/scripts/out/` is git-ignored).

## Answers

**(a) Per-contract mid IV: `greeks.mid_iv`, decimal (0.47 = 47%).** Confirmed. There is **no top-level `implied_volatility`** key on any of the 2,410 rows, so a reader of that key gets nothing. T5 must read `greeks.mid_iv` and multiply by 100 for the 0-100 gate scale. `greeks.smv_vol` (ORATS smoothed vol) is present too and stays unused.

**(b) Timestamps.** `bid_date`, `ask_date`, `trade_date` are epoch **milliseconds** (13 digits). `greeks.updated_at` is a UTC string (`YYYY-MM-DD HH:MM:SS`). In session the two-sided rows have a median bid age of 12 s, a median ask age of 10 s; the maximum was 2.4 h (bid) on a thin strike. The spec's per-side "bid's own timestamp" test is therefore workable.

**(c) "0 means no usable quote" is only half right. Spec correction for T5:**
- `mid_iv == 0.0` on 86 rows, but **83 of them have a positive bid**: deep in-the-money puts (delta about -1.0) where Tradier's solver returned no IV while the quote is real. Rule: IV 0 means "no IV for this contract", not "no quote". Treat it as missing IV (finite and > 0 is already the spec's rule); do not infer anything about the bid from it.
- `bid == 0` with a positive `mid_iv` on **348 rows**: the IV is then derived from the ask only. A zero bid is a no-credit contract whatever `mid_iv` says (matches the spec's one-sided rule).
- `ask == 0` never occurred.
- `delta == 0.0` on 283 rows (far out-of-the-money or dead quotes): the spec's "missing or zero delta shows 'no delta'" rule is needed and sufficient.

## Other observations for T5/T6

- At-the-money IV around 30 DTE: NVDA about 0.47, QQQ about 0.21, AAPL about 0.28-0.31, so NVDA is under 50% and would map to NVDL (mid IV about 1.0-1.8 across strikes, wide and noisy: the ATM pick must use the strike nearest the stock price, not an average).
- NVDL spreads are wide (for example bid 1.19 / ask 3.05 at strike 13.5), which supports ranking on bid-based credit.
- Greeks `updated_at` was 15:59:05 UTC (10:59 ET) for a 11:52 ET capture: greeks lag quotes by up to about an hour, so IV and delta can be older than the bid.
