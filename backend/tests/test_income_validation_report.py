"""Tests for INCOME-STAGE2-STUDY T5b (#1152): crash windows, sensitivity settings, Track 2,
canonical report, and the committed fixture example.

Synthetic fixtures only: no database, no network.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]
_SCRIPTS = _BACKEND / "scripts"
for _p in (_BACKEND, _SCRIPTS, _BACKEND / "tests"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from app.services import income_config  # noqa: E402
from app.services import income_validation as iv  # noqa: E402
import income_validation_study as study  # noqa: E402
from test_income_validation_trades import (  # noqa: E402
    _alternating_closes,
    _bar,
    _trading_days,
    _write_vix_dir,
)

EXAMPLE_DIR = (
    _BACKEND.parent / "docs" / "superpowers" / "measurements" / "income-validation" / "fixture-example"
)


def write_report_fixture(root: Path) -> list[str]:
    """Write the synthetic study inputs under ``root`` and return the CLI arguments (no ``--out``)."""
    # A short span across the 2024/2025 boundary and a low TSLA price (few strikes) keep a run
    # with all eight sensitivity settings fast.
    dates = _trading_days(dt.date(2024, 10, 1), 110)
    bars = {
        sym: [_bar(d, round(c, 4)) for d, c in zip(dates, _alternating_closes(start, step, len(dates)))]
        for sym, start, step in (("SPY", 400.0, 0.01), ("QQQ", 350.0, 0.01), ("TSLA", 30.0, 0.055))
    }
    root.mkdir(parents=True, exist_ok=True)
    bars_path = root / "bars.json"
    bars_path.write_text(json.dumps(bars), encoding="utf-8")
    vix_dir = _write_vix_dir(root / "vix", dates, [28.0] * len(dates))
    macro_csv = root / "macro.csv"
    macro_csv.write_text("name,date\nFOMC,2026-12-16\n", encoding="utf-8")
    return [
        "--bars-json", str(bars_path),
        "--vix-dir", str(vix_dir),
        "--macro-csv", str(macro_csv),
        "--symbols", "TSLA",
        "--start", dates[25].isoformat(),
        "--end", dates[-1].isoformat(),
    ]


def _put(fill: str, strike: float, marks: list[tuple[str, float]], **over) -> dict:
    trade = {
        "fill_date": fill,
        "exit_date": marks[-1][0],
        "expiry": marks[-1][0],
        "symbol": "AAA",
        "mapped_from": None,
        "strike": strike,
        "assignment_loss": 0.0,
        "exit_reason": "expired_worthless",
        "return_on_collateral": marks[-1][1] / (strike * 100),
        "annualized_roc": 0.1,
        "marks": [{"date": d, "sell_ask": 0.0, "m": m} for d, m in marks],
    }
    trade.update(over)
    return trade


# ---------------------------------------------------------------------------
# Crash windows (plan section 4)
# ---------------------------------------------------------------------------

def test_crash_window_drawdown_known_answer():
    a = _put("2022-01-03", 100.0,
             [("2022-01-03", -20.65), ("2022-01-04", -520.65), ("2022-01-05", 100.0)])
    b = _put("2022-01-04", 50.0,
             [("2022-01-04", -10.65), ("2022-01-05", -510.65), ("2022-01-06", 200.0)])
    sessions = ["2022-01-03", "2022-01-04", "2022-01-05", "2022-01-06", "2022-01-07"]
    # Day returns: A alone -0.002065; mean(A -0.05, B -0.00213); mean(A +0.062065, B -0.1).
    r1 = -20.65 / 10000
    r2 = (-500.0 / 10000 + -10.65 / 5000) / 2
    r3 = (620.65 / 10000 + -500.0 / 5000) / 2
    expected = (1 + r1) * (1 + r2) * (1 + r3) - 1  # running max stays at the starting 1.0
    assert iv.crash_window_drawdown([a, b], sessions) == pytest.approx(expected, abs=1e-12)
    assert expected == pytest.approx(-0.0468, abs=1e-3)


def test_crash_window_carries_marks_across_the_window_start_and_missing_bars():
    # Filled before the window: only the change from the last mark before it counts.
    old = _put("2021-12-30", 100.0,
               [("2021-12-30", -1000.65), ("2021-12-31", -1500.65), ("2022-01-03", -1600.65),
                ("2022-01-05", -2600.65)])
    # 2022-01-04 has no bar for it: the put stays open with a 0 day return.
    sessions = ["2022-01-03", "2022-01-04", "2022-01-05"]
    expected = (1 - 0.01) * 1.0 * (1 - 0.10) - 1
    assert iv.crash_window_drawdown([old], sessions) == pytest.approx(expected, abs=1e-12)
    assert iv.crash_window_drawdown([], sessions) == 0.0
    assert iv.crash_window_drawdown([old], []) is None


def test_crash_window_stats_windows_trade_fields_and_missing_coverage():
    assert [(n, s, e) for n, s, e in iv.CRASH_WINDOWS] == [
        ("2011", "2011-05-01", "2011-10-31"),
        ("2018-Q4", "2018-10-01", "2018-12-31"),
        ("2020-Q1", "2020-02-01", "2020-04-30"),
        ("2022", "2022-01-01", "2022-12-31"),
    ]
    inside = _put("2020-02-03", 100.0, [("2020-02-03", -20.0), ("2020-02-04", -500.0)],
                  assignment_loss=5.0)
    other = _put("2020-02-05", 100.0, [("2020-02-05", -20.0), ("2020-02-06", 300.0)])
    out = iv.crash_window_stats([inside, other], data_first="2018-01-02", data_last="2020-03-31")
    q1 = out["2020-Q1"]
    assert q1["trades"] == 2
    assert q1["assignment_rate"] == pytest.approx(0.5)
    assert q1["worst_return_on_collateral"] == pytest.approx(-0.05)
    assert q1["p5_return_on_collateral"] == pytest.approx(-0.05 + 0.05 * 0.08)
    assert q1["complete"] is False and 0 < q1["sessions"] < q1["sessions_total"]
    assert q1["max_drawdown"] < 0
    # No data at all for the window: missing, never zero.
    assert out["2022"]["max_drawdown"] is None and out["2022"]["sessions"] == 0
    assert out["2011"]["max_drawdown"] is None
    # A fully covered window with no put open is a real 0.
    assert out["2018-Q4"] | {"complete": True, "max_drawdown": 0.0, "trades": 0} == out["2018-Q4"]
    assert out["2018-Q4"]["assignment_rate"] is None


# ---------------------------------------------------------------------------
# Sensitivity settings, Track 2, canonical JSON
# ---------------------------------------------------------------------------

def test_sensitivity_settings_are_the_eight_single_changes():
    cfg = income_config.load_income_rules()
    settings = iv.sensitivity_settings(cfg)
    got = {}
    for name, cfg_s, kwargs, rerun_mechanical in settings:
        changed = {
            f"{section}.{key}": cfg_s[section][key]
            for section in ("market_safety", "entry_timing")
            for key in cfg_s[section]
            if cfg_s[section][key] != cfg[section][key]
        }
        got[name] = (changed, kwargs, rerun_mechanical)
    assert got == {
        "spread_4pct": ({}, {"spread_pct": 4.0}, True),
        "spread_16pct": ({}, {"spread_pct": 16.0}, True),
        "r_0": ({}, {"risk_free_rate": 0.0}, True),
        "skew_on": ({}, {"skew_enabled": True}, True),
        "vix_spike_pct_15": ({"market_safety.vix_spike_pct": 15}, {}, False),
        "vix_spike_pct_25": ({"market_safety.vix_spike_pct": 25}, {}, False),
        "pullback_lookback_42": ({"entry_timing.pullback_lookback_sessions": 42}, {}, False),
        "pullback_lookback_126": ({"entry_timing.pullback_lookback_sessions": 126}, {}, False),
    }


def test_track2_slices_full_run_from_2022_by_symbol_and_mapped_from():
    mk = lambda fill, sym, base: _put(fill, 100.0, [(fill, 100.0)], symbol=sym, mapped_from=base)
    full = [mk("2021-12-31", "NVDL", "NVDA"), mk("2022-01-03", "NVDL", "NVDA"),
            mk("2023-05-01", "TSLA", None)]
    result = iv.TradeSimulationResult(
        variants=("monthly_churn",),
        counts={},
        trades={"full": {"monthly_churn": full}},
    )
    t2 = iv.track2_for_report(result)
    assert t2["flag"] == "short history / single regime"
    assert t2["start"] == "2022-01-01"
    bucket = t2["variants"]["monthly_churn"]
    assert {k: v["trades"] for k, v in bucket["by_symbol"].items()} == {"NVDL": 1, "TSLA": 1}
    assert {k: v["trades"] for k, v in bucket["by_mapped_from"].items()} == {"NVDA": 1, "(no swap)": 1}


def test_canonical_json_writes_positive_infinity_as_inf():
    text = study.dumps_canonical({"b": math.inf, "a": 0.12345678, "c": math.nan, "d": -math.inf})
    assert text == '{\n "a": 0.123457,\n "b": "inf",\n "c": null,\n "d": null\n}\n'
    assert study._fmt_float(math.inf) == "inf"


# ---------------------------------------------------------------------------
# Committed fixture example
# ---------------------------------------------------------------------------

def test_committed_fixture_example_matches_what_the_cli_produces(tmp_path, monkeypatch):
    committed = {
        name: (EXAMPLE_DIR / name).read_bytes().replace(b"\r\n", b"\n").decode("utf-8")
        for name in ("report.json", "report.md")
    }
    assert committed["report.md"].startswith("FIXTURE - NOT EVIDENCE\n")
    doc = json.loads(committed["report.json"])
    assert doc["header"] == "FIXTURE - NOT EVIDENCE"
    # The commit hash is the one input that moves with every commit.
    monkeypatch.setattr(study, "_git_commit", lambda: doc["inputs"]["git_commit"])
    monkeypatch.delenv("DATABASE_URL", raising=False)
    out = tmp_path / "out"
    assert study.main(write_report_fixture(tmp_path / "in") + ["--out", str(out)]) == 0
    for name, text in committed.items():
        assert (out / name).read_bytes().decode("utf-8") == text, name
