"""INCOME-SCANNER-T9 (#927): Gate 6, put selection for Monthly churn.

Credit is the bid (never rebuilt from mid and spread), yield = credit / strike, chance of
profit = 1 - |delta| (missing or 0 delta = "no delta", never 100%), price if assigned =
strike - credit, collateral = strike x 100 x contracts, 50% buy-back = half the credit.
Liquidity and spread limits come from contract_rules.yaml hard_reject. "Not live" is the
bid's own age (T5); a not-live put never ranks above a live one. The T8 tier steers the
strike; ranking ties go to the lowest weekly RSI. Scan and display only: no order path.
"""
from __future__ import annotations

import copy

import pytest

from app.schemas.income import IncomeCandidate
from app.services import income_chain, income_config, income_put_selection

NOW_S = 1_797_871_920.0
LIVE = (NOW_S, True, 0.0, 1800.0)
EXPIRY, DTE = "2027-01-22", 32


def _row(strike, bid, ask, *, delta=-0.20, oi=500, mid_iv=0.60, bid_age_s=10.0, ask_age_s=2.0,
         sym="TSLA", greeks=True, dte=DTE):
    raw = {
        "symbol": f"{sym}270122P{int(round(strike * 1000)):08d}", "root_symbol": sym,
        "contract_size": 100, "expiration_date": EXPIRY, "option_type": "put", "strike": strike,
        "bid": bid, "ask": ask, "bid_date": int((NOW_S - bid_age_s) * 1000),
        "ask_date": int((NOW_S - ask_age_s) * 1000), "open_interest": oi,
    }
    if greeks:
        raw["greeks"] = {"mid_iv": mid_iv, "delta": delta}
    row = income_chain.build_income_put_row(raw, symbol=sym, expiry=EXPIRY, dte=dte, quote_inputs=LIVE)
    assert row is not None
    return row


# Three puts that meet every Monthly churn rule at spot 100:
#   85: credit 4.50 -> yield 5.29%, chance 75%, assigned 80.50, breakeven 19.50% below
#   88: credit 4.60 -> yield 5.23%, chance 72%, assigned 83.40, breakeven 16.60% below
#   90: credit 4.80 -> yield 5.33%, chance 70%, assigned 85.20, breakeven 14.80% below
def _good_rows(sym="TSLA"):
    return [
        _row(85, 4.50, 4.80, delta=-0.25, sym=sym),
        _row(88, 4.60, 4.90, delta=-0.28, sym=sym),
        _row(90, 4.80, 5.10, delta=-0.30, sym=sym),
    ]


@pytest.fixture()
def cfg() -> dict:
    return copy.deepcopy(income_config.load_income_rules())


def _eval(cfg, row, spot=100.0):
    return income_put_selection.evaluate_put_row(cfg, row, spot=spot, mode="monthly_churn")


def _cand(sym, *, tier="atm_put", rsi=55.0, iv_status="pass", mapped_from=None):
    return IncomeCandidate(symbol=sym, mapped_from=mapped_from, iv_status=iv_status,
                           rsi_tier=tier, weekly_rsi=rsi)


def _select(cfg, candidates, chains, spots=None):
    spots = spots or {}
    calls: list[str] = []

    def chain_fn(sym, dte_min, dte_max, **_kw):
        calls.append(sym)
        assert (dte_min, dte_max) == (25, 35)
        rows = chains.get(sym)
        if rows is None:
            return {"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"}
        return {"status": "ok", "expiry": EXPIRY, "dte": DTE, "rows": rows, "reason": None}

    kept, dropped = income_put_selection.apply_put_selection(
        cfg, candidates, mode="monthly_churn", chain_fn=chain_fn,
        spot_fn=lambda sym: spots.get(sym, 100.0))
    return kept, dropped, calls


# -- the numbers on one put --------------------------------------------------------

def test_wide_spread_numbers_come_from_the_bid_never_the_mid(cfg):
    r = _eval(cfg, _row(100, 4.60, 5.40, delta=-0.20))
    assert r["credit"] == 4.60
    assert r["yield_pct"] == 4.6
    assert r["assigned_price"] == 95.40
    assert r["breakeven_distance_pct"] == 4.6
    assert r["buy_back_price"] == 2.30
    assert r["collateral"] == 10000.0
    assert r["spread_pct"] == 16.0
    assert r["fail"] == "yield"  # 4.6% is under the 5% floor (the mid 5.00 would wrongly pass)


