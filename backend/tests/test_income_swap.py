"""INCOME-SCANNER-T6 (#924): leveraged-partner swap after the Gate 2 IV check.

A stock under the minimum absolute ATM IV with a mapped partner is replaced by the partner;
the partner's own chain supplies the IV and the card shows only the partner's numbers, with
the original as `mapped_from`. A stock with no IV is never swapped.
"""
from __future__ import annotations

import copy
from datetime import date

import pytest

from app.schemas.income import IncomeCandidate
from app.services import income_chain, income_config, income_swap

TODAY = date(2026, 12, 21)
EXPIRY = "2027-01-22"
DTE = 32
QUOTE_INPUTS = (1_797_871_920.0, True, 0.0, 1800.0)


@pytest.fixture()
def cfg():
    return income_config.load_income_rules()


def _put(symbol: str, *, mid_iv: float | None, iv_rank: float | None = None,
         strike: float = 100.0, bid: float = 4.60, ask: float = 5.40,
         include_greeks: bool = True) -> dict:
    raw: dict = {
        "symbol": f"{symbol}270122P{int(strike * 1000):08d}",
        "root_symbol": symbol,
        "contract_size": 100,
        "expiration_date": EXPIRY,
        "option_type": "put",
        "strike": strike,
        "bid": bid,
        "ask": ask,
        "bid_date": 1_797_871_900_000,
        "ask_date": 1_797_871_910_000,
        "open_interest": 500,
        "volume": 100,
    }
    if iv_rank is not None:
        raw["iv_rank"] = iv_rank
        raw["ivRank"] = iv_rank
    if include_greeks:
        greeks: dict = {"delta": -0.40}
        if mid_iv is not None:
            greeks["mid_iv"] = mid_iv
        raw["greeks"] = greeks
    return raw


def _ok_chain(symbol: str, raw: dict) -> dict:
    row = income_chain.build_income_put_row(raw, symbol=symbol, expiry=EXPIRY, dte=DTE,
                                            quote_inputs=QUOTE_INPUTS)
    assert row is not None
    return {"status": "ok", "expiry": EXPIRY, "dte": DTE, "rows": [row], "reason": None}


class _Market:
    """Stub chain + spot sources keyed by symbol; records every chain fetch."""

    def __init__(self, chains: dict[str, dict], *, raising: set[str] | None = None):
        self.chains = chains
        self.raising = raising or set()
        self.fetched: list[tuple[str, int, int]] = []

    def chain(self, symbol, dte_min, dte_max, **_kw):
        self.fetched.append((symbol, dte_min, dte_max))
        if symbol in self.raising:
            raise RuntimeError("transient Tradier failure")
        if symbol not in self.chains:
            raise AssertionError(f"unexpected chain fetch for {symbol}")
        return self.chains[symbol]

    @staticmethod
    def spot(_symbol):
        return 100.0


def _candidate(symbol: str, qualification: str, **extra) -> IncomeCandidate:
    return IncomeCandidate(symbol=symbol, qualification=qualification, **extra)


def _run(cfg, originals: list[IncomeCandidate], market: _Market, *, beginner_only: bool = False):
    """T5 enrichment of the originals, then the T6 swap, both on the same stub market."""
    enriched = income_chain.enrich_candidates_with_iv(
        cfg, originals, mode="monthly_churn", chain_fn=market.chain, spot_fn=market.spot, today_et=TODAY)
    return income_swap.apply_leveraged_swap(
        cfg, enriched, mode="monthly_churn", beginner_only=beginner_only,
        chain_fn=market.chain, spot_fn=market.spot, today_et=TODAY)


def _syms(cands):
    return [c.symbol for c in cands]


def _fetch_count(market: _Market, symbol: str) -> int:
    return sum(1 for s, *_ in market.fetched if s == symbol)


# ── Known answers from the spec ────────────────────────────────────────────────

def test_iv_45_with_rank_80_is_swapped_to_its_partner_with_partner_numbers_only(cfg):
    market = _Market({
        "NVDA": _ok_chain("NVDA", _put("NVDA", mid_iv=0.45, iv_rank=80)),
        "NVDL": _ok_chain("NVDL", _put("NVDL", mid_iv=0.62)),
    })
    nvda = _candidate("NVDA", "market_cap", market_cap_billion=3000.0, fundamentals_score=81,
                      fundamentals_quality="Strong", fundamentals_risk="Low",
                      fundamentals_flags=["incomplete_fundamentals"])
    cands, dropped = _run(cfg, [nvda], market)

    assert _syms(cands) == ["NVDL"]
    nvdl = cands[0]
    assert nvdl.mapped_from == "NVDA"
    assert nvdl.qualification == "leveraged_etf"
    assert nvdl.iv_status == "pass"
    assert nvdl.atm_iv_display == "62.00%"
    assert nvdl.atm_iv_pct == pytest.approx(62.0)
    # nothing from the original leaks onto the partner's card
    assert nvdl.market_cap_billion is None
    assert nvdl.fundamentals_score is None
    assert nvdl.fundamentals_quality is None
    assert nvdl.fundamentals_risk is None
    assert nvdl.fundamentals_flags == []
    # the original is shown only as "mapped from"
    assert dropped == []
    # partner fetched once, on the same mode band
    assert ("NVDL", 25, 35) in market.fetched
    assert _fetch_count(market, "NVDL") == 1


