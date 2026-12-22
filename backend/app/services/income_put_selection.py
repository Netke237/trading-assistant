"""INCOME-SCANNER-T9 (#927): Gate 6, the put to sell for Monthly churn, with its card numbers.

For each candidate that passed Gates 1-5, every put row of its own (post-swap) chain is priced:

- credit = the bid (`sellBid`), or `put_selection.credit_fill_pct_between_bid_and_ask` of the way
  to the ask, rounded DOWN to the cent; never rebuilt from mid and spread. A bid of 0 or less is
  "no bid": no credit, never picked.
- yield = credit / strike; chance of profit = 1 - |delta| (an approximation; delta missing, 0 or
  above 1 in size = "no delta", never 100%); price if assigned = strike - credit (also the
  breakeven at expiry); breakeven distance = (price - assigned price) / price; collateral =
  strike x 100 x `put_selection.contracts`; buy-back = credit x (100 - profit_take_pct) / 100,
  rounded DOWN to the cent.
- open interest and spread limits are contract_rules.yaml's hard_reject values (read, not copied);
  spread = (ask - bid) / mid, as contract_validator computes it.

Money is rounded to the cent and percents to 2 decimals (ROUND_HALF_UP), and every rule is decided
on the rounded value, so what the screen shows is what was tested. Boundaries are inclusive.

Picking: live rows first (liveness is the bid's own age, set by income_chain); then the T8 tier
steers the strike: `atm_put` -> highest qualifying strike, `otm_put` -> lowest. Ranking across
stocks: live before not live, higher yield, lower weekly RSI, then the incoming (T8) order.
A chain with no qualifying put drops at `put_selection`; a data gap from Gate 2 (no chain, no IV,
no expiry in window) stays listed, not ranked.

SAFETY: Income code never imports an order, broker, exposure, daily-risk or auto-trade module
(tests/test_income_never_reaches_orders.py). This picks a put to DISPLAY; nothing is sent.
"""
from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any

from app.schemas.income import DroppedStock, IncomeCandidate, IncomePut
from app.scoring.contract_validator import hard_reject_liquidity_limits

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")
_HUNDRED = Decimal("100")

MODE_LABELS = {
    "monthly_churn": "Monthly churn",
    "low_risk_weekly": "Low-risk weekly",
    "set_and_forget": "Set-and-forget",
    "aggressive_assignment": "Aggressive assignment",
}

# First failed rule per row, in the order the rules are checked.
_FAIL_ORDER = ("no_bid", "crossed", "no_ask", "outside_window", "no_delta", "open_interest",
               "spread", "yield", "chance_of_profit", "breakeven")

_GAP_NOTE = {"no_chain": "no chain", "no_iv": "no IV", "no_expiry_in_window": "no expiry in window",
             "not_checked": "IV not checked", "below_min": "IV below the minimum"}


def _dec(val: Any) -> Decimal | None:
    """A finite number as Decimal (via str, so 4.6 stays 4.6); None for anything else."""
    if isinstance(val, bool) or not isinstance(val, (int, float, Decimal)):
        return None
    if isinstance(val, float) and not math.isfinite(val):
        return None
    d = Decimal(str(val))
    return d if d.is_finite() else None


def _pct2(d: Decimal) -> Decimal:
    return d.quantize(_CENT, rounding=ROUND_HALF_UP)


def _f(d: Decimal | None) -> float | None:
    return None if d is None else float(d)


def _fmt(v: Any) -> str:
    """A config number as text: 5 -> '5', 7.5 -> '7.5'."""
    return f"{float(v):g}"


def _fail_text(fail: str, mode_cfg: dict, min_oi: int, max_spread_pct: Decimal) -> str:
    return {
        "no_bid": "no bid",
        "crossed": "crossed quote",
        "no_ask": "no ask",
        "outside_window": "outside the day window",
        "no_delta": "no delta",
        "open_interest": f"open interest under {min_oi}",
        "spread": f"spread over {_fmt(max_spread_pct)}%",
        "yield": f"yield under {_fmt(mode_cfg['min_yield_pct'])}%",
        "chance_of_profit": f"chance of profit under {_fmt(mode_cfg['min_chance_of_profit_pct'])}%",
        "breakeven": f"breakeven under {_fmt(mode_cfg['breakeven_buffer_min_pct'])}% below the price",
    }[fail]