def test_rounding_fixture_credit_is_the_bid_not_mid_minus_half_spread(cfg):
    r = _eval(cfg, _row(100, 4.60, 5.41))
    assert r["credit"] == 4.60
    assert r["assigned_price"] == 95.40


def test_fill_assumption_from_config_rounds_down_to_the_cent(cfg):
    cfg["put_selection"]["credit_fill_pct_between_bid_and_ask"] = 50
    assert _eval(cfg, _row(100, 4.60, 5.41))["credit"] == 5.00   # 5.005 rounded down
    cfg["put_selection"]["credit_fill_pct_between_bid_and_ask"] = 0
    assert _eval(cfg, _row(100, 4.60, 5.41))["credit"] == 4.60


def test_one_sided_quote_has_no_credit_and_is_never_picked(cfg):
    r = _eval(cfg, _row(100, 0, 0.30))
    assert r["credit"] is None and r["yield_pct"] is None and r["buy_back_price"] is None
    assert r["fail"] == "no_bid"
    kept, dropped, _ = _select(cfg, [_cand("TSLA")], {"TSLA": [_row(90, 0, 0.30, delta=-0.30)]})
    assert kept == []
    assert dropped[0].gate == "put_selection" and "1 no bid" in dropped[0].reason


def test_delta_minus_030_gives_70_and_passes_the_floor(cfg):
    r = _eval(cfg, _row(90, 4.80, 5.10, delta=-0.30))
    assert r["chance_of_profit_pct"] == 70.0
    assert r["fail"] is None
    r2 = _eval(cfg, _row(90, 4.80, 5.10, delta=-0.31))
    assert r2["chance_of_profit_pct"] == 69.0
    assert r2["fail"] == "chance_of_profit"


@pytest.mark.parametrize("greeks,delta", [(False, None), (True, None), (True, 0), (True, 0.0)])
def test_missing_or_zero_delta_is_no_delta_never_100(cfg, greeks, delta):
    r = _eval(cfg, _row(90, 4.80, 5.10, delta=delta, greeks=greeks))
    assert r["chance_of_profit_pct"] is None
    assert r["fail"] == "no_delta"


def test_stale_bid_with_fresh_ask_is_not_live(cfg):
    # 31 minutes against the 30-minute quote age; the ask is 2 seconds old.
    r = _eval(cfg, _row(90, 4.80, 5.10, delta=-0.30, bid_age_s=31 * 60, ask_age_s=2))
    assert r["quote_live"] is False and r["quote_state"] == "stale"
    assert "not live" in r["labels"]
    assert r["fail"] is None  # still shown, ranked below live puts


@pytest.mark.parametrize("row,fail", [
    (dict(strike=90, bid=4.50, ask=4.70, delta=-0.30), None),       # yield exactly 5.00%
    (dict(strike=90, bid=4.49, ask=4.70, delta=-0.30), "yield"),    # 4.99%
    (dict(strike=90, bid=4.50, ask=4.70, delta=-0.30, oi=200), None),
    (dict(strike=90, bid=4.50, ask=4.70, delta=-0.30, oi=199), "open_interest"),
    (dict(strike=90, bid=4.50, ask=4.70, delta=-0.30, oi=None), "open_interest"),
    (dict(strike=90, bid=4.50, ask=5.50, delta=-0.30), None),       # spread exactly 20.00%
    (dict(strike=90, bid=4.50, ask=5.52, delta=-0.30), "spread"),   # 20.36%
    (dict(strike=90, bid=4.60, ask=4.70, delta=-0.20), None),
    (dict(strike=90, bid=4.60, ask=4.60, delta=-0.20), None),
    (dict(strike=90, bid=4.70, ask=4.60, delta=-0.20), "crossed"),
    (dict(strike=90, bid=4.60, ask=None, delta=-0.20), "no_ask"),
])
def test_rule_boundaries_are_inclusive(cfg, row, fail):
    kw = dict(row)
    r = _eval(cfg, _row(kw.pop("strike"), kw.pop("bid"), kw.pop("ask"), **kw))
    assert r["fail"] == fail


def test_spread_is_judged_unrounded_like_the_contract_rules(cfg):
    # 18.40 / 22.49: spread 20.0049% of the mid, shown as 20.00 but over the 0.20 limit.
    r = _eval(cfg, _row(300, 18.40, 22.49, delta=-0.20), spot=350.0)
    assert r["spread_pct"] == 20.0
    assert r["fail"] == "spread"


