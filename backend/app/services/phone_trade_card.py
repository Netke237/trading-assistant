"""The phone's read-only trade card (MOBILE-SCAN-RESULTS-812 T1).

Pure, no database, no FastAPI. `options_card_view` / `stock_card_view` turn ONE
stored candidate dict into a whitelist projection:

* only the fields named below are ever copied, so `cell_grant` (the token an
  open stock order must present), `backtest_artifact_*`, `regimeGate`,
  fundamentals and explanation blobs cannot leak;
* every value is type-checked (a bool is not a number, a non-finite number is
  not a number, text is capped); a bad value is None, never a guess, never 0;
* `persisted_result` blanks free text to '' and adds `<key>_unavailable: true`;
  both read as None here (the phone shows a dash).

A candidate that is not a dict or has no valid ticker returns None (the caller
answers "card unavailable").
"""
from __future__ import annotations

import math
import re

TEXT_MAX = 200
LIST_MAX = 20
_TICKER = re.compile(r"[A-Z][A-Z0-9.\-^]{0,14}")
_STATUS = frozenset({"PASS", "CAUTION", "REJECT", "PENDING", "NO_DATA", "Unvalidated"})
_DIRECTION = frozenset({"Bullish", "Bearish"})


def _usable(d: dict, key: str):
    """The stored value, or None when absent, blank, or flagged unavailable."""
    if d.get(f"{key}_unavailable") is True:
        return None
    return d.get(key)


