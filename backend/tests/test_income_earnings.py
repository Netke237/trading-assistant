"""INCOME-SCANNER-T11 (#929): Gate 7, earnings inside the put's life."""
from __future__ import annotations

import copy
from datetime import date, datetime

import pytest

from app.data import market
from app.schemas.income import IncomeCandidate, IncomePut
from app.services import income_config, income_earnings

TODAY = date(2026, 12, 21)
EXPIRY = "2027-01-22"


def _put(expiry: str | None = EXPIRY) -> IncomePut:
    return IncomePut(strike=90, expiry=expiry, dte=32, credit=4.8, credit_fill_pct=0, yield_pct=5.33,
                     chance_of_profit_pct=70, assigned_price=85.2, breakeven_distance_pct=14.8,
                     collateral=9000, contracts=1, buy_back_price=2.4, profit_take_pct=50,
                     quote_live=True)


def _cand(symbol="NVDA", rank=1, *, expiry: str | None = EXPIRY, mapped_from=None) -> IncomeCandidate:
    return IncomeCandidate(symbol=symbol, mapped_from=mapped_from, put=_put(expiry), put_rank=rank)


def _cfg(action="flag") -> dict:
    cfg = copy.deepcopy(income_config.load_income_rules())
    cfg["earnings"]["action"] = action
    return cfg


def _gate(cands, answer, *, action="flag"):
    fn = answer if callable(answer) else (lambda _sym: answer)
    return income_earnings.apply_earnings_gate(_cfg(action), cands, lookup_fn=fn, today_et=TODAY)


def _never(sym):
    raise AssertionError(f"no earnings lookup expected, got {sym}")


@pytest.mark.parametrize("symbol, subject", [
    ("NVDL", "NVDA"), ("TQQQ", "QQQ"), ("TSLA", "TSLA"), ("BA", "BA"),
])
def test_a_leveraged_fund_is_judged_on_its_company(symbol, subject):
    assert income_earnings.earnings_subject(_cfg(), symbol) == subject


@pytest.mark.parametrize("when", [date(2027, 1, 15), date(2027, 1, 22), TODAY])
def test_a_report_from_today_to_expiry_is_inside(when):
    (c,), dropped = _gate([_cand()], (when, False))
    assert (c.earnings_status, c.earnings_date, c.earnings_symbol) == ("inside", when.isoformat(), "NVDA")
    assert c.earnings_text == f"NVDA reports {when.isoformat()}, inside the put's life (expires 2027-01-22)"
    assert dropped == []


def test_a_report_after_expiry_is_clear():
    (c,), dropped = _gate([_cand()], (date(2027, 1, 23), False), action="drop")
    assert (c.earnings_status, c.earnings_date) == ("clear", "2027-01-23")
    assert c.earnings_text == "next report 2027-01-23 (NVDA), after the 2027-01-22 expiry"
    assert dropped == []


@pytest.mark.parametrize("answer, expiry, text", [
    ((None, True), EXPIRY, "unknown: lookup failed for NVDA"),
    ((None, False), EXPIRY, "unknown: no date on file for NVDA"),
    ((date(2026, 12, 20), False), EXPIRY, "unknown: no date on file for NVDA"),
    ((date(2027, 1, 15), False), None, "unknown: no expiry to compare"),
])
def test_unknown_is_never_clear_and_never_dropped(answer, expiry, text):
    (c,), dropped = _gate([_cand(expiry=expiry)], answer, action="drop")
    assert (c.earnings_status, c.earnings_text, c.put_rank) == ("unknown", text, 1)
    assert dropped == []


@pytest.mark.parametrize("symbol", ["QQQ", "TQQQ"])
def test_an_etf_has_no_earnings_and_is_not_looked_up(symbol):
    (c,), dropped = _gate([_cand(symbol)], _never, action="drop")
    assert (c.earnings_status, c.earnings_text, c.earnings_date) == ("not_applicable", "none (ETF)", None)
    assert dropped == []


def test_a_single_stock_fund_uses_the_company_date():
    asked: list[str] = []

    def lookup(sym):
        asked.append(sym)
        return date(2027, 1, 15), False

    (c,), _ = _gate([_cand("NVDL", mapped_from="NVDA")], lookup)
    assert (c.earnings_status, c.earnings_symbol) == ("inside", "NVDA")
    assert c.earnings_text.startswith("NVDA reports 2027-01-15")
    assert asked == ["NVDA"]


def _three(mapped_from=None):
    middle = _cand("NVDL" if mapped_from else "NVDA", 2, mapped_from=mapped_from)
    return [_cand("TSLA", 1), middle, _cand("AAPL", 3)]


def _nvda_inside(sym):
    return (date(2027, 1, 15), False) if sym == "NVDA" else (date(2027, 3, 1), False)


def test_flag_keeps_the_order_and_ranks():
    out, dropped = _gate(_three(), _nvda_inside, action="flag")
    assert [(c.symbol, c.put_rank, c.earnings_status) for c in out] == [
        ("TSLA", 1, "clear"), ("NVDA", 2, "inside"), ("AAPL", 3, "clear")]
    assert dropped == []


@pytest.mark.parametrize("mapped_from, symbol, tail", [
    (None, "NVDA", ""), ("NVDA", "NVDL", "; mapped from NVDA"),
])
def test_drop_removes_the_inside_put_and_renumbers(mapped_from, symbol, tail):
    out, dropped = _gate(_three(mapped_from), _nvda_inside, action="drop")
    assert [(c.symbol, c.put_rank) for c in out] == [("TSLA", 1), ("AAPL", 2)]
    assert [(d.symbol, d.gate, d.reason) for d in dropped] == [(
        symbol, "earnings",
        "Earnings inside the put's life: NVDA reports 2027-01-15, the 2027-01-22 put expires after it" + tail)]


def test_a_candidate_without_a_put_is_not_looked_up():
    (c,), dropped = _gate([IncomeCandidate(symbol="NVDA")], _never, action="drop")
    assert (c.earnings_status, c.earnings_text, c.earnings_symbol) == ("not_checked", None, None)
    assert dropped == []


def test_one_lookup_per_company_per_scan():
    asked: list[str] = []

    def lookup(sym):
        asked.append(sym)
        return None, False

    _gate([_cand("NVDA", 1), _cand("NVDL", 2, mapped_from="NVDA")], lookup)
    assert asked == ["NVDA"]


_FAIL = market.EarningsLookupError("down")
_D = date(2027, 1, 15)


@pytest.mark.parametrize("tradier, yf, expected, yf_asked", [
    (_D, _FAIL, (_D, False), False),
    (None, _D, (_D, False), True),
    (_FAIL, None, (None, True), True),
    (None, _FAIL, (None, True), True),
    (None, None, (None, False), True),
    (_FAIL, _D, (_D, False), True),
    (datetime(2027, 1, 15, 16, 30), None, (_D, False), False),
])
def test_tradier_first_then_yfinance(monkeypatch, tradier, yf, expected, yf_asked):
    asked: list[str] = []

    def source(value, name):
        def fn(_sym):
            asked.append(name)
            if isinstance(value, Exception):
                raise value
            return value
        return fn

    monkeypatch.setattr(market, "tradier_next_earnings_date", source(tradier, "tradier"))
    monkeypatch.setattr(market, "yfinance_next_earnings_date", source(yf, "yfinance"))
    got = income_earnings.lookup_next_earnings("NVDA")
    assert got == expected
    assert type(got[0]) is type(expected[0])
    assert asked == (["tradier", "yfinance"] if yf_asked else ["tradier"])
