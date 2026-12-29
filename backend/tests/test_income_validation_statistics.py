"""Tests for INCOME-STAGE2-STUDY T5a (#1151): purged splits, statistics, bootstrap CI.

Synthetic fixtures only: no database, no network.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import random
import sys
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]
_SCRIPTS = _BACKEND / "scripts"
for _p in (_BACKEND, _SCRIPTS, _BACKEND / "tests"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from app.services import income_validation as iv  # noqa: E402
import income_validation_study as study  # noqa: E402
from test_income_validation_trades import (  # noqa: E402
    _alternating_closes,
    _bar,
    _trading_days,
    _write_vix_dir,
)


def _trade(
    fill: str,
    roc: float,
    *,
    expiry: str | None = None,
    symbol: str = "TSLA",
    annualized: float | None = None,
    assignment_loss: float = 0.0,
    exit_reason: str = "expired_worthless",
) -> dict:
    return {
        "fill_date": fill,
        "expiry": expiry or fill,
        "symbol": symbol,
        "return_on_collateral": roc,
        "annualized_roc": roc * 10 if annualized is None else annualized,
        "assignment_loss": assignment_loss,
        "exit_reason": exit_reason,
    }


# ---------------------------------------------------------------------------
# Purged split
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "fill, expiry, split",
    [
        ("2009-01-02", "2009-02-20", "evaluation"),
        ("2024-12-02", "2024-12-31", "evaluation"),
        ("2024-12-02", "2025-01-01", "purged"),
        ("2024-12-31", "2025-02-21", "purged"),
        ("2025-01-01", "2025-02-21", "holdout"),
        ("2026-12-31", "2027-02-19", "holdout"),
        ("2008-12-31", "2009-02-20", None),
        ("2027-01-04", "2027-02-19", None),
    ],
)
def test_purge_boundary_split(fill, expiry, split):
    assert iv.trade_split(fill, expiry) == split


# ---------------------------------------------------------------------------
# Month-clustered bootstrap
# ---------------------------------------------------------------------------

def test_bootstrap_known_answer_two_months():
    # Two one-trade months: resampled means are a (25%), (a+b)/2 (50%), b (25%),
    # so the 2.5th / 97.5th percentiles are exactly a and b.
    trades = [_trade("2020-01-06", -0.02), _trade("2020-02-03", 0.04)]
    assert iv.bootstrap_mean_ci(trades) == pytest.approx((-0.02, 0.04))


def test_bootstrap_known_answer_unequal_months_pools_trades():
    # Eight months of unequal size: resample whole months, mean over all resampled trades.
    sizes_vals = [(1, 0.05), (4, -0.03), (2, 0.01), (7, 0.02), (1, -0.20), (3, 0.03), (2, 0.0), (5, 0.015)]
    trades = [
        _trade(f"2020-{m:02d}-{10 + i}", val)
        for m, (n, val) in enumerate(sizes_vals, start=1)
        for i in range(n)
    ]
    rng = random.Random(20261225)
    clusters = [[val] * n for n, val in sizes_vals]
    means = []
    for _ in range(2000):
        pooled = [x for c in rng.choices(clusters, k=len(clusters)) for x in c]
        means.append(math.fsum(pooled) / len(pooled))
    means.sort()

    def _pct(p: float) -> float:
        pos = p / 100.0 * 1999
        lo = int(pos)
        return means[lo] + (means[lo + 1] - means[lo]) * (pos - lo)

    got = iv.bootstrap_mean_ci(list(reversed(trades)))
    assert got == pytest.approx((_pct(2.5), _pct(97.5)), abs=1e-12)
    assert iv.BOOTSTRAP_RESAMPLES == 2000 and iv.BOOTSTRAP_SEED == 20261225


def test_bootstrap_under_two_months_is_null():
    assert iv.bootstrap_mean_ci([]) is None
    assert iv.bootstrap_mean_ci([_trade("2020-01-06", 0.01), _trade("2020-01-07", 0.02)]) is None


# ---------------------------------------------------------------------------
# Per-split statistics and the tail-adjusted null rules
# ---------------------------------------------------------------------------

def test_split_statistics_known_answers_and_positive_p5_tail_adjusted():
    trades = [
        _trade("2020-01-06", 0.01, symbol="AAA", exit_reason="early_buyback"),
        _trade("2020-02-03", 0.02, symbol="BBB", exit_reason="early_buyback"),
        _trade("2020-03-02", 0.03, symbol="AAA"),
        _trade("2020-04-06", 0.04, symbol="AAA", assignment_loss=1.5, exit_reason="assigned_at_expiry"),
        _trade("2020-05-04", 0.10, symbol="AAA"),
    ]
    st = iv.summarize_split_trades(trades)
    assert st["trades"] == 5
    assert st["symbols"] == 2
    assert st["mean_return_on_collateral"] == pytest.approx(0.04)
    assert st["median_return_on_collateral"] == pytest.approx(0.03)
    assert st["mean_annualized_roc"] == pytest.approx(0.4)
    assert st["assignment_rate"] == pytest.approx(0.2)
    assert st["early_exit_rate"] == pytest.approx(0.4)
    # P5: position 0.05 * 4 = 0.2 -> 0.01 + 0.2 * 0.01.
    assert st["p5_return_on_collateral"] == pytest.approx(0.012)
    assert st["worst_return_on_collateral"] == 0.01
    assert st["tail_adjusted_return"] == pytest.approx(0.04 / 0.012)
    assert st["ci95"] is not None and st["ci95"][0] <= 0.04 <= st["ci95"][1]


def test_tail_adjusted_negative_p5_and_zero_p5():
    neg = iv.summarize_split_trades([_trade("2020-01-06", -0.10), _trade("2020-02-03", 0.30)])
    # P5 = -0.10 + 0.05 * 0.40 = -0.08; mean 0.10.
    assert neg["tail_adjusted_return"] == pytest.approx(0.10 / 0.08)

    zero_up = iv.summarize_split_trades(
        [_trade("2020-01-06", 0.0), _trade("2020-02-03", 0.0), _trade("2020-03-02", 0.3)]
    )
    assert zero_up["p5_return_on_collateral"] == 0.0
    assert zero_up["tail_adjusted_return"] == math.inf

    zero_flat = iv.summarize_split_trades([_trade("2020-01-06", 0.0), _trade("2020-02-03", 0.0)])
    assert zero_flat["tail_adjusted_return"] is None


def test_empty_split_statistics_are_null_not_zero():
    st = iv.summarize_split_trades([])
    assert st["trades"] == 0 and st["symbols"] == 0
    assert {v for k, v in st.items() if k not in ("trades", "symbols")} == {None}


def test_statistics_report_splits_skips_and_inf_string():
    result = iv.TradeSimulationResult(
        variants=("monthly_churn",),
        counts={},
        trades={
            run: {
                "monthly_churn": [
                    _trade("2024-06-03", 0.0, expiry="2024-07-19"),
                    _trade("2024-07-22", 0.0, expiry="2024-08-16"),
                    _trade("2024-09-03", 0.3, expiry="2024-10-18"),
                    _trade("2024-12-02", 0.5, expiry="2025-01-17"),
                ]
            }
            for run in iv.RUN_NAMES
        },
        skipped_overlap_fills={
            run: {"monthly_churn": ["2024-06-04", "2024-12-03", "2025-01-02"]}
            for run in iv.RUN_NAMES
        },
    )
    rep = iv.statistics_for_report(result)
    bucket = rep["full"]["monthly_churn"]
    assert bucket["evaluation"]["trades"] == 3
    assert bucket["evaluation"]["tail_adjusted_return"] == "inf"
    assert bucket["evaluation"]["skipped_overlap"] == 2
    assert bucket["holdout"]["trades"] == 0
    assert bucket["holdout"]["skipped_overlap"] == 1
    assert bucket["purged"] == {"trades": 1}
    dumped = json.loads(study.dumps_canonical(rep))
    assert dumped["full"]["monthly_churn"]["evaluation"]["tail_adjusted_return"] == "inf"


# ---------------------------------------------------------------------------
# CLI report integration
# ---------------------------------------------------------------------------

def test_cli_report_includes_split_statistics(tmp_path, monkeypatch):
    dates = _trading_days(dt.date(2024, 9, 3), 150)
    bars = {
        sym: [_bar(d, c) for d, c in zip(dates, _alternating_closes(start, step, len(dates)))]
        for sym, start, step in (("SPY", 400.0, 0.01), ("QQQ", 350.0, 0.01), ("TSLA", 100.0, 0.055))
    }
    bars_path = tmp_path / "bars.json"
    bars_path.write_text(json.dumps(bars), encoding="utf-8")
    vix_dir = _write_vix_dir(tmp_path / "vix", dates, [28.0] * len(dates))
    macro_csv = tmp_path / "macro.csv"
    macro_csv.write_text("name,date\nFOMC,2026-12-16\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    monkeypatch.delenv("DATABASE_URL", raising=False)

    rc = study.main([
        "--bars-json", str(bars_path),
        "--vix-dir", str(vix_dir),
        "--macro-csv", str(macro_csv),
        "--symbols", "TSLA",
        "--start", dates[25].isoformat(),
        "--end", dates[-1].isoformat(),
        "--skip-sensitivity",
        "--out", str(out_dir),
    ])
    assert rc == 0

    rj = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    rm = (out_dir / "report.md").read_text(encoding="utf-8")
    stats = rj["statistics"]
    assert set(stats) == set(iv.RUN_NAMES)
    for run in iv.RUN_NAMES:
        assert set(stats[run]) == set(iv.VARIANTS)
        for variant in iv.VARIANTS:
            bucket = stats[run][variant]
            assert set(bucket) == {"evaluation", "purged", "holdout"}
            counts = rj["trades"][run][variant]["counts"]
            assert sum(bucket[s]["trades"] for s in bucket) == counts["completed"]
            assert (
                bucket["evaluation"]["skipped_overlap"] + bucket["holdout"]["skipped_overlap"]
                == counts["skipped_overlap"]
            )

    mech = stats["mechanical"]["monthly_churn"]
    assert mech["evaluation"]["trades"] >= 1
    assert mech["purged"]["trades"] >= 1
    assert mech["holdout"]["trades"] >= 1
    assert mech["evaluation"]["skipped_overlap"] >= 1

    assert "## Statistics" in rm
    for split in ("evaluation", "purged", "holdout"):
        assert f"| mechanical | monthly_churn | {split} |" in rm
    assert "Skipped Overlap" in rm