def test_iv_60_with_rank_20_passes_unswapped(cfg):
    market = _Market({"TSLA": _ok_chain("TSLA", _put("TSLA", mid_iv=0.60, iv_rank=20))})
    cands, dropped = _run(cfg, [_candidate("TSLA", "market_cap", market_cap_billion=900.0)], market)
    assert _syms(cands) == ["TSLA"]
    assert cands[0].mapped_from is None
    assert cands[0].iv_status == "pass"
    assert cands[0].market_cap_billion == 900.0
    assert dropped == []
    assert _fetch_count(market, "TSLL") == 0


# ── Drops ──────────────────────────────────────────────────────────────────────

def test_below_min_without_partner_drops_at_universe_gate(cfg):
    market = _Market({"XYZ": _ok_chain("XYZ", _put("XYZ", mid_iv=0.45))})
    cands, dropped = _run(cfg, [_candidate("XYZ", "market_cap", market_cap_billion=250.0)], market)
    assert cands == []
    assert len(dropped) == 1
    assert dropped[0].symbol == "XYZ"
    assert dropped[0].gate == "universe"
    assert dropped[0].reason == "IV 45.00% below 50% minimum; no leveraged partner"


def test_partner_below_min_drops_the_original_and_is_not_listed(cfg):
    market = _Market({
        "NVDA": _ok_chain("NVDA", _put("NVDA", mid_iv=0.45)),
        "NVDL": _ok_chain("NVDL", _put("NVDL", mid_iv=0.40)),
    })
    cands, dropped = _run(cfg, [_candidate("NVDA", "market_cap", market_cap_billion=3000.0)], market)
    assert cands == []
    assert [(d.symbol, d.gate) for d in dropped] == [("NVDA", "universe")]
    assert dropped[0].reason == (
        "IV 45.00% below 50% minimum; leveraged partner NVDL IV 40.00% also below 50% minimum"
    )


def test_custom_min_threshold_appears_in_drop_reason(cfg):
    cfg = copy.deepcopy(cfg)
    cfg["universe"]["min_iv_pct"] = 45
    market = _Market({"XYZ": _ok_chain("XYZ", _put("XYZ", mid_iv=0.44))})
    _cands, dropped = _run(cfg, [_candidate("XYZ", "market_cap", market_cap_billion=250.0)], market)
    assert dropped[0].reason == "IV 44.00% below 45% minimum; no leveraged partner"


# ── No-IV handling ─────────────────────────────────────────────────────────────

def test_partner_with_zero_mid_iv_is_listed_as_no_iv_mapped_from_original(cfg):
    market = _Market({
        "NVDA": _ok_chain("NVDA", _put("NVDA", mid_iv=0.45)),
        "NVDL": _ok_chain("NVDL", _put("NVDL", mid_iv=0.0)),
    })
    cands, dropped = _run(cfg, [_candidate("NVDA", "market_cap", market_cap_billion=3000.0)], market)
    assert _syms(cands) == ["NVDL"]
    assert cands[0].iv_status == "no_iv"
    assert cands[0].atm_iv_pct is None
    assert cands[0].mapped_from == "NVDA"
    assert dropped == []


@pytest.mark.parametrize("raw", [
    _put("NVDA", mid_iv=0.0),
    _put("NVDA", mid_iv=None, include_greeks=False),
], ids=["mid_iv_zero", "greeks_missing"])
def test_original_with_no_iv_is_never_swapped(cfg, raw):
    market = _Market({"NVDA": _ok_chain("NVDA", raw)})
    cands, dropped = _run(cfg, [_candidate("NVDA", "market_cap", market_cap_billion=3000.0)], market)
    assert _syms(cands) == ["NVDA"]
    assert cands[0].iv_status == "no_iv"
    assert cands[0].mapped_from is None
    assert dropped == []
    assert _fetch_count(market, "NVDL") == 0


# ── Partner already in the scan ────────────────────────────────────────────────

def test_partner_already_in_scan_absorbs_the_original_without_a_second_row(cfg):
    market = _Market({
        "QQQ": _ok_chain("QQQ", _put("QQQ", mid_iv=0.45)),
        "TQQQ": _ok_chain("TQQQ", _put("TQQQ", mid_iv=0.62)),
    })
    cands, dropped = _run(cfg, [_candidate("QQQ", "beginner_etf"), _candidate("TQQQ", "beginner_etf")], market)
    assert _syms(cands) == ["TQQQ"]
    assert cands[0].mapped_from == "QQQ"
    assert cands[0].atm_iv_display == "62.00%"
    assert dropped == []
    assert _fetch_count(market, "TQQQ") == 1


