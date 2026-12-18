"""T5 (#906): `earnings_detail`, `reward_risk` and `quarterly_trend` in POST /api/analyze-stock.

Seam 1, through the endpoint. The earnings lookup is monkeypatched (conftest stubs it to
today+365); the SEC and split fetches are patched (no network). New sections are additive:
they never move `stock_status`, the score or a gate flag.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

import app.services.auto_trader as at
from app.data.edgar import ConceptSeries, PeriodFigure
from app.routers import stock_scan as ss
from app.services import analysis_sections as sections
from app.services.valuation import Split
from tests.test_stock_scan_earnings_veto import _earnings_flags, _in, _post, client, lookups  # noqa: F401


@pytest.fixture(autouse=True)
def _no_sec(monkeypatch):
    """No network: the quarterly inputs default to 'no CIK' and 'no splits'."""
    monkeypatch.setattr(sections, "get_eps_series", lambda sym, **k: (None, "no_cik"))
    monkeypatch.setattr(sections, "get_splits", lambda sym, newest=None, **k: [])


def _analyze(client, **extra):
    data, _ = _post(client, "analyze-stock", hold_max_days=60, **extra)
    return data


# ------------------------------------------------------------ one earnings lookup

def test_one_lookup_feeds_both_the_gate_and_the_card(client, monkeypatch):
    answers = [_in(40), _in(200), _in(300)]
    calls: list[str] = []

    def _fetch(symbol):
        calls.append(symbol)
        return answers[min(len(calls) - 1, len(answers) - 1)]

    monkeypatch.setattr(at, "_fetch_earnings_date", _fetch)
    data = _analyze(client)
    assert len(calls) == 1                                  # no second lookup
    detail = data["earnings_detail"]
    assert detail["date"] == _in(40).isoformat()            # the FIRST answer, same as the gate
    assert detail["days_away"] == 40 == data["earnings_days"]
    assert detail["inside_window"] is True
    assert data["earnings_veto"] is True
    assert [g["detail"] for g in _earnings_flags(data)] == ["earnings in 40d is inside your 60d hold"]


@pytest.mark.parametrize("days,veto,hold,inside", [
    (10, True, False, True), (59, True, False, True), (60, False, False, False), (200, False, False, False)])
def test_inside_window_is_the_scans_own_zone(client, lookups, days, veto, hold, inside):
    _, state = lookups
    state["answer"] = _in(days)
    data = _analyze(client)
    assert (data["earnings_veto"], data["earnings_hold"]) == (veto, hold)
    assert data["earnings_detail"]["inside_window"] is inside
    assert data["earnings_detail"]["days_away"] == days


def test_yellow_zone_counts_as_inside_the_window(client, lookups):
    _, state = lookups
    state["answer"] = _in(63)
    data, _ = _post(client, "analyze-stock", hold_max_days=105)
    assert data["earnings_hold"] is True and data["earnings_veto"] is False
    assert data["earnings_detail"]["inside_window"] is True


@pytest.mark.parametrize("answer", [None, RuntimeError("boom"), _in(-3)])
def test_unknown_date_is_shown_as_unknown_never_as_no_earnings(client, lookups, answer):
    _, state = lookups
    state["answer"] = answer
    data = _analyze(client)
    d = data["earnings_detail"]
    assert d["date"] is None and d["days_away"] is None
    assert d["inside_window"] is None          # unknown, NOT false
    assert data["earnings_days"] is None and data["stock_status"] == "PASS"


def test_confirmed_and_past_moves_are_honest(client, lookups):
    _, state = lookups
    state["answer"] = _in(40)
    d = _analyze(client)["earnings_detail"]
    assert d["confirmed"] == "not stated"
    assert d["past_moves"] == {"available": False, "reason": "no reliable source of past report dates"}


def test_the_new_sections_do_not_move_status_score_or_flags(client, lookups):
    _, state = lookups
    state["answer"] = _in(40)
    data = _analyze(client)
    assert data["stock_status"] == "CAUTION" and data["stock_score"] == 75
    assert [g["gate"] for g in data["gate_flags"]].count("earnings") == 1


# ----------------------------------------------------------------- reward / risk

def test_reward_risk_comes_from_the_scans_own_strategy_numbers(client, lookups):
    rr = _analyze(client)["reward_risk"]
    s = _analyze(client)["strategy"]
    assert rr["available"] is True and rr["reason"] is None
    assert rr["target_distance_pct"] == pytest.approx(abs(s["target_price"] - s["entry_price"]) / s["entry_price"] * 100, abs=0.01)
    assert rr["stop_distance_pct"] == pytest.approx(abs(s["entry_price"] - s["stop_price"]) / s["entry_price"] * 100, abs=0.01)
    assert rr["ratio"] == s["rr_ratio"]
    assert (rr["target_distance_pct"], rr["stop_distance_pct"], rr["ratio"]) == (7.69, 3.85, 2.0)


def test_bearish_reward_risk_distances_are_positive(client, lookups):
    data, _ = _post(client, "analyze-stock", direction="Bearish")
    rr = data["reward_risk"]
    assert rr["available"] and rr["target_distance_pct"] == 7.69 and rr["stop_distance_pct"] == 3.85


def test_no_setup_means_unavailable_with_a_reason_not_zero(client, lookups, monkeypatch):
    monkeypatch.setitem(ss._SIGNAL_FNS, "pullback_ema", lambda bars, direction, **kw: None)
    data = _analyze(client)
    rr = data["reward_risk"]
    assert data["strategy"] is None
    assert rr["available"] is False and rr["reason"] == "no strategy setup"
    assert rr["target_distance_pct"] is None and rr["stop_distance_pct"] is None and rr["ratio"] is None


# ------------------------------------------------------------- quarterly trend

def D(s: str) -> date:
    return date.fromisoformat(s)


def _fig(start: str, end: str, val: float, filed: str, tag="T") -> PeriodFigure:
    return PeriodFigure(D(start), D(end), Decimal(str(val)), D(filed), tag)


def _concept(val_of, *, years=(2023, 2024, 2025), skip=(), filed_lag=35) -> ConceptSeries:
    """Q1-Q3 as 10-Q figures and the fiscal year as a 10-K figure, quarter index i = 0..11."""
    qs, fys = [], []
    for yi, y in enumerate(years):
        ends = [f"{y}-03-31", f"{y}-06-30", f"{y}-09-30"]
        starts = [f"{y}-01-01", f"{y}-04-01", f"{y}-07-01"]
        for k in range(3):
            i = yi * 4 + k
            if i in skip:
                continue
            qs.append(_fig(starts[k], ends[k], val_of(i), str(D(ends[k]) + timedelta(days=filed_lag))))
        fy = sum(val_of(yi * 4 + k) for k in range(4))
        fys.append(_fig(f"{y}-01-01", f"{y}-12-31", fy, f"{y + 1}-02-20"))
    return ConceptSeries(quarters=qs, fiscal_years=fys)


def _series(**over) -> dict:
    base = {
        "revenue": _concept(lambda i: 100 + 10 * i),
        "eps": _concept(lambda i: 1.0 + 0.1 * i),
        "operating_income": _concept(lambda i: 0.2 * (100 + 10 * i)),
        "gross_profit": _concept(lambda i: 0.5 * (100 + 10 * i)),
    }
    base.update(over)
    return base


def _trend(client, monkeypatch, series, splits=None):
    monkeypatch.setattr(sections, "get_eps_series", lambda sym, **k: (series, None))
    monkeypatch.setattr(sections, "get_splits", lambda sym, newest=None, **k: [] if splits is None else splits)
    return _analyze(client)["quarterly_trend"]


def test_trend_has_the_last_eight_quarters_newest_last(client, lookups, monkeypatch):
    t = _trend(client, monkeypatch, _series())
    assert t["available"] is True
    rows = t["quarters"]
    assert [r["end"] for r in rows] == [
        "2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31",
        "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
    first = rows[0]                                           # index 4: revenue 140 vs index 0: 100
    assert first["revenue"] == 140.0
    assert first["revenue_growth_pct"] == pytest.approx(40.0)
    assert first["eps"] == pytest.approx(1.4)
    assert first["operating_margin_pct"] == pytest.approx(20.0)
    assert first["gross_margin_pct"] == pytest.approx(50.0)
    assert first["implied"] is False


def test_q4_is_implied_from_the_fiscal_year_and_flagged(client, lookups, monkeypatch):
    t = _trend(client, monkeypatch, _series())
    q4 = next(r for r in t["quarters"] if r["end"] == "2024-12-31")   # index 7
    assert q4["implied"] is True
    assert q4["revenue"] == pytest.approx(170.0)
    assert q4["eps"] == pytest.approx(1.7)


def test_gaps_are_nulls_never_zero(client, lookups, monkeypatch):
    series = _series(eps=_concept(lambda i: 1.0 + 0.1 * i, skip=(5,)))   # 2024-06-30 EPS missing
    t = _trend(client, monkeypatch, series)
    gap = next(r for r in t["quarters"] if r["end"] == "2024-06-30")
    assert gap["eps"] is None and gap["revenue"] == 150.0
    # a quarter missing from EVERY concept is still a row, all null
    series = {k: _concept(lambda i: 100 + i, skip=(5,)) for k in ("revenue", "eps", "operating_income", "gross_profit")}
    rows = _trend(client, monkeypatch, series)["quarters"]
    assert len(rows) == 8
    holes = [r for r in rows if r["end"] is None]
    assert len(holes) == 2        # 2024 has Q1 and Q3 only: Q2 and the unimpliable Q4 are rows of nulls
    assert all(h[k] is None for h in holes for k in ("revenue", "eps", "revenue_growth_pct"))


def test_growth_is_null_when_last_years_quarter_is_missing(client, lookups, monkeypatch):
    series = _series(revenue=_concept(lambda i: 100 + 10 * i, skip=(0,)))   # no 2023-03-31
    first = _trend(client, monkeypatch, series)["quarters"][0]
    assert first["revenue"] == 140.0 and first["revenue_growth_pct"] is None


def test_eps_is_on_todays_share_basis(client, lookups, monkeypatch):
    # a 2-for-1 split on 2025-05-10: a figure first filed before it is halved, one filed after is not.
    t = _trend(client, monkeypatch, _series(), splits=[Split(D("2025-05-10"), 2.0)])
    by_end = {r["end"]: r for r in t["quarters"]}
    assert by_end["2025-03-31"]["eps"] == pytest.approx((1.0 + 0.1 * 8) / 2)    # filed 2025-05-05
    assert by_end["2025-06-30"]["eps"] == pytest.approx(1.0 + 0.1 * 9)          # filed 2025-08-04
    assert by_end["2024-12-31"]["eps"] == pytest.approx((1.0 + 0.1 * 7) / 2)    # implied Q4, FY filed before


def test_unknown_split_history_nulls_eps_and_says_why(client, lookups, monkeypatch):
    monkeypatch.setattr(sections, "get_eps_series", lambda sym, **k: (_series(), None))
    monkeypatch.setattr(sections, "get_splits", lambda sym, newest=None, **k: None)
    t = _analyze(client)["quarterly_trend"]
    assert t["available"] is True
    assert all(r["eps"] is None for r in t["quarters"])
    assert all(r["revenue"] is not None for r in t["quarters"])
    assert "split history" in t["eps_note"]


def test_gaap_note_is_always_present(client, lookups, monkeypatch):
    t = _trend(client, monkeypatch, _series())
    assert "GAAP" in t["note"]


def test_no_filings_is_unavailable_with_a_reason(client, lookups):
    t = _analyze(client)["quarterly_trend"]         # autouse stub: no CIK
    assert t["available"] is False and t["reason"] == "no_cik" and t["quarters"] == []
    assert "GAAP" in t["note"]


def test_a_failed_fetch_is_unavailable_and_the_card_survives(client, lookups, monkeypatch):
    def _boom(sym, **k):
        raise RuntimeError("sec down")
    monkeypatch.setattr(sections, "get_eps_series", _boom)
    data = _analyze(client)
    assert data["quarterly_trend"]["available"] is False
    assert data["quarterly_trend"]["reason"] == "eps_fetch_failed"
    assert data["stock_status"] == "PASS"


def test_annual_only_filer_has_no_quarters(client, lookups, monkeypatch):
    annual = ConceptSeries(fiscal_years=[_fig("2024-01-01", "2024-12-31", 400, "2025-02-20")])
    t = _trend(client, monkeypatch, {k: annual for k in ("revenue", "eps", "operating_income", "gross_profit")})
    assert t["available"] is False and t["reason"] == "annual_only"


def test_an_index_has_no_quarterly_trend(client, lookups, monkeypatch):
    monkeypatch.setattr(ss, "_is_index", lambda s: True)
    data = _analyze(client)
    assert data["quarterly_trend"]["available"] is False and data["quarterly_trend"]["reason"] == "index"


# ------------------------------- F1: live price jumps off the last raw close (trend follows valuation)

def _jump_trend(monkeypatch, *, live, last_close=100.0, first=None, forced=None, newest=date(2026, 12, 14)):
    import asyncio
    calls: list[bool] = []

    def _splits(sym, newest_bar=None, **k):
        calls.append(bool(k.get("force_refresh")))
        if k.get("force_refresh"):
            if isinstance(forced, Exception):
                raise forced
            return forced
        return [] if first is None else first

    async def _last(sym):
        return last_close

    monkeypatch.setattr(sections, "get_eps_series", lambda sym, **k: (_series(), None))
    monkeypatch.setattr(sections, "get_splits", _splits)
    monkeypatch.setattr(sections, "latest_raw_close", _last)
    out = asyncio.run(sections.build_quarterly_trend("TEST", is_index=False, newest_bar_date=newest, live_price=live))
    return out, calls


EX = date(2026, 12, 15)


def test_trend_refetches_on_a_jump_and_uses_the_restated_basis(monkeypatch):
    out, calls = _jump_trend(monkeypatch, live=50.0, forced=[Split(EX, 2.0)])
    assert calls == [False, True]
    assert out.available is True and all(r.eps is not None for r in out.quarters)


def test_trend_nulls_eps_when_the_jump_stays_unexplained(monkeypatch):
    out, calls = _jump_trend(monkeypatch, live=50.0, forced=[])
    assert calls == [False, True]
    assert all(r.eps is None for r in out.quarters) and all(r.revenue is not None for r in out.quarters)
    assert "split history" in out.eps_note


def test_trend_nulls_eps_when_the_forced_fetch_fails(monkeypatch):
    out, calls = _jump_trend(monkeypatch, live=50.0, forced=None)
    assert calls == [False, True]
    assert all(r.eps is None for r in out.quarters)


def test_trend_makes_no_extra_fetch_on_a_normal_day(monkeypatch):
    out, calls = _jump_trend(monkeypatch, live=105.0)
    assert calls == [False]
    assert all(r.eps is not None for r in out.quarters)
