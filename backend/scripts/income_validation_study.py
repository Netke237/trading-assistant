#!/usr/bin/env python3
"""income_validation_study.py -- offline Stage 2A validation study CLI (INCOME-STAGE2-STUDY).

T1 (#1145) implements the CLI skeleton, input loading, manifest/coverage checks, and the
deterministic ``inputs`` section of ``report.json`` and ``report.md``. Later tickets attach
synthetic chains (T2a), gate replay (T2), trades (T3), Track 3 (T4), statistics (T5a), and
crash windows, sensitivity runs, adoption-bar verdicts and the full report (T5b).

Safety: strictly read-only. Never prints or writes database connection URLs.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Sequence

_BACKEND = Path(__file__).resolve().parents[1]
_REPO = _BACKEND.parent
if str(_BACKEND) not in sys.path:
    sys.path[:0] = [str(_BACKEND)]

from app.services import income_config  # noqa: E402
from app.services import income_universe  # noqa: E402
from app.services import income_validation as iv  # noqa: E402
from app.services import income_validation_data as ivd  # noqa: E402
from app.services.scheduling_tz import MARKET_TZ  # noqa: E402

FLOAT_DIGITS = 6
HEADER_FIXTURE = "FIXTURE - NOT EVIDENCE"
HEADER_REAL = "REAL DATA"

STUDY_LIMITS = [
    "Offline read-only study; live Income scan code and Unvalidated labels are untouched.",
    "Gate 7 (earnings dates) and live open-interest history are not replayed.",
    "Fixed current universe (survivorship bias biases bullish results upward).",
    "Single-stock weeklies are modelled before ~2011-2013 listing availability.",
    "Entries fill at the next NYSE session close after the signal session.",
    "Option premiums are haircutted Black-Scholes estimates from modelled IV, not real quotes.",
    "No dividends or early assignment are modelled.",
    "Leveraged partner bars exist only from each fund's listing date (never fabricated).",
    "Modelled IV smile is flat; a linear OTM put skew is tried only as a sensitivity run.",
    "Point-in-time market capitalisation is not replayed (fixed mega-cap list).",
]


def round_floats(obj: Any, digits: int = FLOAT_DIGITS) -> Any:
    """Recursively round floats; ``+inf`` becomes ``"inf"``, NaN and ``-inf`` become None."""
    if isinstance(obj, bool) or obj is None:
        return obj
    if isinstance(obj, float):
        if obj == math.inf:
            return "inf"
        if not math.isfinite(obj):
            return None
        rounded = round(obj, digits)
        return 0.0 if rounded == 0 else rounded
    if isinstance(obj, dict):
        return {str(k): round_floats(v, digits) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [round_floats(v, digits) for v in obj]
    return obj


def dumps_canonical(obj: Any) -> str:
    """Byte-stable JSON: sorted keys, rounded floats, ASCII escapes, trailing LF."""
    return json.dumps(round_floats(obj), sort_keys=True, indent=1, ensure_ascii=True) + "\n"


def _safe_write(out_dir: Path, name: str, text: str) -> Path:
    """Write UTF-8 LF text to ``out_dir/name``; ``name`` must be a plain file name."""
    if (
        not name
        or name in (".", "..")
        or any(c in name for c in "/\\:")
        or name != Path(name).name
    ):
        raise ValueError(f"refusing to write outside the output directory: {name!r}")
    root = Path(out_dir).resolve()
    target = (root / name).resolve()
    if target.parent != root:
        raise ValueError(f"refusing to write outside the output directory: {name!r}")
    target.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))
    return target


def _git_commit() -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=_REPO,
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _cell(val: Any) -> str:
    if val is None:
        return "n/a"
    if isinstance(val, (list, dict)):
        return json.dumps(round_floats(val), sort_keys=True, separators=(",", ":")).replace("|", "/")
    return str(val).replace("|", "/").replace("\n", " ")


def _fmt_float(val: float | None, digits: int = 4) -> str:
    rounded = round_floats(val, digits)
    if rounded is None:
        return "n/a"
    return rounded if isinstance(rounded, str) else f"{rounded:.{digits}f}"


def _table(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    out += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return out


def _render_verdicts(report: dict) -> list[str]:
    rows = [
        [
            variant, v["verdict"], v["sample_size"], v["positive_edge"], v["beats_mechanical"],
            v["crash_drawdown"], v["trades"], v["symbols"], v["holdout_trades"],
        ]
        for variant in iv.VARIANTS
        for v in (report["verdicts"][variant],)
    ]
    head = [
        "Variant", "Verdict", "1 Sample", "2 Edge", "3 Beats Mechanical", "4 Crash DD",
        "Eval Trades", "Eval Symbols", "Holdout Trades",
    ]
    return [
        "",
        "## Verdicts",
        "",
        "- Income adoption bar on the `full` run. A recommendation for review; nothing is changed by it.",
        f"- 1: evaluation >= {iv.ADOPTION_MIN_EVAL_TRADES} trades on >= {iv.ADOPTION_MIN_EVAL_SYMBOLS} "
        f"symbols and holdout >= {iv.ADOPTION_MIN_HOLDOUT_TRADES} trades. 2: evaluation CI low > 0 and "
        "holdout mean > 0. 3: beats `mechanical` on mean annualised or tail-adjusted return.",
        f"- 4: drawdown > {iv.ADOPTION_MAX_DRAWDOWN} in {' and '.join(iv.ADOPTION_CRASH_WINDOWS)}; "
        "a window the data does not fully cover does not pass.",
        "",
    ] + _table(head, rows)


def _render_crash_windows(crash: dict) -> list[str]:
    rows = [
        [
            run, variant, name, f"{w['sessions']}/{w['sessions_total']}",
            _fmt_float(w["max_drawdown"]), w["trades"], _fmt_float(w["assignment_rate"]),
            _fmt_float(w["worst_return_on_collateral"]), _fmt_float(w["p5_return_on_collateral"]),
        ]
        for run in iv.RUN_NAMES
        for variant in iv.VARIANTS
        for name, _start, _end in iv.CRASH_WINDOWS
        for w in (crash[run][variant][name],)
    ]
    head = [
        "Run", "Variant", "Window", "Sessions Covered", "Max Drawdown", "Trades", "Assign Rate",
        "Worst RoC", "P5 RoC",
    ]
    ranges = ", ".join(f"{name} {start}..{end}" for name, start, end in iv.CRASH_WINDOWS)
    return [
        "",
        "## Crash Windows",
        "",
        f"- Windows: {ranges}.",
        "- Drawdown of the equal-weighted open puts, marked daily on their collateral. "
        "Trade figures cover puts entered in the window.",
        "",
    ] + _table(head, rows)


def _render_sensitivity(sens: dict) -> list[str]:
    lines = ["", "## Sensitivity", ""]
    if sens["skipped"]:
        return lines + ["Skipped (`--skip-sensitivity`)."]
    names = ["baseline"] + sorted(n for n in sens["runs"] if n != "baseline")
    rows = []
    for name in names:
        for variant in iv.VARIANTS:
            v = sens["runs"][name][variant]
            ci = v["ci95"] or (None, None)
            rows.append([
                name, variant, v["trades"], _fmt_float(v["mean_return_on_collateral"]),
                _fmt_float(ci[0]), _fmt_float(ci[1]),
                _fmt_float(v["mechanical_mean_return_on_collateral"]), v["verdict"],
            ])
    head = [
        "Setting", "Variant", "Eval Trades", "Eval Mean RoC", "CI Low", "CI High",
        "Mechanical Mean RoC", "Verdict",
    ]
    return lines + [
        "- One change per run against the baseline (spread 8%, r 0.05, flat smile, shipped config).",
        "",
    ] + _table(head, rows)


def _render_track2(track2: dict) -> list[str]:
    rows = []
    for variant in iv.VARIANTS:
        for group in ("by_symbol", "by_mapped_from"):
            for key, st in sorted(track2["variants"][variant][group].items()):
                ci = st["ci95"] or (None, None)
                rows.append([
                    variant, group, key, st["trades"],
                    _fmt_float(st["mean_return_on_collateral"]),
                    _fmt_float(st["median_return_on_collateral"]),
                    _fmt_float(st["assignment_rate"]),
                    _fmt_float(st["p5_return_on_collateral"]),
                    _fmt_float(st["worst_return_on_collateral"]),
                    _fmt_float(ci[0]), _fmt_float(ci[1]),
                ])
    head = [
        "Variant", "Group", "Key", "Trades", "Mean RoC", "Med RoC", "Assign Rate", "P5 RoC",
        "Worst RoC", "CI Low", "CI High",
    ]
    return [
        "",
        "## Track 2: Post-2022 Live Swap Slice",
        "",
        f"- `full` run trades entered from {track2['start']}. Flag: {track2['flag']}.",
        "",
    ] + _table(head, rows)


def render_report_md(report: dict) -> str:
    """Render deterministic Markdown summary from ``report`` dict."""
    inp = report["inputs"]
    vix = inp["vix"]
    macro = inp["macro"]
    lines = [
        report["header"],
        "",
        "# Income Stage 2A Validation Study",
        "",
        "## Inputs",
        "",
    ]
    kv_rows = [
        ["bar_source", inp["bar_source"]],
        ["bars_file", inp["bars_file"]],
        ["start", inp["start"]],
        ["end", inp["end"]],
        ["skip_sensitivity", inp["skip_sensitivity"]],
        ["git_commit", inp["git_commit"]],
        ["raw_scale_unknown", ", ".join(inp["raw_scale_unknown"]) or "none"],
        ["missing_symbols", ", ".join(inp["missing_symbols"]) or "none"],
        ["vix_file", vix["file"]],
        ["vix_sha256", vix["sha256"]],
        ["vix_range", f"{vix['first_date']}..{vix['last_date']} ({vix['rows']} rows, verified={vix['manifest_verified']})"],
        ["macro_file", macro["file"]],
        ["macro_sha256", macro["sha256"]],
        ["macro_range", f"{macro['first_date']}..{macro['last_date']} ({macro['rows']} rows, verified={macro['manifest_verified']})"],
        ["macro_coverage", f"{macro['coverage_start'] or 'n/a'}..{macro['coverage_end'] or 'n/a'}"],
    ]
    lines += _table(["Field", "Value"], kv_rows)
    lines += ["", "### Symbol Coverage", ""]
    sym_rows = [
        [sym, meta["bars"], meta["first_date"], meta["last_date"], meta["raw_scale_unknown"]]
        for sym, meta in sorted(inp["symbols"].items())
    ]
    lines += _table(["Symbol", "Bars", "First Date", "Last Date", "raw_scale_unknown"], sym_rows)
    lines += ["", "## Synthetic Chains", "", f"- `no_iv_inputs`: {report['no_iv_inputs']}", ""]
    chain_rows = [
        [sym, sc["as_of"], sc["status"], sc["spot"], sc["expiry"], sc["dte"], sc["row_count"]]
        for sym, sc in sorted(report["sample_chains"].items())
    ]
    lines += _table(["Symbol", "As Of", "Status", "Spot", "Expiry", "DTE", "Rows"], chain_rows)
    gr = report["gate_replay"]
    lines += [
        "",
        "## Gate Replay",
        "",
        f"- `daily_lookback_days`: {gr['daily_lookback_days']}",
        f"- `trading_days`: {gr['trading_days']}",
        f"- `signal_sessions`: {gr['signal_sessions']}",
        f"- `partner_not_listed_drops`: {gr['partner_not_listed_drops']}",
        "",
    ]
    gr_rows = [
        [
            run,
            f["sessions"],
            f["gate1_pass_sessions"],
            f["gate1_unsafe_sessions"],
            f["gate2_pass"],
            f["gate2_no_iv"],
            f["gate2_no_bars"],
            f["gate2_partner_not_listed"],
            f["gate3_pass"],
            f["gate4_pass"],
            f["gate5_pass"],
            f["signals"],
            f["no_fill_gate1"],
            f["fill_candidates"],
        ]
        for run in iv.RUN_NAMES
        for f in (gr["runs"][run],)
    ]
    lines += _table(
        [
            "Run", "Sessions", "G1 Pass", "G1 Unsafe", "G2 Pass", "G2 No IV",
            "G2 No Bars", "G2 Partner Unlisted", "G3 Pass", "G4 Pass", "G5 Pass",
            "Signals", "No Fill G1", "Fill Candidates",
        ],
        gr_rows,
    )
    tr = report["trades"]
    lines += [
        "",
        "## Trades",
        "",
        "- `contracts_per_trade`: 1 (collateral = `strike * 100`)",
        "",
    ]
    tr_rows = [
        [
            run,
            variant,
            c["candidates"],
            c["no_fill"],
            c["no_put"],
            c["skipped_overlap"],
            c["incomplete"],
            c["vix_missing"],
            c["completed"],
        ]
        for run in iv.RUN_NAMES
        for variant in iv.VARIANTS
        for c in (tr[run][variant]["counts"],)
    ]
    lines += _table(
        [
            "Run", "Variant", "Candidates", "No Fill", "No Put",
            "Skipped Overlap", "Incomplete", "VIX Missing", "Completed",
        ],
        tr_rows,
    )
    lines += [
        "",
        "## Statistics",
        "",
        "- Splits: evaluation = entry from 2009-01-01 with expiry <= 2024-12-31; purged = entry before "
        "2025-01-01 with expiry on or after it (counted only); holdout = entry 2025-01-01..2026-12-31.",
        "- Returns are net return on collateral as fractions. CI = 95% bootstrap of the mean, "
        "resampling entry months.",
        "- Skipped Overlap is split by the skipped signal's entry date.",
        "",
    ]
    st_rows = []
    for run in iv.RUN_NAMES:
        for variant in iv.VARIANTS:
            for split in ("evaluation", "purged", "holdout"):
                st = report["statistics"][run][variant][split]
                tail = st.get("tail_adjusted_return")
                ci = st.get("ci95") or (None, None)
                st_rows.append(
                    [run, variant, split, st["trades"], st.get("symbols")]
                    + [
                        _fmt_float(st.get(k))
                        for k in (
                            "mean_return_on_collateral",
                            "median_return_on_collateral",
                            "mean_annualized_roc",
                            "assignment_rate",
                            "early_exit_rate",
                            "p5_return_on_collateral",
                            "worst_return_on_collateral",
                        )
                    ]
                    + [
                        tail if tail == "inf" else _fmt_float(tail),
                        _fmt_float(ci[0]),
                        _fmt_float(ci[1]),
                        st.get("skipped_overlap"),
                    ]
                )
    lines += _table(
        [
            "Run", "Variant", "Split", "Trades", "Symbols", "Mean RoC", "Med RoC",
            "Mean Ann RoC", "Assign Rate", "Early Exit Rate", "P5 RoC", "Worst RoC",
            "Tail Adj", "CI Low", "CI High", "Skipped Overlap",
        ],
        st_rows,
    )
    lines += _render_verdicts(report)
    lines += _render_crash_windows(report["crash_windows"])
    lines += _render_sensitivity(report["sensitivity"])
    lines += _render_track2(report["track2"])
    t3 = report["track3"]
    t3_horizons = [str(h) for h in t3["horizons"]]
    lines += [
        "",
        "## Track 3: Underlying Entry Study",
        "",
        f"- `base_symbols` ({len(t3['base_symbols'])}): {', '.join(t3['base_symbols'])}",
        f"- `horizons`: {', '.join(t3_horizons)}",
        f"- `atr_period`: {t3['atr_period']}",
        f"- `excursion_sign`: {t3['excursion_sign']}",
        f"- `evaluation`: {t3['eval_start']}..{t3['eval_end']} (entries with `t + h <= {t3['eval_end']}`)",
        f"- `holdout`: {t3['holdout_start']}..{t3['holdout_end']}",
        "",
        "### Pooled Forward Outcomes",
        "",
    ]
    t3_outcome_head = [
        "Split", "Horizon", "Cohort", "Count", "Mean Fwd %", "Med Fwd %",
        "Mean Fwd ATR", "Med Fwd ATR", "Mean MFE %", "Mean MAE %",
        "Mean MFE ATR", "Mean MAE ATR", "Missing", "Purged",
    ]
    pooled = t3["pooled"]
    t3_pooled_rows = [
        [
            split,
            h_str,
            cohort,
            st["count"],
            _fmt_float(st["mean_fwd_ret_pct"]),
            _fmt_float(st["median_fwd_ret_pct"]),
            _fmt_float(st["mean_fwd_ret_atr"]),
            _fmt_float(st["median_fwd_ret_atr"]),
            _fmt_float(st["mean_mfe_pct"]),
            _fmt_float(st["mean_mae_pct"]),
            _fmt_float(st["mean_mfe_atr"]),
            _fmt_float(st["mean_mae_atr"]),
            pooled["missing_horizon_counts"][h_str],
            pooled["purged_counts"][h_str],
        ]
        for split in ("evaluation", "holdout")
        for h_str in t3_horizons
        for cohort in ("signal", "all")
        for st in (pooled["splits"][split][h_str][cohort],)
    ]
    lines += _table(t3_outcome_head, t3_pooled_rows)
    lines += ["", "### Per-Symbol Coverage and Data Gaps", ""]
    t3_cov_rows = [
        [
            sym,
            ps["in_bars"],
            ps["sessions"],
            ps["signal_sessions"],
            ps["warmup_skipped"],
            ps["gate_no_data_counts"]["gate3_no_data"],
            ps["gate_no_data_counts"]["gate4_no_data"],
            ps["gate_no_data_counts"]["gate5_no_data"],
            "/".join(str(ps["missing_horizon_counts"][h_str]) for h_str in t3_horizons),
            "/".join(str(ps["purged_counts"][h_str]) for h_str in t3_horizons),
        ]
        for sym in t3["base_symbols"]
        for ps in (t3["per_symbol"][sym],)
    ]
    h_label = "/".join(t3_horizons)
    lines += _table(
        [
            "Symbol", "In Bars", "Sessions", "Signals", "Warmup Skipped",
            "G3 No Data", "G4 No Data", "G5 No Data",
            f"Missing ({h_label})", f"Purged ({h_label})",
        ],
        t3_cov_rows,
    )
    loaded_syms = [sym for sym in t3["base_symbols"] if t3["per_symbol"][sym]["in_bars"]]
    if loaded_syms:
        lines += ["", "### Per-Symbol Forward Outcomes", ""]
        t3_sym_rows = [
            [
                sym,
                split,
                h_str,
                cohort,
                st["count"],
                _fmt_float(st["mean_fwd_ret_pct"]),
                _fmt_float(st["median_fwd_ret_pct"]),
                _fmt_float(st["mean_fwd_ret_atr"]),
                _fmt_float(st["median_fwd_ret_atr"]),
                _fmt_float(st["mean_mfe_pct"]),
                _fmt_float(st["mean_mae_pct"]),
                _fmt_float(st["mean_mfe_atr"]),
                _fmt_float(st["mean_mae_atr"]),
                ps["missing_horizon_counts"][h_str],
                ps["purged_counts"][h_str],
            ]
            for sym in loaded_syms
            for ps in (t3["per_symbol"][sym],)
            for split in ("evaluation", "holdout")
            for h_str in t3_horizons
            for cohort in ("signal", "all")
            for st in (ps["splits"][split][h_str][cohort],)
        ]
        lines += _table(["Symbol"] + t3_outcome_head, t3_sym_rows)
    lines += ["", "## Limits", ""]
    lines += [f"{idx}. {item}" for idx, item in enumerate(report["limits"], start=1)]
    return "\n".join(lines) + "\n"


def _build_report(
    *,
    cfg: dict,
    source: str,
    bar_source: str,
    bars_file: str | None,
    start: str,
    end: str,
    requested_symbols: Sequence[str],
    gate_symbols: Sequence[str] | None = None,
    bars_by_symbol: dict[str, ivd.SymbolBars],
    vix: ivd.VixSeries,
    macro: ivd.MacroEventsData,
    skip_sensitivity: bool,
) -> dict:
    if source == "fixture":
        header = HEADER_FIXTURE
    elif source == "real":
        header = HEADER_REAL
    else:
        raise ValueError(f"invalid source {source!r}")

    symbols_meta = {
        sym: {
            "bars": len(sb),
            "first_date": sb.first_date,
            "last_date": sb.last_date,
            "raw_scale_unknown": sb.raw_scale_unknown,
        }
        for sym, sb in sorted(bars_by_symbol.items())
    }
    raw_scale_unknown = sorted(sym for sym, sb in bars_by_symbol.items() if sb.raw_scale_unknown)
    missing_symbols = sorted(sym for sym in requested_symbols if sym not in bars_by_symbol)
    chain_summary = iv.summarize_chains_for_report(cfg, bars_by_symbol, vix, start=start, end=end)
    replay = iv.replay_gates(
        cfg,
        bars_by_symbol,
        vix,
        macro.events,
        start=start,
        end=end,
        symbols=gate_symbols,
        macro_valid_through=macro.coverage_end or macro.last_date,
    )
    trade_result = iv.simulate_trades(cfg, replay, bars_by_symbol, vix)
    # Crash windows count as covered only where the benchmark has bars.
    spy = bars_by_symbol.get("SPY")
    data_first = None if spy is None or spy.first_date is None else max(start, spy.first_date)
    data_last = None if spy is None or spy.last_date is None else min(end, spy.last_date)
    sensitivity_runs = {} if skip_sensitivity else iv.run_sensitivity(
        cfg,
        bars_by_symbol,
        vix,
        macro.events,
        trade_result,
        start=start,
        end=end,
        symbols=gate_symbols,
        macro_valid_through=macro.coverage_end or macro.last_date,
        data_first=data_first,
        data_last=data_last,
    )
    track3_result = iv.run_underlying_entry_study(
        cfg,
        bars_by_symbol,
        vix,
        macro.events,
        start=start,
        end=end,
        gate1_by_date=replay.gate1_by_date,
        macro_valid_through=macro.coverage_end or macro.last_date,
    )
    return {
        "header": header,
        "source": source,
        "inputs": {
            "bar_source": bar_source,
            "bars_file": bars_file,
            "start": start,
            "end": end,
            "requested_symbols": list(requested_symbols),
            "missing_symbols": missing_symbols,
            "raw_scale_unknown": raw_scale_unknown,
            "symbols": symbols_meta,
            "vix": {
                "file": vix.filename,
                "sha256": vix.sha256,
                "first_date": vix.first_date,
                "last_date": vix.last_date,
                "rows": vix.rows,
                "manifest_verified": vix.manifest_verified,
            },
            "macro": {
                "file": macro.filename,
                "sha256": macro.sha256,
                "first_date": macro.first_date,
                "last_date": macro.last_date,
                "coverage_start": macro.coverage_start,
                "coverage_end": macro.coverage_end,
                "rows": macro.rows,
                "manifest_verified": macro.manifest_verified,
            },
            "git_commit": _git_commit(),
            "skip_sensitivity": bool(skip_sensitivity),
        },
        "no_iv_inputs": chain_summary["no_iv_inputs"],
        "sample_chains": chain_summary["sample_chains"],
        "gate_replay": iv.gate_replay_summary(replay),
        "trades": iv.trades_summary_for_report(trade_result),
        "statistics": iv.statistics_for_report(trade_result),
        "crash_windows": iv.crash_windows_for_report(
            trade_result, data_first=data_first, data_last=data_last
        ),
        "sensitivity": {"skipped": bool(skip_sensitivity), "runs": sensitivity_runs},
        "verdicts": iv.verdicts_for_report(
            trade_result, data_first=data_first, data_last=data_last
        ),
        "track2": iv.track2_for_report(trade_result),
        "track3": iv.track3_summary_for_report(track3_result),
        "limits": list(STUDY_LIMITS),
    }


def _infer_fixture_end(raw: dict[str, list[dict]], requested_symbols: Sequence[str], start: str) -> str:
    allowed = set(requested_symbols)
    latest: str | None = None
    for sym, rows in raw.items():
        if sym not in allowed:
            continue
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError(f"{sym}: bar row must be a mapping")
            d = ivd._extract_bar_date(row, sym)
            if latest is None or d > latest:
                latest = d
    if latest is None:
        raise ValueError("fixture bars contain no rows for requested symbols")
    if latest < start:
        raise ValueError(f"fixture bars end at {latest}, before requested start {start}")
    return latest


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src_group = ap.add_mutually_exclusive_group()
    src_group.add_argument("--bars-json", type=Path, help="fixture bars JSON (no database access)")
    src_group.add_argument("--dsn", help="Postgres DSN (falls back to DATABASE_URL env var)")
    ap.add_argument("--vix-dir", type=Path, default=ivd.DEFAULT_VIX_DIR)
    ap.add_argument("--macro-dir", type=Path, default=ivd.DEFAULT_MACRO_DIR)
    ap.add_argument("--macro-csv", type=Path, help="fixture macro CSV (fixture runs only)")
    ap.add_argument("--start", default=ivd.DEFAULT_START, help="start date YYYY-MM-DD")
    ap.add_argument("--end", help="end date YYYY-MM-DD")
    ap.add_argument("--symbols", nargs="+", help="symbol override (SPY and QQQ are always kept)")
    ap.add_argument("--skip-sensitivity", action="store_true", help="skip sensitivity runs")
    ap.add_argument("--out", type=Path, help="directory for report.json and report.md (required)")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    ap = _build_parser()
    args = ap.parse_args(argv)

    if args.out is None:
        print("error: --out DIR is required", file=sys.stderr)
        return 2
    if args.out.exists() and not args.out.is_dir():
        print("error: --out must be a directory, not a file", file=sys.stderr)
        return 2

    is_fixture_bars = args.bars_json is not None
    dsn: str | None = None
    if not is_fixture_bars:
        dsn = args.dsn if args.dsn is not None else os.environ.get("DATABASE_URL")
        if not dsn:
            print("error: pass --bars-json, --dsn, or set DATABASE_URL", file=sys.stderr)
            return 2
        if args.macro_csv is not None:
            print("error: --macro-csv is only allowed with --bars-json", file=sys.stderr)
            return 2

    try:
        start = ivd.parse_strict_iso_date(args.start, field_name="start")
        end = ivd.parse_strict_iso_date(args.end, field_name="end") if args.end else None
        if end is not None and start > end:
            raise ValueError(f"start ({start}) is after end ({end})")

        cfg = income_config.load_income_rules()
        requested_symbols = ivd.study_universe_symbols(cfg, args.symbols)

        vix = ivd.load_vix(args.vix_dir, verify=True)
        if args.macro_csv is not None:
            macro = ivd.load_macro_events_csv(args.macro_csv)
        else:
            macro = ivd.load_macro_events(args.macro_dir, verify=True)

        if not is_fixture_bars:
            if end is None:
                end = dt.datetime.now(MARKET_TZ).date().isoformat()
                if start > end:
                    raise ValueError(f"start ({start}) is after end ({end})")
            cov_problems = ivd.check_macro_coverage(macro, start, end)
            if cov_problems:
                raise ValueError("macro coverage check failed: " + "; ".join(cov_problems))
    except (OSError, ValueError, income_config.IncomeConfigError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    load_start = (
        dt.date.fromisoformat(start) - dt.timedelta(days=iv.daily_lookback_days(cfg))
    ).isoformat()

    if is_fixture_bars:
        try:
            raw = ivd.load_bars_json(args.bars_json)
            if end is None:
                end = _infer_fixture_end(raw, requested_symbols, start)
            bars_by_symbol = ivd.build_symbol_bars_map(
                raw, symbols=requested_symbols, start=load_start, end=end
            )
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        source = "fixture"
        bar_source = "bars_json"
        bars_file: str | None = args.bars_json.name
    else:
        assert dsn is not None and end is not None
        try:
            raw = ivd.read_bars_db(dsn, requested_symbols, start=load_start, end=end)
        except Exception as exc:
            print(f"error: database read failed ({type(exc).__name__})", file=sys.stderr)
            return 2
        try:
            bars_by_symbol = ivd.build_symbol_bars_map(
                raw, symbols=requested_symbols, start=load_start, end=end
            )
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        source = "fixture" if args.macro_csv is not None else "real"
        bar_source = "postgres"
        bars_file = None

    if args.symbols is None:
        gate_symbols: list[str] | None = None
    else:
        allowed_universe = set(income_universe.select_universe(cfg)) | {
            s.strip().upper() for s in (cfg.get("leveraged_mapping") or {}).values()
            if isinstance(s, str) and s.strip()
        }
        gate_symbols = [s for s in requested_symbols if s.strip().upper() in allowed_universe]

    report = _build_report(
        cfg=cfg,
        source=source,
        bar_source=bar_source,
        bars_file=bars_file,
        start=start,
        end=end,
        requested_symbols=requested_symbols,
        gate_symbols=gate_symbols,
        bars_by_symbol=bars_by_symbol,
        vix=vix,
        macro=macro,
        skip_sensitivity=args.skip_sensitivity,
    )
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, text in (
        ("report.json", dumps_canonical(report)),
        ("report.md", render_report_md(report)),
    ):
        written = _safe_write(out_dir, name, text)
        print(f"wrote {written.name}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