def test_partner_already_in_scan_and_below_min_drops_both(cfg):
    market = _Market({
        "QQQ": _ok_chain("QQQ", _put("QQQ", mid_iv=0.45)),
        "TQQQ": _ok_chain("TQQQ", _put("TQQQ", mid_iv=0.40)),
    })
    cands, dropped = _run(cfg, [_candidate("QQQ", "beginner_etf"), _candidate("TQQQ", "beginner_etf")], market)
    assert cands == []
    reasons = {d.symbol: (d.gate, d.reason) for d in dropped}
    assert reasons["QQQ"] == ("universe", "IV 45.00% below 50% minimum; leveraged partner TQQQ is also below 50% minimum")
    assert reasons["TQQQ"] == ("universe", "IV 40.00% below 50% minimum; no leveraged partner")
    assert _fetch_count(market, "TQQQ") == 1


def test_two_originals_mapping_to_one_new_partner_fetch_it_once(cfg):
    cfg = copy.deepcopy(cfg)
    cfg["leveraged_mapping"]["AAPL"] = "NVDL"
    market = _Market({
        "NVDA": _ok_chain("NVDA", _put("NVDA", mid_iv=0.45)),
        "AAPL": _ok_chain("AAPL", _put("AAPL", mid_iv=0.30)),
        "NVDL": _ok_chain("NVDL", _put("NVDL", mid_iv=0.62)),
    })
    cands, dropped = _run(cfg, [_candidate("NVDA", "market_cap", market_cap_billion=3000.0),
                                _candidate("AAPL", "market_cap", market_cap_billion=3200.0)], market)
    assert _syms(cands) == ["NVDL"]
    assert cands[0].mapped_from == "NVDA"
    assert [(d.symbol, d.reason) for d in dropped] == [
        ("AAPL", "IV 30.00% below 50% minimum; leveraged partner NVDL is already listed (mapped from NVDA)"),
    ]
    assert _fetch_count(market, "NVDL") == 1


# ── Guards ─────────────────────────────────────────────────────────────────────

def test_beginner_only_refuses_a_partner_outside_the_beginner_list(cfg):
    cfg = copy.deepcopy(cfg)
    cfg["universe"]["beginner_etfs"] = ["QQQ", "IWM", "SMH"]
    market = _Market({"QQQ": _ok_chain("QQQ", _put("QQQ", mid_iv=0.45))})
    cands, dropped = _run(cfg, [_candidate("QQQ", "beginner_etf")], market, beginner_only=True)
    assert cands == []
    assert dropped[0].reason == (
        "IV 45.00% below 50% minimum; leveraged partner TQQQ is not in the beginner ETF-only list"
    )
    assert _fetch_count(market, "TQQQ") == 0


def test_partner_fetch_failure_lists_partner_as_no_chain_and_spares_others(cfg):
    market = _Market({
        "NVDA": _ok_chain("NVDA", _put("NVDA", mid_iv=0.45)),
        "TSLA": _ok_chain("TSLA", _put("TSLA", mid_iv=0.60)),
    }, raising={"NVDL"})
    cands, dropped = _run(cfg, [_candidate("NVDA", "market_cap", market_cap_billion=3000.0),
                                _candidate("TSLA", "market_cap", market_cap_billion=900.0)], market)
    assert _syms(cands) == ["NVDL", "TSLA"]
    assert cands[0].iv_status == "no_chain"
    assert cands[0].mapped_from == "NVDA"
    assert cands[1].iv_status == "pass"
    assert dropped == []


def test_no_chained_swap_when_the_partner_is_itself_mapped(cfg):
    cfg = copy.deepcopy(cfg)
    cfg["leveraged_mapping"]["NVDL"] = "XYZ"
    market = _Market({
        "NVDA": _ok_chain("NVDA", _put("NVDA", mid_iv=0.45)),
        "NVDL": _ok_chain("NVDL", _put("NVDL", mid_iv=0.40)),
    })
    cands, dropped = _run(cfg, [_candidate("NVDA", "market_cap", market_cap_billion=3000.0)], market)
    assert cands == []
    assert [d.symbol for d in dropped] == ["NVDA"]
    assert _fetch_count(market, "XYZ") == 0


def test_partner_keeps_the_original_position_and_no_symbol_repeats(cfg):
    market = _Market({
        "AAPL": _ok_chain("AAPL", _put("AAPL", mid_iv=0.55)),
        "NVDA": _ok_chain("NVDA", _put("NVDA", mid_iv=0.45)),
        "NVDL": _ok_chain("NVDL", _put("NVDL", mid_iv=0.62)),
        "TSLA": _ok_chain("TSLA", _put("TSLA", mid_iv=0.60)),
    })
    cands, _dropped = _run(cfg, [_candidate("AAPL", "market_cap", market_cap_billion=3200.0),
                                 _candidate("NVDA", "market_cap", market_cap_billion=3000.0),
                                 _candidate("TSLA", "market_cap", market_cap_billion=900.0)], market)
    assert _syms(cands) == ["AAPL", "NVDL", "TSLA"]
    assert all(c.iv_status != "below_min" for c in cands)