def test_breakeven_buffer_floor_is_inclusive(cfg):
    # strike 95, credit 5.00 -> assigned 90.00: exactly 10.00% below a 100 price.
    r = _eval(cfg, _row(95, 5.00, 5.20, delta=-0.25))
    assert r["breakeven_distance_pct"] == 10.0 and r["fail"] is None
    r2 = _eval(cfg, _row(95, 5.00, 5.20, delta=-0.25), spot=99.99)
    assert r2["breakeven_distance_pct"] == 9.99 and r2["fail"] == "breakeven"


def test_contracts_from_config_scale_the_collateral(cfg):
    cfg["put_selection"]["contracts"] = 2
    r = _eval(cfg, _row(85, 4.50, 4.80, delta=-0.25))
    assert r["collateral"] == 17000.0 and r["contracts"] == 2


def test_good_rows_carry_every_card_number(cfg):
    r = _eval(cfg, _good_rows()[0])
    assert (r["strike"], r["credit"], r["yield_pct"], r["chance_of_profit_pct"]) == (85, 4.50, 5.29, 75.0)
    assert (r["assigned_price"], r["breakeven_distance_pct"], r["buy_back_price"]) == (80.50, 19.50, 2.25)
    assert (r["open_interest"], r["spread_pct"], r["iv_pct"], r["fail"]) == (500, 6.45, 60.0, None)


# -- picking and ranking ------------------------------------------------------------

def test_tier_steers_the_strike(cfg):
    kept, dropped, _ = _select(cfg, [_cand("TSLA", tier="atm_put"), _cand("NVDL", tier="otm_put")],
                               {"TSLA": _good_rows("TSLA"), "NVDL": _good_rows("NVDL")})
    assert dropped == []
    by = {c.symbol: c for c in kept}
    assert by["TSLA"].put.strike == 90   # ATM tier: highest qualifying strike
    assert by["NVDL"].put.strike == 85   # OTM tier: lowest qualifying strike
    assert by["TSLA"].put.credit == 4.80 and by["TSLA"].put.yield_pct == 5.33
    assert by["TSLA"].earnings_status == "not_checked"


def test_higher_yield_ranks_first(cfg):
    kept, _, _ = _select(cfg, [_cand("NVDL", tier="otm_put", rsi=51.0), _cand("TSLA", tier="atm_put", rsi=59.0)],
                         {"TSLA": _good_rows("TSLA"), "NVDL": _good_rows("NVDL")})
    assert [(c.symbol, c.put_rank) for c in kept] == [("TSLA", 1), ("NVDL", 2)]


@pytest.mark.parametrize("order", [("AAA", "BBB"), ("BBB", "AAA")])
def test_equal_yields_rank_lowest_weekly_rsi_first(cfg, order):
    rsi = {"AAA": 58.0, "BBB": 52.0}
    cands = [_cand(s, rsi=rsi[s]) for s in order]
    kept, _, _ = _select(cfg, cands, {"AAA": _good_rows("AAA"), "BBB": _good_rows("BBB")})
    assert [c.symbol for c in kept] == ["BBB", "AAA"]
    assert [c.put_rank for c in kept] == [1, 2]


def test_live_put_is_picked_over_a_higher_yield_stale_one(cfg):
    rows = [_row(85, 4.50, 4.80, delta=-0.25),
            _row(90, 4.80, 5.10, delta=-0.30, bid_age_s=31 * 60)]
    kept, _, _ = _select(cfg, [_cand("TSLA", tier="atm_put")], {"TSLA": rows})
    assert kept[0].put.strike == 85 and kept[0].put.quote_live is True


def test_not_live_put_never_ranks_above_a_live_one(cfg):
    stale = [_row(90, 4.80, 5.10, delta=-0.30, sym="AAA", bid_age_s=31 * 60)]  # 5.33%, stale
    live = [_row(85, 4.50, 4.80, delta=-0.25, sym="BBB")]                     # 5.29%, live
    kept, _, _ = _select(cfg, [_cand("AAA", rsi=40.0), _cand("BBB", rsi=60.0)], {"AAA": stale, "BBB": live})
    assert [c.symbol for c in kept] == ["BBB", "AAA"]
    assert kept[1].put.labels == ["not live"]


