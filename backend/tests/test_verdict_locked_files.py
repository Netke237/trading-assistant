"""The trend-method code stays outside the verdict-locked files (#1173).

A ``file:`` member of ``config/verdict_files.lock.json`` is hashed whole, so any
line added to one stales every committed stock verdict cell. The multi-factor
dispatch and the horizon request helpers therefore live in modules no lock
member imports, and the live scan routers reach the scorer through
``trend_dispatch``.
"""
from __future__ import annotations

import ast
import copy
import json
import random
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from app.scoring import stock_scorer, trend_dispatch
from app.scoring.fundamentals_scorer import FundamentalHealth
from app.scoring.trend_methods import load_trend_methods_config
from app.services import horizon_verdicts as hv

_BACKEND = Path(__file__).resolve().parents[1]
_OUTSIDE_THE_LOCK = {"trend_dispatch", "horizon_request", "confidence_settled", "trend_methods"}
_FIXTURE = Path(__file__).parent / "fixtures" / "trend_methods_p023.json"


def _bars(n: int = 220, seed: int = 42) -> list[dict]:
    r = random.Random(seed)
    price, day, bars = 100.0, date(2026, 1, 1), []
    for i in range(n):
        price *= 1 + r.uniform(-0.01, 0.014)
        open_ = price * (1 + r.uniform(-0.004, 0.004))
        bars.append({
            "time": (day + timedelta(days=i)).isoformat(), "open": open_,
            "high": max(open_, price) * 1.004, "low": min(open_, price) * 0.996,
            "close": price, "volume": 1_000_000 + r.randrange(500_000),
        })
    return bars


def _without_time(card) -> tuple:
    exp = {k: v for k, v in card.explanation.items() if k != "evaluated_at"}
    return (card.symbol, card.direction, card.horizon, card.score, card.status,
            card.rules, card.volume_bonus, exp)


def test_every_committed_verdict_cell_is_fresh():
    cells = hv.load_cells(_BACKEND / hv.VERDICTS_RELPATH)
    assert cells
    stale = {key: hv.stale_members(cell, _BACKEND) for key, cell in cells.items()}
    assert {key: members for key, members in stale.items() if members} == {}


def _imported(node: ast.AST) -> list[str]:
    if isinstance(node, ast.ImportFrom):
        return [node.module or ""] + [a.name for a in node.names]
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    return []


def _hashed_trees():
    """(path, tree) of every hashed piece of code: whole files, and the named
    symbols of a file the lock holds only in part."""
    for member in hv.member_ids(hv.load_lock(_BACKEND)):
        kind, _, rest = member.partition(":")
        path, _, name = rest.partition("::")
        if not path.endswith(".py"):
            continue
        text = (_BACKEND / path).read_text(encoding="utf-8")
        if kind == "file":
            yield path, ast.parse(text)
        elif kind == "sym":
            yield f"{path}::{name}", ast.parse(hv.symbol_source(text, name))


def test_no_hashed_code_imports_the_outside_modules():
    found = []
    for where, tree in _hashed_trees():
        for node in ast.walk(tree):
            hit = {n.rsplit(".", 1)[-1] for n in _imported(node)} & _OUTSIDE_THE_LOCK
            if hit:
                found.append((where, sorted(hit)))
    assert found == []