def evaluate_put_row(cfg: dict, row: dict, *, spot: float, mode: str) -> dict:
    """The card numbers for one Income chain row, plus `fail`: None or the first failed rule."""
    ps = cfg["put_selection"]
    mode_cfg = ps["modes"][mode]
    min_oi, max_spread_frac = hard_reject_liquidity_limits()
    max_spread_pct = Decimal(str(max_spread_frac)) * _HUNDRED
    contracts = int(ps["contracts"])
    fill = Decimal(str(ps["credit_fill_pct_between_bid_and_ask"]))
    keep = Decimal(str(100 - ps["profit_take_pct"]))

    strike = Decimal(str(row["strike"]))
    spot_d = _dec(spot)
    bid = _dec(row.get("sellBid"))
    ask = _dec(row.get("sellAsk"))
    has_bid = bool(row.get("hasBid")) and bid is not None and bid > 0

    credit = None
    if has_bid:
        credit = bid
        if fill > 0 and ask is not None and ask >= bid:
            credit = (bid + (ask - bid) * fill / _HUNDRED).quantize(_CENT, rounding=ROUND_DOWN)

    delta = _dec(row.get("delta"))
    cop = None
    if delta is not None and delta != 0 and abs(delta) <= 1:
        cop = _pct2((1 - abs(delta)) * _HUNDRED)

    yield_pct = assigned = distance = buy_back = None
    if credit is not None:
        yield_pct = _pct2(credit / strike * _HUNDRED)
        assigned = (strike - credit).quantize(_CENT, rounding=ROUND_HALF_UP)
        buy_back = (credit * keep / _HUNDRED).quantize(_CENT, rounding=ROUND_DOWN)
        if spot_d is not None and spot_d > 0:
            distance = _pct2((spot_d - assigned) / spot_d * _HUNDRED)

    spread = None
    if bid is not None and ask is not None and (bid + ask) > 0:
        spread = _pct2((ask - bid) / ((bid + ask) / 2) * _HUNDRED)

    oi = row.get("openInterest")
    dte = row.get("dte")
    quote_live = bool(row.get("quoteLive"))
    iv = _dec(row.get("sellIvPct"))

    fail = None
    if not has_bid:
        fail = "no_bid"
    elif row.get("crossed") or (ask is not None and bid > ask):
        fail = "crossed"
    elif ask is None or ask <= 0:
        fail = "no_ask"
    elif not isinstance(dte, int) or not (mode_cfg["dte_min"] <= dte <= mode_cfg["dte_max"]):
        fail = "outside_window"
    elif cop is None:
        fail = "no_delta"
    elif not isinstance(oi, int) or oi < min_oi:
        fail = "open_interest"
    elif spread is None or spread > max_spread_pct:
        fail = "spread"
    elif yield_pct < Decimal(str(mode_cfg["min_yield_pct"])):
        fail = "yield"
    elif cop < Decimal(str(mode_cfg["min_chance_of_profit_pct"])):
        fail = "chance_of_profit"
    elif distance is None or distance < Decimal(str(mode_cfg["breakeven_buffer_min_pct"])):
        fail = "breakeven"

    return {
        "option_symbol": row.get("optionSymbol"),
        "strike": row["strike"],
        "expiry": row.get("expiry"),
        "dte": dte,
        "bid": _f(bid),
        "ask": _f(ask),
        "credit": _f(credit),
        "credit_fill_pct": float(fill),
        "yield_pct": _f(yield_pct),
        "delta": _f(delta),
        "chance_of_profit_pct": _f(cop),
        "assigned_price": _f(assigned),
        "breakeven_distance_pct": _f(distance),
        "collateral": float(strike * _HUNDRED * contracts),
        "contracts": contracts,
        "buy_back_price": _f(buy_back),
        "profit_take_pct": float(ps["profit_take_pct"]),
        "open_interest": oi if isinstance(oi, int) else None,
        "spread_pct": _f(spread),
        "iv_pct": _f(_pct2(iv)) if iv is not None else None,
        "quote_state": row.get("quoteState"),
        "quote_live": quote_live,
        "bid_age_s": row.get("bidAgeS"),
        "labels": [] if quote_live else ["not live"],
        "fail": fail,
    }