def test_data_gaps_stay_listed_unranked_after_the_ranked(cfg):
    cands = [_cand("QQQ", iv_status="no_chain", rsi=40.0), _cand("IWM", iv_status="no_iv", rsi=41.0),
             _cand("TSLA", rsi=60.0)]
    kept, dropped, calls = _select(cfg, cands, {"TSLA": _good_rows("TSLA")})
    assert dropped == []
    assert [c.symbol for c in kept] == ["TSLA", "QQQ", "IWM"]
    assert kept[0].put_rank == 1
    assert kept[1].put is None and kept[1].put_rank is None and kept[1].put_note == "not ranked: no chain"
    assert kept[2].put_note == "not ranked: no IV"
    assert calls == ["TSLA"]  # a data-gap stock's chain is not read again


def test_no_qualifying_put_drops_at_put_selection_with_counted_reason(cfg):
    rows = [_row(100, 4.60, 5.40, delta=-0.20, sym="NVDL"),            # yield 4.6%
            _row(95, 0, 0.30, sym="NVDL"),                              # no bid
            _row(90, 4.80, 5.10, sym="NVDL", greeks=False),             # no delta
            _row(80, 4.10, 4.30, delta=-0.20, sym="NVDL", oi=10)]       # open interest
    kept, dropped, _ = _select(cfg, [_cand("NVDL", tier="otm_put", mapped_from="NVDA")], {"NVDL": rows})
    assert kept == []
    d = dropped[0]
    assert (d.symbol, d.gate) == ("NVDL", "put_selection")
    assert d.reason.startswith(f"No put meets Monthly churn ({EXPIRY}, {DTE} days): 4 checked; ")
    for part in ("1 no bid", "1 no delta", "1 open interest under 200", "1 yield under 5%"):
        assert part in d.reason
    assert d.reason.endswith("; mapped from NVDA")


def test_missing_price_stays_listed_unranked(cfg):
    kept, dropped, _ = _select(cfg, [_cand("TSLA")], {"TSLA": _good_rows()}, spots={"TSLA": None})
    assert dropped == [] and kept[0].put is None
    assert kept[0].put_note == "not ranked: no price for the breakeven"


# -- T10 (#928): the other three modes ----------------------------------------------

def _eval_mode(cfg, mode, strike, bid, ask, *, delta, dte, spot=100.0):
    return income_put_selection.evaluate_put_row(
        cfg, _row(strike, bid, ask, delta=delta, dte=dte), spot=spot, mode=mode)


def _drop_reason(cfg, mode, strike, bid, ask, *, delta, dte):
    def chain_fn(_sym, _lo, _hi, **_kw):
        return {"status": "ok", "expiry": EXPIRY, "dte": dte,
                "rows": [_row(strike, bid, ask, delta=delta, dte=dte)], "reason": None}

    kept, dropped = income_put_selection.apply_put_selection(
        cfg, [_cand("TSLA")], mode=mode, chain_fn=chain_fn, spot_fn=lambda _s: 100.0)
    assert kept == []
    return dropped[0].reason


def test_low_risk_weekly_judges_the_yield_per_week(cfg):
    r = _eval_mode(cfg, "low_risk_weekly", 85, 1.70, 1.80, delta=-0.10, dte=14)
    assert (r["yield_pct"], r["yield_per_week_pct"], r["yield_basis"], r["fail"]) == (2.0, 1.0, "per_week", None)
    r = _eval_mode(cfg, "low_risk_weekly", 85, 1.68, 1.78, delta=-0.10, dte=14)
    assert (r["yield_pct"], r["yield_per_week_pct"], r["fail"]) == (1.98, 0.99, "yield")
    r = _eval_mode(cfg, "low_risk_weekly", 85, 0.85, 0.90, delta=-0.10, dte=7)
    assert (r["yield_per_week_pct"], r["fail"]) == (1.0, None)
    assert "1 yield under 1% per week" in _drop_reason(
        cfg, "low_risk_weekly", 85, 1.68, 1.78, delta=-0.10, dte=14)


def test_low_risk_weekly_ranks_by_the_yield_per_week(cfg):
    # A: 14 days, 2.40% (1.20 a week). B: 7 days, 1.40% (1.40 a week).
    chains = {"AAA": (_row(80, 1.92, 2.02, delta=-0.10, dte=14, sym="AAA"), 14),
              "BBB": (_row(80, 1.12, 1.18, delta=-0.10, dte=7, sym="BBB"), 7)}

    def chain_fn(sym, lo, hi, **_kw):
        assert (lo, hi) == (7, 15)
        row, dte = chains[sym]
        return {"status": "ok", "expiry": EXPIRY, "dte": dte, "rows": [row], "reason": None}

    kept, dropped = income_put_selection.apply_put_selection(
        cfg, [_cand("AAA", rsi=50.0), _cand("BBB", rsi=60.0)], mode="low_risk_weekly",
        chain_fn=chain_fn, spot_fn=lambda _s: 100.0)
    assert dropped == []
    assert [(c.symbol, c.put_rank) for c in kept] == [("BBB", 1), ("AAA", 2)]
    assert [c.put.yield_per_week_pct for c in kept] == [1.4, 1.2]


