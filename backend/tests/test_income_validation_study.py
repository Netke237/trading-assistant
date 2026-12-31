"""Tests for INCOME-STAGE2-STUDY T1 (#1145): read-only data loaders and CLI skeleton.

Synthetic fixtures only: no database, no network.
"""
from __future__ import annotations

import ast
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]
_SCRIPTS = _BACKEND / "scripts"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
if str(_BACKEND / "tests") not in sys.path:
    sys.path.insert(0, str(_BACKEND / "tests"))

from app.services import income_config  # noqa: E402
from app.services import income_validation as iv  # noqa: E402
from app.services import income_validation_data as ivd  # noqa: E402
import income_validation_study as study  # noqa: E402
from test_income_validation_report import write_report_fixture  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sha256_lf(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _write_macro_dir(
    macro_dir: Path,
    csv_text: str,
    *,
    coverage_start: str = "2024-01-01",
    coverage_end: str = "2024-12-31",
    sha_override: str | None = None,
    counts_override: dict | None = None,
    rows_override: int | None = None,
    notes: dict | None = None,
    first_date_override: str | None = None,
    last_date_override: str | None = None,
    write_crlf: bool = False,
) -> Path:
    macro_dir.mkdir(parents=True, exist_ok=True)
    disk_bytes = (csv_text.replace("\n", "\r\n") if write_crlf else csv_text).encode("utf-8")
    (macro_dir / "macro_events.csv").write_bytes(disk_bytes)

    lines = [ln for ln in csv_text.replace("\r\n", "\n").splitlines() if ln]
    rows = [ln.split(",") for ln in lines[1:]]
    dates = [d for _n, d in rows]
    counts: dict[str, dict[str, int]] = {}
    for name, date_str in rows:
        yr = date_str[:4]
        bucket = counts.setdefault(yr, {"CPI": 0, "FOMC": 0, "JOBS": 0})
        bucket[name] += 1

    manifest = {
        "files": {
            "macro_events.csv": {
                "sha256": sha_override if sha_override is not None else _sha256_lf(csv_text),
                "first_date": first_date_override if first_date_override is not None else dates[0],
                "last_date": last_date_override if last_date_override is not None else dates[-1],
                "coverage_start": coverage_start,
                "coverage_end": coverage_end,
                "rows": rows_override if rows_override is not None else len(rows),
                "counts_by_year": counts_override if counts_override is not None else counts,
                "source_urls": [
                    "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
                    "https://www.bls.gov/schedule/news_release/cpi.htm",
                ],
                "retrieved": "2026-12-26",
            }
        },
        "notes": notes if notes is not None else {"cancelled_fomc": {}, "rescheduled_releases": []},
    }
    (macro_dir / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return macro_dir


def _sample_macro_csv() -> str:
    return (
        "name,date\n"
        "JOBS,2024-01-05\n"
        "CPI,2024-01-11\n"
        "FOMC,2024-01-31\n"
        "FOMC,2024-12-18\n"
    )


def _bar(
    date: str,
    o: float = 100.0,
    h: float = 102.0,
    low: float = 99.0,
    c: float = 101.0,
    v: float = 1_000_000.0,
    adj_factor: float | None = 1.0,
    *,
    use_time_key: bool = False,
) -> dict:
    row = {
        "time" if use_time_key else "date": date,
        "open": o,
        "high": h,
        "low": low,
        "close": c,
        "volume": v,
        "adj_factor": adj_factor,
    }
    return row


def _fake_db_connector(rows: list[dict], seen: dict, *, fail_fetch: Exception | None = None):
    class Tx:
        def __init__(self, readonly: bool):
            seen["readonly"] = readonly

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    class Conn:
        def transaction(self, readonly: bool = False):
            return Tx(readonly)

        async def fetch(self, sql: str, *args):
            seen["sql"].append(sql)
            seen["args"].append(args)
            if fail_fetch is not None:
                raise fail_fetch
            return rows

        async def close(self):
            seen["closed"] = True

    async def fake_connect(dsn: str, **kw):
        seen["dsn"] = dsn
        seen["connect_kw"] = kw
        return Conn()

    return fake_connect


# ---------------------------------------------------------------------------
# Read-only guarantee (T1 half) and determinism (T5b half), one test name
# ---------------------------------------------------------------------------

def test_study_is_read_only_and_deterministic(tmp_path):
    """Read-only half (T1): static SQL scan, import hygiene, read-only DB session,
    no min_bars drop of short-history partners, and live Income label untouched.
    Determinism half (T5b): two CLI processes with different hash seeds write
    byte-identical ``report.json`` and ``report.md``.
    """
    forbidden_sql = re.compile(
        r"\b(INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|TRUNCATE|COPY|GRANT)\b",
        re.IGNORECASE,
    )
    data_path = _BACKEND / "app" / "services" / "income_validation_data.py"
    cli_path = _SCRIPTS / "income_validation_study.py"

    for path in (data_path, cli_path):
        src = path.read_text(encoding="utf-8")
        assert forbidden_sql.search(src) is None, f"forbidden SQL token in {path.name}"
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            for m in mods:
                assert not m.startswith("app.database"), f"{path.name} imports {m}"
                assert "options_profiles_offline_study" not in m, f"{path.name} imports {m}"
        # asyncpg must never be imported at module top level
        for node in tree.body:
            if isinstance(node, ast.Import):
                assert all(a.name != "asyncpg" for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert (node.module or "") != "asyncpg"

    data_src = data_path.read_text(encoding="utf-8")
    assert "default_transaction_read_only" in data_src
    assert "readonly=True" in data_src

    cfg = income_config.load_income_rules()
    assert cfg["labels"]["unvalidated"] == "Unvalidated"
    symbols = ivd.study_universe_symbols(cfg)
    assert {"SPY", "QQQ"} <= set(symbols)
    assert set(cfg["universe"]["mega_caps"]) <= set(symbols)
    assert set(cfg["universe"]["beginner_etfs"]) <= set(symbols)
    assert set(cfg["leveraged_mapping"].values()) <= set(symbols)

    db_rows = [
        {"symbol": "SPY", "date": dt.date(2024, 1, 2), "open": 470, "high": 475,
         "low": 469, "close": 472, "volume": 1000, "adj_factor": 1.0},
        {"symbol": "NVDL", "date": dt.date(2024, 1, 2), "open": 20, "high": 22,
         "low": 19, "close": 21, "volume": 500, "adj_factor": 0.5},
        {"symbol": "NVDL", "date": dt.date(2024, 1, 3), "open": 21, "high": 23,
         "low": 20, "close": 22, "volume": 600, "adj_factor": None},
    ]
    seen: dict = {"sql": [], "args": [], "closed": False}
    out = ivd.read_bars_db(
        "postgresql+asyncpg://u:pw@host:5432/db",
        symbols,
        start="2024-01-01",
        end="2024-12-31",
        connect=_fake_db_connector(db_rows, seen),
    )
    assert seen["dsn"] == "postgresql://u:pw@host:5432/db"
    assert seen["connect_kw"] == {"server_settings": {"default_transaction_read_only": "on"}}
    assert seen["readonly"] is True
    assert seen["closed"] is True
    assert len(seen["sql"]) == 1
    assert seen["sql"][0] == (
        "SELECT symbol, date, open, high, low, close, volume, adj_factor "
        "FROM ohlcv_daily WHERE symbol = ANY($1::text[]) AND date >= $2 AND date <= $3 "
        "ORDER BY symbol, date"
    )
    assert seen["args"][0] == (symbols, dt.date(2024, 1, 1), dt.date(2024, 12, 31))
    assert len(out["NVDL"]) == 2  # short-history partner is never dropped

    # Connection closes even when fetch fails
    seen_err: dict = {"sql": [], "args": [], "closed": False}
    with pytest.raises(RuntimeError, match="boom"):
        ivd.read_bars_db(
            "postgresql://u:pw@host/db",
            ["SPY", "QQQ"],
            start="2024-01-01",
            end="2024-12-31",
            connect=_fake_db_connector([], seen_err, fail_fetch=RuntimeError("boom")),
        )
    assert seen_err["closed"] is True

    args = write_report_fixture(tmp_path / "in")
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    outputs = []
    for seed in ("1", "2"):
        out_dir = tmp_path / f"run{seed}"
        subprocess.run(
            [sys.executable, str(cli_path), *args, "--out", str(out_dir)],
            check=True,
            capture_output=True,
            env=env | {"PYTHONHASHSEED": seed},
        )
        outputs.append([(out_dir / n).read_bytes() for n in ("report.json", "report.md")])
    assert outputs[0] == outputs[1]


# ---------------------------------------------------------------------------
# Verdicts, purged holdout, and the full report (#1140 Acceptance 6)
# ---------------------------------------------------------------------------

def _stats(trades=60, symbols=3, mean=0.01, ci=(0.001, 0.02), ann=0.20, tail=0.5):
    return {
        "trades": trades,
        "symbols": symbols,
        "mean_return_on_collateral": mean,
        "ci95": ci,
        "mean_annualized_roc": ann,
        "tail_adjusted_return": tail,
    }


def _crash(q1=-0.10, y2022=-0.10, complete=True):
    return {
        "2020-Q1": {"max_drawdown": q1, "complete": complete},
        "2022": {"max_drawdown": y2022, "complete": complete},
    }


CANDIDATE = "Backtested (estimated premiums) candidate"
UNVALIDATED = "Unvalidated (Income)"
INCONCLUSIVE = "Inconclusive"


@pytest.mark.parametrize(
    "evaluation, holdout, mechanical, crash, verdict",
    [
        (_stats(), _stats(trades=15), _stats(ann=0.10, tail=0.5), _crash(), CANDIDATE),
        # 1. sample size
        (_stats(trades=59), _stats(trades=15), _stats(ann=0.10), _crash(), INCONCLUSIVE),
        (_stats(symbols=2), _stats(trades=15), _stats(ann=0.10), _crash(), INCONCLUSIVE),
        (_stats(), _stats(trades=14), _stats(ann=0.10), _crash(), INCONCLUSIVE),
        # 2. edge
        (_stats(ci=(0.0, 0.02)), _stats(trades=15), _stats(ann=0.10), _crash(), UNVALIDATED),
        (_stats(ci=None), _stats(trades=15), _stats(ann=0.10), _crash(), UNVALIDATED),
        (_stats(), _stats(trades=15, mean=0.0), _stats(ann=0.10), _crash(), UNVALIDATED),
        # 3. beats mechanical on either measure, strictly
        (_stats(), _stats(trades=15), _stats(ann=0.20, tail=0.5), _crash(), UNVALIDATED),
        (_stats(), _stats(trades=15), _stats(ann=0.30, tail=0.4), _crash(), CANDIDATE),
        (_stats(ann=None, tail=None), _stats(trades=15), _stats(), _crash(), UNVALIDATED),
        (_stats(), _stats(trades=15), _stats(ann=None, tail=None), _crash(), CANDIDATE),
        (_stats(tail=float("inf")), _stats(trades=15), _stats(ann=0.30, tail=float("inf")), _crash(),
         UNVALIDATED),
        # 4. crash drawdown
        (_stats(), _stats(trades=15), _stats(ann=0.10), _crash(q1=-0.25), UNVALIDATED),
        (_stats(), _stats(trades=15), _stats(ann=0.10), _crash(y2022=-0.30), UNVALIDATED),
        (_stats(), _stats(trades=15), _stats(ann=0.10), _crash(q1=None), UNVALIDATED),
        (_stats(), _stats(trades=15), _stats(ann=0.10), _crash(complete=False), UNVALIDATED),
        (_stats(), _stats(trades=15), _stats(ann=0.10), _crash(q1=-0.2499), CANDIDATE),
    ],
)
def test_adoption_bar_rules(evaluation, holdout, mechanical, crash, verdict):
    assert iv.adoption_verdict(evaluation, holdout, mechanical, crash)["verdict"] == verdict


def test_verdict_table_and_purged_holdout_split(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    args = write_report_fixture(tmp_path / "in")
    out = tmp_path / "out"
    assert study.main(args + ["--out", str(out)]) == 0
    rj = json.loads((out / "report.json").read_text(encoding="utf-8"))
    rm = (out / "report.md").read_text(encoding="utf-8")

    variants = {"monthly_churn", "low_risk_weekly", "set_and_forget", "aggressive_assignment"}
    assert set(iv.VARIANTS) == variants
    runs = {"full", "drop_gate1", "drop_gate3", "drop_gate4", "drop_gate5", "mechanical"}
    windows = {"2011", "2018-Q4", "2020-Q1", "2022"}
    # Full run, ablations and mechanical baseline, purged vs holdout.
    assert set(rj["statistics"]) == runs == set(rj["crash_windows"])
    for run in runs:
        for variant in variants:
            assert set(rj["statistics"][run][variant]) == {"evaluation", "purged", "holdout"}
            assert set(rj["crash_windows"][run][variant]) == windows
    mech = rj["statistics"]["mechanical"]["monthly_churn"]
    assert mech["purged"]["trades"] >= 1 and mech["holdout"]["trades"] >= 1
    # The fixture's data (2024-10..2025-04) covers no crash window: missing, not zero.
    assert rj["crash_windows"]["full"]["monthly_churn"]["2022"]["max_drawdown"] is None

    # Sensitivity: baseline plus the eight runs, per variant.
    names = [
        "baseline", "spread_4pct", "spread_16pct", "r_0", "skew_on", "vix_spike_pct_15",
        "vix_spike_pct_25", "pullback_lookback_42", "pullback_lookback_126",
    ]
    sens = rj["sensitivity"]
    assert sens["skipped"] is False
    assert set(sens["runs"]) == set(names)
    for name in names:
        assert set(sens["runs"][name]) == variants
        for row in sens["runs"][name].values():
            assert {"trades", "mean_return_on_collateral", "ci95", "verdict"} <= set(row)
    # Each pricing change reaches the mechanical baseline it is compared with.
    def _mechanical(name):
        return sens["runs"][name]["monthly_churn"]["mechanical_mean_return_on_collateral"]

    for name in ("spread_4pct", "spread_16pct", "r_0", "skew_on"):
        assert _mechanical(name) != _mechanical("baseline"), name

    # Verdicts: every variant, too few trades in the fixture, so Inconclusive.
    assert set(rj["verdicts"]) == variants
    for variant in variants:
        assert rj["verdicts"][variant]["verdict"] == INCONCLUSIVE
        assert sens["runs"]["baseline"][variant]["verdict"] == INCONCLUSIVE
    assert set(rj["track2"]["variants"]) == variants
    assert rj["track3"]["pooled"]

    for heading in (
        "## Verdicts", "## Crash Windows", "## Sensitivity", "## Track 2", "## Track 3", "## Limits",
    ):
        assert heading in rm, heading
    assert "| monthly_churn | Inconclusive |" in rm
    for name in names:
        assert f"| {name} | monthly_churn |" in rm

    skipped = tmp_path / "skipped"
    assert study.main(args + ["--skip-sensitivity", "--out", str(skipped)]) == 0
    rj2 = json.loads((skipped / "report.json").read_text(encoding="utf-8"))
    assert rj2["sensitivity"] == {"skipped": True, "runs": {}}
    assert rj2["verdicts"] == rj["verdicts"]
    assert "Skipped (`--skip-sensitivity`)" in (skipped / "report.md").read_text(encoding="utf-8")


def test_income_validation_data_is_in_income_files():
    from tests.test_income_never_reaches_orders import income_files

    names = {p.name for p in income_files()}
    assert "income_validation_data.py" in names


# ---------------------------------------------------------------------------
# Universe & DSN helpers
# ---------------------------------------------------------------------------

def test_study_universe_symbols_override_always_keeps_spy_and_qqq():
    cfg = income_config.load_income_rules()
    assert ivd.study_universe_symbols(cfg, ["AAPL", "NVDL"]) == ["AAPL", "NVDL", "QQQ", "SPY"]
    assert ivd.study_universe_symbols(cfg, ["SPY", "MSFT", "MSFT"]) == ["MSFT", "QQQ", "SPY"]


@pytest.mark.parametrize(
    "given,expected",
    [
        ("postgresql+asyncpg://u:p@h:5433/db", "postgresql://u:p@h:5433/db"),
        ("postgresql+psycopg2://u:p@h/db", "postgresql://u:p@h/db"),
        ("postgres+asyncpg://u:p@h/db", "postgresql://u:p@h/db"),
        ("postgresql://u:p@h/db", "postgresql://u:p@h/db"),
        ("postgres://u:p@h/db", "postgres://u:p@h/db"),
    ],
)
def test_dsn_normalisation(given, expected):
    assert ivd.normalise_dsn(given) == expected


# ---------------------------------------------------------------------------
# Two price scales, validation, no min_bars floor
# ---------------------------------------------------------------------------

def test_symbol_bars_scaling_null_adj_and_raw_scale_unknown():
    rows_scaled = [
        _bar("2024-01-02", 100, 110, 90, 104, 1000, adj_factor=0.5),
        _bar("2024-01-03", 52, 55, 50, 54, 1200, adj_factor=None, use_time_key=True),
    ]
    sb = ivd.make_symbol_bars("NVDA", rows_scaled)
    assert sb.dates == ["2024-01-02", "2024-01-03"]
    assert (sb.raw_open[0], sb.raw_high[0], sb.raw_low[0], sb.raw_close[0]) == (100.0, 110.0, 90.0, 104.0)
    assert (sb.open[0], sb.high[0], sb.low[0], sb.close[0]) == (50.0, 55.0, 45.0, 52.0)
    assert sb.adj_factor == [0.5, 1.0]
    assert (sb.open[1], sb.high[1], sb.low[1], sb.close[1]) == (52.0, 55.0, 50.0, 54.0)
    assert sb.raw_scale_unknown is False
    assert sb.raw_close_by_date("2024-01-02") == 104.0
    assert sb.adj_close_by_date("2024-01-02") == 52.0
    assert sb.adj_close_by_date("2024-01-04") is None
    assert sb.candles[0] == {
        "time": "2024-01-02",
        "open": 50.0,
        "high": 55.0,
        "low": 45.0,
        "close": 52.0,
        "volume": 1000.0,
    }
    assert sb.candles[1]["time"] == "2024-01-03"
    assert sb.candles_in_range("2024-01-02", "2024-01-02") == [sb.candles[0]]

    rows_unknown = [
        _bar("2024-01-02", adj_factor=1.0),
        _bar("2024-01-03", adj_factor=None),
    ]
    sb_u = ivd.make_symbol_bars("NVDL", rows_unknown)
    assert sb_u.raw_scale_unknown is True
    assert len(sb_u) == 2

    # build_symbol_bars_map keeps short-history partner without any min_bars drop
    built = ivd.build_symbol_bars_map({"NVDA": rows_scaled, "NVDL": rows_unknown})
    assert set(built) == {"NVDA", "NVDL"}
    assert len(built["NVDL"]) == 2


@pytest.mark.parametrize(
    "bad_row",
    [
        _bar("2024-01-02", adj_factor=0.0),
        _bar("2024-01-02", adj_factor=-1.0),
        _bar("2024-01-02", adj_factor=float("nan")),
        _bar("2024-01-02", adj_factor=float("inf")),
        _bar("2024-01-02", o=0.0),
        _bar("2024-01-02", h=-1.0),
        _bar("2024-01-02", low=float("nan")),
        _bar("2024-01-02", c=float("inf")),
        _bar("2024-01-02", o=100, h=95, low=99, c=97),  # high < low
        _bar("2024-01-02", v=-5),
        _bar("2024-1-2"),
        {"date": "2024-01-02", "time": "2024-01-03", "open": 10, "high": 11, "low": 9, "close": 10},
        {"open": 10, "high": 11, "low": 9, "close": 10},
    ],
)
def test_symbol_bars_rejects_invalid_rows(bad_row):
    with pytest.raises(ValueError):
        ivd.make_symbol_bars("BAD", [bad_row])


def test_symbol_bars_rejects_duplicate_date():
    with pytest.raises(ValueError, match="duplicate"):
        ivd.make_symbol_bars("DUP", [_bar("2024-01-02"), _bar("2024-01-02")])


def test_load_bars_json_accepts_both_shapes(tmp_path):
    dict_file = tmp_path / "dict.json"
    dict_file.write_text(json.dumps({"SPY": [_bar("2024-01-02")]}), encoding="utf-8")
    list_file = tmp_path / "list.json"
    list_file.write_text(json.dumps([{"symbol": "SPY", "bars": [_bar("2024-01-02")]}]), encoding="utf-8")
    assert ivd.load_bars_json(dict_file) == ivd.load_bars_json(list_file)


# ---------------------------------------------------------------------------
# VIX loader and manifest verification
# ---------------------------------------------------------------------------

def test_vix_loader_real_manifest_and_asof_window():
    vix = ivd.load_vix(ivd.DEFAULT_VIX_DIR, verify=True)
    assert vix.first_date == "2009-01-02"
    assert vix.last_date is not None and vix.rows > 4000
    assert re.fullmatch(r"[0-9a-f]{64}", vix.sha256)
    assert vix.exact("2020-03-16") is not None
    assert vix.asof("2020-03-15") == vix.exact("2020-03-13")
    win = vix.window("2020-03-13", "2020-03-16")
    assert [r["time"] for r in win] == ["2020-03-13", "2020-03-16"]
    assert all(set(r) == {"time", "close"} for r in win)


def test_vix_manifest_mismatch_refused(tmp_path):
    (tmp_path / "VIX.csv").write_text("DATE,OPEN,HIGH,LOW,CLOSE\n01/02/2024,10,11,9,10\n", encoding="utf-8")
    (tmp_path / "MANIFEST.json").write_text(
        json.dumps({"files": {"VIX.csv": {"sha256": "0" * 64}}}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="sha256"):
        ivd.load_vix(tmp_path, verify=True)

    # Empty files dict must not pass vacuously
    (tmp_path / "MANIFEST.json").write_text(json.dumps({"files": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="VIX.csv"):
        ivd.load_vix(tmp_path, verify=True)


# ---------------------------------------------------------------------------
# Macro events CSV and manifest contract
# ---------------------------------------------------------------------------

def test_macro_events_crlf_safe_manifest_and_coverage(tmp_path):
    csv_text = _sample_macro_csv()
    mdir = _write_macro_dir(
        tmp_path / "macro",
        csv_text,
        coverage_start="2024-01-01",
        coverage_end="2024-12-31",
        write_crlf=True,
    )
    macro = ivd.load_macro_events(mdir, verify=True)
    assert macro.manifest_verified is True
    assert macro.sha256 == _sha256_lf(csv_text)
    assert macro.first_date == "2024-01-05"
    assert macro.last_date == "2024-12-18"
    assert macro.coverage_start == "2024-01-01"
    assert macro.coverage_end == "2024-12-31"
    assert macro.rows == 4
    assert macro.events[0] == {"name": "JOBS", "date": "2024-01-05"}

    # Full-year range passes because coverage_start/end enclose first/last event year
    assert ivd.check_macro_coverage(macro, "2024-01-01", "2024-12-31") == []
    assert ivd.check_macro_coverage(macro, "2023-12-31", "2024-12-31") != []
    assert ivd.check_macro_coverage(macro, "2024-01-01", "2025-01-01") != []


@pytest.mark.parametrize(
    "bad_csv,match",
    [
        ("event,date\nFOMC,2024-01-31\n", "header"),
        ("name,date\nGDP,2024-01-31\n", "name"),
        ("name,date\nFOMC,2024-01-06\n", "weekday"),        # Saturday
        ("name,date\nFOMC,2024-1-31\n", "date"),
        ("name,date\nFOMC,2024-01-31\nFOMC,2024-01-31\n", "duplicate"),
        ("name,date\nFOMC,2024-02-01\nCPI,2024-01-31\n", "sorted"),
        ("name,date\nJOBS,2024-01-31\nCPI,2024-01-31\n", "sorted"),
    ],
)
def test_macro_events_csv_rejects_bad_rows(bad_csv, match):
    with pytest.raises(ValueError, match=match):
        ivd.parse_macro_events_csv(bad_csv)


def test_macro_manifest_rejects_tampering_and_bad_metadata(tmp_path):
    csv_text = _sample_macro_csv()

    d1 = _write_macro_dir(tmp_path / "m_sha", csv_text, sha_override="0" * 64)
    with pytest.raises(ValueError, match="sha256"):
        ivd.load_macro_events(d1, verify=True)

    d2 = _write_macro_dir(tmp_path / "m_rows", csv_text, rows_override=99)
    with pytest.raises(ValueError, match="rows"):
        ivd.load_macro_events(d2, verify=True)

    d3 = _write_macro_dir(
        tmp_path / "m_counts", csv_text, counts_override={"2024": {"CPI": 1, "FOMC": 1, "JOBS": 1}}
    )
    with pytest.raises(ValueError, match="counts_by_year"):
        ivd.load_macro_events(d3, verify=True)

    d4 = _write_macro_dir(tmp_path / "m_cov_yr", csv_text, coverage_end="2026-12-31")
    with pytest.raises(ValueError, match="coverage"):
        ivd.load_macro_events(d4, verify=True)

    d5 = _write_macro_dir(tmp_path / "m_notes", csv_text, notes={"cancelled_fomc": {}})
    with pytest.raises(ValueError, match="rescheduled_releases"):
        ivd.load_macro_events(d5, verify=True)


# ---------------------------------------------------------------------------
# CLI skeleton: fixture runs, real-run refusals, no DSN leak, _safe_write
# ---------------------------------------------------------------------------

def test_cli_fixture_run_writes_inputs_and_fixture_header(tmp_path, monkeypatch):
    bars = {
        "SPY": [_bar("2024-01-02", 470, 475, 469, 472, adj_factor=1.0),
                _bar("2024-01-03", 472, 476, 470, 474, adj_factor=1.0)],
        "QQQ": [_bar("2024-01-02", 400, 405, 399, 402, adj_factor=None, use_time_key=True),
                _bar("2024-01-03", 402, 406, 400, 404, adj_factor=None, use_time_key=True)],
        "NVDA": [_bar("2024-01-02", 100, 102, 98, 101, adj_factor=0.5),
                 _bar("2024-01-03", 50, 52, 49, 51, adj_factor=1.0)],
        "NVDL": [_bar("2024-01-03", 25, 26, 24, 25.5, adj_factor=1.0)],
    }
    bars_path = tmp_path / "bars.json"
    bars_path.write_text(json.dumps(bars), encoding="utf-8")
    macro_csv = tmp_path / "macro.csv"
    macro_csv.write_text("name,date\nFOMC,2024-01-31\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    monkeypatch.delenv("DATABASE_URL", raising=False)

    rc = study.main([
        "--bars-json", str(bars_path),
        "--macro-csv", str(macro_csv),
        "--symbols", "NVDA", "NVDL",
        "--start", "2024-01-01",
        "--skip-sensitivity",
        "--out", str(out_dir),
    ])
    assert rc == 0

    rj_bytes = (out_dir / "report.json").read_bytes()
    rm_bytes = (out_dir / "report.md").read_bytes()
    assert b"\r" not in rj_bytes and rj_bytes.endswith(b"\n")
    assert b"\r" not in rm_bytes and rm_bytes.endswith(b"\n")

    rj = json.loads(rj_bytes.decode("utf-8"))
    rm = rm_bytes.decode("utf-8")
    assert rj["header"] == "FIXTURE - NOT EVIDENCE"
    assert rj["source"] == "fixture"
    assert rm.startswith("FIXTURE - NOT EVIDENCE\n")

    inp = rj["inputs"]
    assert inp["bar_source"] == "bars_json"
    assert inp["bars_file"] == "bars.json"
    assert inp["start"] == "2024-01-01"
    assert inp["end"] == "2024-01-03"
    assert inp["skip_sensitivity"] is True
    assert inp["raw_scale_unknown"] == ["NVDL", "QQQ", "SPY"]
    assert inp["symbols"]["NVDL"] == {
        "bars": 1, "first_date": "2024-01-03", "last_date": "2024-01-03", "raw_scale_unknown": True
    }
    assert inp["symbols"]["NVDA"]["raw_scale_unknown"] is False
    assert inp["vix"]["file"] == "VIX.csv"
    assert inp["vix"]["manifest_verified"] is True
    assert re.fullmatch(r"[0-9a-f]{64}", inp["vix"]["sha256"])
    assert inp["macro"]["manifest_verified"] is False
    assert inp["macro"]["first_date"] == "2024-01-31"
    assert re.fullmatch(r"[0-9a-f]{64}", inp["macro"]["sha256"])
    assert inp["git_commit"]


def test_cli_fixture_bars_with_verified_macro_dir_still_labels_fixture(tmp_path):
    bars_path = tmp_path / "bars.json"
    bars_path.write_text(json.dumps({"SPY": [_bar("2024-01-02")], "QQQ": [_bar("2024-01-02")]}), encoding="utf-8")
    mdir = _write_macro_dir(tmp_path / "macro", _sample_macro_csv())
    out_dir = tmp_path / "out"
    rc = study.main([
        "--bars-json", str(bars_path),
        "--macro-dir", str(mdir),
        "--symbols", "SPY",
        "--start", "2024-01-01",
        "--out", str(out_dir),
    ])
    assert rc == 0
    rj = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    assert rj["header"] == "FIXTURE - NOT EVIDENCE"
    assert rj["inputs"]["macro"]["manifest_verified"] is True


def test_cli_real_run_refuses_bad_manifest_coverage_and_macro_csv(tmp_path, monkeypatch, capsys):
    secret_dsn = "postgresql://user:supersecret@db.internal:5432/trading"
    mdir = _write_macro_dir(
        tmp_path / "macro", _sample_macro_csv(), coverage_start="2024-01-01", coverage_end="2024-12-31"
    )

    def fake_read_bars_db(dsn, symbols, *, start, end, connect=None):
        assert dsn == secret_dsn
        return {"SPY": [_bar("2024-01-02")], "QQQ": [_bar("2024-01-02")]}

    monkeypatch.setattr(ivd, "read_bars_db", fake_read_bars_db)

    # 1. --dsn + --macro-csv refused
    macro_csv = tmp_path / "m.csv"
    macro_csv.write_text(_sample_macro_csv(), encoding="utf-8")
    assert study.main([
        "--dsn", secret_dsn, "--macro-csv", str(macro_csv),
        "--start", "2024-01-01", "--end", "2024-12-31", "--out", str(tmp_path / "o1"),
    ]) == 2
    assert not (tmp_path / "o1" / "report.json").exists()

    # 2. Coverage shortfall refused
    assert study.main([
        "--dsn", secret_dsn, "--macro-dir", str(mdir),
        "--start", "2024-01-01", "--end", "2025-01-15", "--out", str(tmp_path / "o2"),
    ]) == 2
    assert not (tmp_path / "o2" / "report.json").exists()

    # 3. Macro manifest mismatch refused
    bad_mdir = _write_macro_dir(tmp_path / "bad_macro", _sample_macro_csv(), sha_override="0" * 64)
    assert study.main([
        "--dsn", secret_dsn, "--macro-dir", str(bad_mdir),
        "--start", "2024-01-01", "--end", "2024-12-31", "--out", str(tmp_path / "o3"),
    ]) == 2
    assert not (tmp_path / "o3" / "report.json").exists()

    # 4. VIX manifest mismatch refused
    bad_vdir = tmp_path / "bad_vix"
    bad_vdir.mkdir()
    (bad_vdir / "VIX.csv").write_text("DATE,OPEN,HIGH,LOW,CLOSE\n01/02/2024,10,11,9,10\n", encoding="utf-8")
    (bad_vdir / "MANIFEST.json").write_text(
        json.dumps({"files": {"VIX.csv": {"sha256": "0" * 64}}}), encoding="utf-8"
    )
    assert study.main([
        "--dsn", secret_dsn, "--vix-dir", str(bad_vdir), "--macro-dir", str(mdir),
        "--start", "2024-01-01", "--end", "2024-12-31", "--out", str(tmp_path / "o4"),
    ]) == 2
    assert not (tmp_path / "o4" / "report.json").exists()

    # 5. Valid real run succeeds and never writes DSN anywhere
    out_ok = tmp_path / "ok"
    rc = study.main([
        "--dsn", secret_dsn, "--macro-dir", str(mdir),
        "--start", "2024-01-01", "--end", "2024-12-31", "--out", str(out_ok),
    ])
    assert rc == 0
    rj_text = (out_ok / "report.json").read_text(encoding="utf-8")
    rm_text = (out_ok / "report.md").read_text(encoding="utf-8")
    rj = json.loads(rj_text)
    assert rj["header"] == "REAL DATA"
    assert rj["source"] == "real"
    assert rj["inputs"]["bar_source"] == "postgres"
    assert rm_text.startswith("REAL DATA\n")
    cap = capsys.readouterr()
    for blob in (rj_text, rm_text, cap.out, cap.err):
        assert "supersecret" not in blob
        assert secret_dsn not in blob


def test_cli_db_error_and_missing_source_do_not_leak_dsn(tmp_path, monkeypatch, capsys):
    secret_dsn = "postgresql://u:topsecret@h/db"

    def boom(dsn, symbols, *, start, end, connect=None):
        raise RuntimeError(f"failed connecting to {dsn}")

    monkeypatch.setattr(ivd, "read_bars_db", boom)
    mdir = _write_macro_dir(tmp_path / "macro", _sample_macro_csv())
    rc = study.main([
        "--dsn", secret_dsn, "--macro-dir", str(mdir),
        "--start", "2024-01-01", "--end", "2024-12-31", "--out", str(tmp_path / "out"),
    ])
    assert rc == 2
    err = capsys.readouterr().err
    assert "topsecret" not in err and secret_dsn not in err

    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert study.main(["--out", str(tmp_path / "out2")]) == 2
    assert "postgres" not in capsys.readouterr().err.lower()


def test_cli_rejects_bad_out_and_safe_write_blocks_traversal(tmp_path):
    assert study.main([]) == 2
    f = tmp_path / "not_a_dir"
    f.write_text("x", encoding="utf-8")
    assert study.main(["--out", str(f)]) == 2

    with pytest.raises(ValueError, match="outside"):
        study._safe_write(tmp_path, "../escape.json", "{}")
    with pytest.raises(ValueError, match="outside"):
        study._safe_write(tmp_path, "sub/file.json", "{}")