def _pick(cands: list[dict], tier: str | None) -> dict:
    """Live rows first; then the tier steers: OTM -> lowest strike, otherwise highest."""
    pool = [r for r in cands if r["quote_live"]] or cands
    key = lambda r: Decimal(str(r["strike"]))  # noqa: E731
    return min(pool, key=key) if tier == "otm_put" else max(pool, key=key)


def apply_put_selection(
    cfg: dict,
    candidates: list[IncomeCandidate],
    *,
    mode: str,
    chain_fn: Callable[..., dict],
    spot_fn: Callable[[str], float | None],
    today_et: date | None = None,
) -> tuple[list[IncomeCandidate], list[DroppedStock]]:
    """Gate 6 on every candidate's own symbol. Returns (ranked candidates then unranked, dropped)."""
    mode_cfg = cfg["put_selection"]["modes"][mode]
    min_oi, max_spread_frac = hard_reject_liquidity_limits()
    max_spread_pct = Decimal(str(max_spread_frac)) * _HUNDRED
    ranked: list[IncomeCandidate] = []
    unranked: list[IncomeCandidate] = []
    dropped: list[DroppedStock] = []

    for cand in candidates:
        tail = f"; mapped from {cand.mapped_from}" if cand.mapped_from else ""
        if cand.iv_status != "pass":
            note = _GAP_NOTE.get(cand.iv_status, cand.iv_status)
            unranked.append(cand.model_copy(update={"put_note": f"not ranked: {note}"}))
            continue
        try:
            chain = chain_fn(cand.symbol, int(mode_cfg["dte_min"]), int(mode_cfg["dte_max"]),
                             today_et=today_et)
            spot = spot_fn(cand.symbol)
        except Exception as exc:
            logger.warning("income put selection: chain or price failed for %s: %s", cand.symbol, exc)
            unranked.append(cand.model_copy(update={"put_note": "not ranked: no chain"}))
            continue
        rows = (chain.get("rows") or []) if chain.get("status") == "ok" else []
        if not rows:
            unranked.append(cand.model_copy(update={"put_note": "not ranked: no chain"}))
            continue
        spot_d = _dec(spot)
        if spot_d is None or spot_d <= 0:
            unranked.append(cand.model_copy(update={"put_note": "not ranked: no price for the breakeven"}))
            continue

        evaluated = [evaluate_put_row(cfg, r, spot=spot, mode=mode) for r in rows]
        passing = [e for e in evaluated if e["fail"] is None]
        if not passing:
            counts = {f: sum(1 for e in evaluated if e["fail"] == f) for f in _FAIL_ORDER}
            parts = [f"{n} {_fail_text(f, mode_cfg, min_oi, max_spread_pct)}"
                     for f, n in counts.items() if n]
            dropped.append(DroppedStock(
                symbol=cand.symbol, gate="put_selection",
                reason=(f"No put meets {MODE_LABELS.get(mode, mode)} ({chain.get('expiry')}, "
                        f"{chain.get('dte')} days): {len(evaluated)} checked; {', '.join(parts)}{tail}")))
            continue
        best = _pick(passing, cand.rsi_tier)
        put = IncomePut(**{k: v for k, v in best.items() if k != "fail"})
        ranked.append(cand.model_copy(update={"put": put}))

    inf = float("inf")
    ranked.sort(key=lambda c: (0 if c.put.quote_live else 1, -c.put.yield_pct,
                               c.weekly_rsi if c.weekly_rsi is not None else inf))
    ranked = [c.model_copy(update={"put_rank": i}) for i, c in enumerate(ranked, start=1)]
    return ranked + unranked, dropped