def _num(d, key):
    if not isinstance(d, dict):
        return None
    v = _usable(d, key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v if math.isfinite(v) else None


def _text(d, key):
    if not isinstance(d, dict):
        return None
    v = _usable(d, key)
    return v[:TEXT_MAX] if isinstance(v, str) and v != "" else None


def _bool(d, key):
    v = _usable(d, key) if isinstance(d, dict) else None
    return v if isinstance(v, bool) else None


def _enum(d, key, allowed):
    v = _text(d, key)
    return v if v in allowed else None


def _sub(d, key):
    v = d.get(key)
    return v if isinstance(v, dict) else None


def _items(d, key):
    v = d.get(key)
    if not isinstance(v, list):
        return None
    return [x for x in v[:LIST_MAX] if isinstance(x, dict)]


def _pick(d, nums=(), texts=(), bools=()):
    out = {k: _num(d, k) for k in nums}
    out.update({k: _text(d, k) for k in texts})
    out.update({k: _bool(d, k) for k in bools})
    return out


def _numbers_list(d, key):
    v = d.get(key)
    if not isinstance(v, list):
        return None
    return [x for x in v[:LIST_MAX] if _num({"v": x}, "v") is not None]


def _alternatives(card):
    alts = _items(card, "alternatives")
    if alts is None:
        return None
    return [{**_pick(a, nums=("strike", "dte", "mid", "delta", "score", "rrRatio"),
                     texts=("expiry", "right", "reason", "blockedReason")),
             "contractConfidence": _enum(a, "contractConfidence", _STATUS)} for a in alts]


def _sentiment(card):
    s = _sub(card, "sentiment")
    if s is None:
        return None
    return _pick(s, nums=("conviction_pct",), texts=("state", "conviction_label", "interpretation"))


def _symbol(card):
    if not isinstance(card, dict):
        return None
    s = card.get("symbol")
    return s if isinstance(s, str) and _TICKER.fullmatch(s) else None


def _header(card, symbol, status_key):
    return {"symbol": symbol, "company": _text(card, "company"), "price": _num(card, "price"),
            "direction": _enum(card, "direction", _DIRECTION),
            status_key: _enum(card, status_key, _STATUS)}


def options_card_view(card) -> dict | None:
    symbol = _symbol(card)
    if symbol is None:
        return None
    out = _header(card, symbol, "finalStatus")
    out.update(_pick(card, nums=("stockScore", "contractScore", "rrRatio", "nextEventDays", "earningsDays",
                                 "netDebitCredit", "maxProfit", "maxLoss", "breakeven", "alternativesCount",
                                 "stopCostPct"),
                     texts=("contract", "nextEventLabel", "unvalidatedReason", "earningsReason",
                            "contractBlockedReason"),
                     bools=("earningsVeto", "earningsHold", "earningsUnknown", "isEtf", "noLiveQuote")))
    out["status"] = _enum(card, "status", _STATUS)
    out["stockConfidence"] = _enum(card, "stockConfidence", _STATUS)
    out["contractConfidence"] = _enum(card, "contractConfidence", _STATUS)
    out["spreadType"] = _enum(card, "spreadType", {"single", "bear_put", "bear_call"})
    out["stopCostStatus"] = _enum(card, "stopCostStatus", {"PASS", "CAUTION"})
    cd = _sub(card, "contractDetails")
    out["contractDetails"] = None if cd is None else _pick(
        cd, nums=("strike", "mid", "delta", "theta", "ivRank", "iv", "ivPercentile", "dte"),
        texts=("expiry", "right"))
    entry = _sub(card, "entry")
    out["entry"] = None if entry is None else _pick(entry, nums=("limit", "maxFill"), texts=("orderType",))
    ex = _sub(card, "exit")
    if ex is None:
        out["exit"] = None
    else:
        out["exit"] = _pick(ex, nums=("invalidation", "premiumStop", "timeStopDays", "target", "stockStopLoss"),
                            texts=("rrRiskBasis", "targetSource"))
        targets = _items(ex, "targets")
        out["exit"]["targets"] = None if targets is None else [
            _pick(t, nums=("targetPrice", "stockPrice", "estimatedOptionPrice")) for t in targets]
        stop = _sub(ex, "finalStop")
        out["exit"]["finalStop"] = None if stop is None else _pick(
            stop, nums=("price", "structuralPrice", "atrFloorPrice", "distanceDollar", "atr"),
            texts=("source", "stopSource", "structuralSource", "computedAt"))
    out["alternatives"] = _alternatives(card)
    legs = _items(card, "legs")
    out["legs"] = None if legs is None else [
        _pick(leg, nums=("strike", "qty", "bid", "ask"), texts=("right", "expiry", "action")) for leg in legs]
    out["sentiment"] = _sentiment(card)
    sb = _sub(card, "stockBreakdown")
    out["stockBreakdown"] = None if sb is None else _pick(
        sb, nums=("trend", "pullback", "trigger", "event", "volatility"))
    cb = _sub(card, "contractBreakdown")
    out["contractBreakdown"] = None if cb is None else _pick(
        cb, nums=("dteFit", "delta", "ivAttractiveness", "liquidity", "spread"))
    return out


def stock_card_view(card) -> dict | None:
    symbol = _symbol(card)
    if symbol is None:
        return None
    out = _header(card, symbol, "stock_status")
    out.update(_pick(card, nums=("stock_score", "shares", "dollar_risk", "dollar_size", "confidence",
                                 "sector_rs_pct", "next_event_days", "earnings_days"),
                     texts=("sizing_basis", "confidence_text", "next_event_label", "params_horizon",
                            "params_source"),
                     bools=("earnings_veto", "profile_overridden")))
    st = _sub(card, "strategy")
    if st is None:
        out["strategy"] = None
    else:
        out["strategy"] = _pick(st, nums=("entry_price", "stop_price", "target_price", "rr_ratio", "atr"),
                                texts=("strategy",))
        out["strategy"]["targets"] = _numbers_list(st, "targets")
    bt = _sub(card, "backtest")
    out["backtest"] = None if bt is None else _pick(
        bt, nums=("n_trades", "win_rate", "total_return_pct", "max_drawdown_pct", "expectancy", "sharpe",
                  "confidence", "n_time_exits", "hold_max_days"),
        texts=("summary_text",), bools=("passes_gate",))
    flags = _items(card, "gate_flags")
    out["gate_flags"] = None if flags is None else [_pick(f, texts=("gate", "status", "detail")) for f in flags]
    cv = _sub(card, "cell_verdict")
    if cv is None:
        out["cell_verdict"] = None
    else:
        out["cell_verdict"] = _pick(cv, texts=("state", "reason"))
        crit = cv.get("failed_criteria")
        out["cell_verdict"]["failed_criteria"] = None if not isinstance(crit, list) else [
            c[:TEXT_MAX] for c in crit[:LIST_MAX] if isinstance(c, str) and c != ""]
    out["sentiment"] = _sentiment(card)
    return out