def test_set_and_forget_ceilings_are_inclusive(cfg):
    def ev(strike, bid, ask, delta=-0.40):
        return _eval_mode(cfg, "set_and_forget", strike, bid, ask, delta=delta, dte=75)

    r = ev(100, 30.00, 31.00)
    assert (r["yield_pct"], r["fail"]) == (30.0, None)
    r = ev(100, 30.01, 31.00)
    assert (r["yield_pct"], r["fail"]) == (30.01, "yield_ceiling")
    r = ev(100, 28.00, 29.00, delta=-0.35)
    assert (r["chance_of_profit_pct"], r["fail"]) == (65.0, None)
    r = ev(100, 28.00, 29.00, delta=-0.34)
    assert (r["chance_of_profit_pct"], r["fail"]) == (66.0, "chance_of_profit_ceiling")
    r = ev(80, 13.00, 13.50)
    assert (r["breakeven_distance_pct"], r["fail"]) == (33.0, None)
    r = ev(80, 13.01, 13.50)
    assert (r["breakeven_distance_pct"], r["fail"]) == (33.01, "breakeven_ceiling")

    def reason(strike, bid, ask, delta):
        return _drop_reason(cfg, "set_and_forget", strike, bid, ask, delta=delta, dte=75)

    assert "1 yield over 30%" in reason(100, 30.01, 31.00, -0.40)
    assert "1 chance of profit over 65%" in reason(100, 28.00, 29.00, -0.34)
    assert "1 breakeven over 33% below the price" in reason(80, 13.01, 13.50, -0.40)

    # Not a ceiling for Monthly churn (40% below) or Low-risk weekly (20% below).
    r = _eval_mode(cfg, "monthly_churn", 65, 5.00, 5.20, delta=-0.20, dte=32)
    assert (r["breakeven_distance_pct"], r["fail"]) == (40.0, None)
    r = _eval_mode(cfg, "low_risk_weekly", 81, 1.00, 1.05, delta=-0.10, dte=7)
    assert (r["breakeven_distance_pct"], r["fail"]) == (20.0, None)


@pytest.mark.parametrize("strike,bid,ask,delta,fail", [
    (110, 13.20, 13.80, -0.45, None),                        # yield 12%: no yield ceiling
    (105, 8.40, 8.80, -0.45, None),                          # yield exactly 8.00%
    (105, 8.39, 8.80, -0.45, "yield"),                       # 7.99%
    (105, 9.00, 9.40, -0.50, None),                          # chance 50
    (105, 9.00, 9.40, -0.51, "chance_of_profit"),            # 49
    (105, 9.00, 9.40, -0.40, None),                          # 60
    (105, 9.00, 9.40, -0.39, "chance_of_profit_ceiling"),    # 61
    (105, 10.00, 10.40, -0.45, None),                        # breakeven 5.00%
    (105, 10.01, 10.40, -0.45, "breakeven_ceiling"),         # 5.01%
    (110, 9.99, 10.40, -0.45, "breakeven"),                  # -0.01%
])
def test_aggressive_assignment_bands(cfg, strike, bid, ask, delta, fail):
    r = _eval_mode(cfg, "aggressive_assignment", strike, bid, ask, delta=delta, dte=10)
    assert (r["yield_basis"], r["fail"]) == ("period", fail)


@pytest.mark.parametrize("dte,fail,labels", [
    (60, None, []),
    (75, None, []),
    (90, None, []),
    (91, None, ["beyond the 90-day band (max 120)"]),
    (105, None, ["beyond the 90-day band (max 120)"]),
    (120, None, ["beyond the 90-day band (max 120)"]),
    (121, "outside_window", []),
])
def test_set_and_forget_hard_maximum(cfg, dte, fail, labels):
    r = _eval_mode(cfg, "set_and_forget", 100, 28.00, 29.00, delta=-0.40, dte=dte)
    assert (r["fail"], r["labels"]) == (fail, labels)
    if fail:
        assert "1 no expiry in window" in _drop_reason(
            cfg, "set_and_forget", 100, 28.00, 29.00, delta=-0.40, dte=dte)

