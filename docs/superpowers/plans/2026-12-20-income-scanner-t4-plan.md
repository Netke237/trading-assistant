# Income Scanner T4 (#922) — Universe Qualification Plan (Core Slice)

**Part of:** #915 (Income / Wheel scanner, stage 1: scan and display only)
**Ticket:** #922 (`INCOME-SCANNER-T4`)
**Branch:** `board/income-scanner-t4-08cda5c0`
**Door:** two-way (no orders, broker calls, deletions, schema changes, or messages)

> **Scope note (after plan audit rounds 1–4):** All gate findings in rounds 3–4 (and 4 of 5 in round 1) came from re-implementing an XBRL SEC EDGAR snapshot parser inside `income_universe.py` because pre-existing `backend/app/data/edgar.py` defects are reachable via `edgar.get_snapshot`. The universe / market-cap / ETF qualification itself passed round 2 with **zero gate findings**. Per `audit_rule` ("split work, don't loop forever") and Kenneth's go-ahead on `#922`, T4 delivers the clean core universe qualification slice with `fundamentals_score: None` (displayed as `—`, never `0`). A separate follow-up issue against `main` will track fixing `edgar.py` and wiring the displayed fundamentals score back into Income (T4b).

## Scope

1. `backend/app/services/income_universe.py` (new — contains `income` in stem so `test_income_never_reaches_orders.py` covers it):
   - `select_universe(cfg: dict, *, beginner_only: bool = False) -> list[str]`:
     - Normalizes symbols (`strip().upper()`), drops empty strings, deduplicates preserving first-seen order.
     - `beginner_only=True` → `cfg["universe"]["beginner_etfs"]`.
     - `beginner_only=False` → `cfg["universe"]["mega_caps"]` + `cfg["universe"]["beginner_etfs"]`.
   - `fetch_market_cap(symbol: str) -> float | None`:
     - Direct uncached `yfinance.Ticker(symbol).info` (does NOT use `app.data.market._market_cap_cache`, which caches transient `None` forever).
     - Requires `info.get("currency") == "USD"` (exact case-sensitive match; rejects missing/`None`, `"JPY"`, `"EUR"`, `"GBp"`, etc., so non-USD market caps are never compared to the USD threshold or displayed as `$X.XXB` — fixes `T4-CORE-P1-F1`).
     - Validates `info.get("marketCap")` is a finite, non-bool, strictly positive number (`> 0`). Returns `None` on any exception or invalid/non-USD value.
   - `qualify_universe(cfg: dict, *, beginner_only: bool = False, symbols: list[str] | None = None, market_cap_fn=None) -> tuple[list[IncomeCandidate], list[DroppedStock]]`:
     - Leveraged ETF set = `{v.strip().upper() for v in cfg["leveraged_mapping"].values() if isinstance(v, str) and v.strip()}`.
     - Beginner ETF set = `{s.strip().upper() for s in cfg["universe"]["beginner_etfs"] if isinstance(s, str) and s.strip()}`.
     - `min_b_d = Decimal(str(cfg["universe"]["min_market_cap_billion"]))`; `min_cap_usd = min_b_d * Decimal("1000000000")`.
     - Per symbol (normalized & deduplicated preserving order):
       - If `beginner_only` and `sym not in beginner_etf_set`: drop (`gate="universe"`, `"not in beginner ETF-only list"`).
       - Else if `sym in leveraged_etfs`: pass (`qualification="leveraged_etf"`, no market-cap fetch).
       - Else if `sym in beginner_etf_set`: pass (`qualification="beginner_etf"`, no market-cap fetch).
       - Else:
         - Call `cap = cap_fn(sym)` (defaults to `fetch_market_cap`; catch exceptions → `cap = None`).
         - Validate finite non-bool strictly positive number; if invalid → drop (`gate="universe"`, `"market cap unavailable"`).
         - Exact `Decimal(str(cap))` comparison against `min_cap_usd`:
           - If `< min_cap_usd`: format `cap_b_down` with `ROUND_DOWN` to `0.01`; if `0.00` (`< $10M`), use `"< $0.01B"` (never `"$0.00B"`). Drop with `gate="universe"`.
           - Else: format `market_cap_billion` with `ROUND_HALF_UP` to `0.01`. Append `IncomeCandidate(symbol=sym, mapped_from=None, qualification="market_cap", market_cap_billion=cap_b_disp, fundamentals_score=None)`.

2. `backend/app/schemas/income.py` (edit):
   - Extend `IncomeScanRequest` with `beginner_only: bool = False`.
   - Extend `IncomeCandidate` with `qualification: Literal["market_cap", "leveraged_etf", "beginner_etf"] | None = None`, `market_cap_billion: float | None = None`, `fundamentals_score: int | None = None`, `fundamentals_quality: str | None = None`, `fundamentals_risk: str | None = None`.
   - Extend `IncomeScanResult` with `beginner_only: bool = False`.

3. `backend/app/routers/income.py` (edit):
   - Call `income_universe.qualify_universe(cfg, beginner_only=body.beginner_only)` (skipping universe qualification and leaving lists empty when `market_safety.verdict == "unsafe"` once T3 merges!).

4. `frontend/lib/incomeScan.ts` + `frontend/app/(frame)/screener/step-1-income/page.tsx` + `page.module.css` (edit):
   - Add `beginner_only?: boolean` to `IncomeScanResult` and optional `beginnerOnly?: boolean` 3rd param to `runIncomeScan`.
   - Add checkbox `"Beginner list (ETFs only)"` (`weight={400}` label).
   - Display candidate qualification tag, market cap (`$X.XXB` or `—`, never `$0B`), and fundamentals (`score/100 · quality` or `—`, never `0/100`).