def test_no_router_scores_through_the_locked_scorer():
    """A router that did would score multi_factor as crossover."""
    found = []
    for path in sorted((_BACKEND / "app" / "routers").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            imports_it = (isinstance(node, ast.ImportFrom)
                          and (node.module or "").endswith("stock_scorer")
                          and any(a.name == "score_stock" for a in node.names))
            calls_it = (isinstance(node, ast.Attribute) and node.attr == "score_stock"
                        and ast.unparse(node.value).endswith("stock_scorer"))
            if imports_it or calls_it:
                found.append(path.name)
    assert found == []


@pytest.mark.parametrize("method", ["additive", "crossover", "relative_strength"])
def test_classic_methods_give_the_classic_card(method: str):
    args = ("TEST", "Bullish", "Swing", _bars())
    kwargs = {"iv_rank": 28.0, "benchmark_candles": _bars(seed=7),
              "overrides": {"trend_method": method}}
    wrapped = trend_dispatch.score_stock(*args, **kwargs, allow_trial_multi_factor=True)
    assert _without_time(wrapped) == _without_time(stock_scorer.score_stock(*args, **kwargs))


@pytest.mark.parametrize("configured", ["multi_factor", "bogus_method"])
def test_a_config_may_only_name_a_classic_method(monkeypatch, configured: str):
    """The tuner scores such a config as crossover, so its verdicts say nothing
    about another rule: only a request override may ask for multi_factor."""
    real = stock_scorer._horizon_cfg

    def patched(horizon):
        cfg = copy.deepcopy(real(horizon))
        cfg["trend"]["method"] = configured
        return cfg

    monkeypatch.setattr(stock_scorer, "_horizon_cfg", patched)
    enabled = copy.deepcopy(load_trend_methods_config())
    enabled["enabled"] = True
    fx = json.loads(_FIXTURE.read_text(encoding="utf-8"))["strong_bullish"]

    card = trend_dispatch.score_stock(
        "TEST", "Bullish", "Swing", fx["bars"], horizon_preset="Swing",
        trend_methods_config=enabled, allow_trial_multi_factor=True,
    )

    trend = card.rules[0]
    assert (trend.status, trend.score, trend.measured) == ("REJECT", 0, False)
    assert (trend.detail["method"], trend.detail["reason"]) == (configured, "unknown_trend_method")
    assert card.status == "REJECT"
    assert card.explanation["trend_score_withheld"] is True
    assert [c["name"] for c in card.explanation["caps"]][0] == "trend_method_gate"


def test_trend_cap_comes_first_and_every_later_cap_follows_it():
    fx = json.loads(_FIXTURE.read_text(encoding="utf-8"))["trailing_flat_bar"]
    veto = stock_scorer.RuleResult("pullback", "REJECT", 10, {"reason": "extended"})
    health = FundamentalHealth(
        score=60, quality_label="Neutral", risk_label="High", growth_score=50,
        quality_score=50, risk_score=80, safety_flags=["going_concern"],
    )
    with patch.object(stock_scorer, "_rule_pullback", return_value=veto):
        card = trend_dispatch.score_stock(
            "TEST", "Bullish", "Swing", fx["bars"], iv_rank=20.0,
            overrides={"trend_method": "multi_factor", "weight_trend": 0.0,
                       "weight_pullback": 0.0, "weight_trigger": 0.0,
                       "weight_event": 0.0, "weight_vol": 1.0},
            confidence=50, confidence_gate={"enabled": True, "rejectBelow": 30, "cautionBelow": 60},
            regime_signal={"conviction_pct": 10, "stability": "Stable"},
            regime_gate={"enabled": True, "headwind_reject_pct": 0, "headwind_caution_pct": 40},
            fundamentals=health, fundamentals_gate={"enabled": True},
            horizon_preset="Swing", bars_timeframe="daily", allow_trial_multi_factor=True,
        )

    assert card.explanation["raw_status"] == "PASS"
    assert [(c["name"], c["status"], c["before"], c["after"]) for c in card.explanation["caps"]] == [
        ("multi_factor_incomplete", "CAUTION", "PASS", "CAUTION"),
        ("pullback_timing", "CAUTION", "CAUTION", "CAUTION"),
        ("confidence", "CAUTION", "CAUTION", "CAUTION"),
        ("regime", "CAUTION", "CAUTION", "CAUTION"),
        ("fundamentals", "REJECT", "CAUTION", "REJECT"),
    ]
    assert card.status == card.explanation["status"] == "REJECT"
    assert [r.name for r in card.rules] == [
        "trend", "pullback", "trigger", "event", "vol", "confidence", "regime", "fundamentals"]
