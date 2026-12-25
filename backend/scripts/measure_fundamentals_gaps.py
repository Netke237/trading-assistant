"""Count what the SEC fundamentals reader cannot fill (#1050). Read-only, no database.

    python scripts/measure_fundamentals_gaps.py [--symbols-file F] [--cache-dir D]
                                                [--json OUT] [--as-of YYYY-MM-DD]

Symbols default to the nightly EDGAR prefetch universe (S&P 500, Nasdaq-100, Dow 30).
`--cache-dir` keeps the raw SEC JSON, so two runs read the same data; without it
nothing is cached. Only `--cache-dir` and `--json` are written.

It asks the reader for no more than `ticker_to_cik` and `get_snapshot`, so the same
file also runs inside an older checkout's `backend/scripts/` (before/after).
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Sequence

# Ensure backend directory is in sys.path for standalone script execution
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.data import edgar
from app.data.universe_presets import expand_universe

METRICS = ("revenue", "gross_margin", "operating_margin", "debt_to_equity",
           "current_ratio", "revenue_growth_yoy")
CLASSES = ("fin", "reit", "util", "other")
_CHECKS = ("quality_empty", "gross_margin_above_1", "fiscal_year_old")
_OLD_MONTHS = 18
_PAUSE_SECONDS = 0.15   # after each SEC request (SEC allows 10 a second)


class TickerFileUnavailable(RuntimeError):
    """Without the SEC ticker file every symbol would be counted as missing."""


def sic_class(sic: int | None) -> str:
    """fin, reit, util or other (also for an unknown code)."""
    if sic is None:
        return "other"
    if 6000 <= sic <= 6499:
        return "fin"
    if 6500 <= sic <= 6599 or sic == 6798:
        return "reit"
    if 4900 <= sic <= 4949 or sic == 4991:
        return "util"
    return "other"


def nightly_symbols() -> list[str]:
    """The symbols `edgar_scheduler` prefetches."""
    return list(dict.fromkeys(
        expand_universe(["SP500"]) + expand_universe(["NDX100"]) + expand_universe(["DOW30"])
    ))


def read_symbols(path: Path) -> list[str]:
    """Symbols split by lines, commas or spaces; `#` starts a comment."""
    out: list[str] = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        out += re.split(r"[\s,]+", line.split("#")[0].upper())
    return list(dict.fromkeys(s for s in out if s))


def _write_atomic(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    os.replace(tmp, path)


@contextmanager
def _sec_requests(cache_dir: Path | None):
    """Route the reader's SEC requests through the disk cache; yields the failed URLs.

    A failed request is never cached, so the next run asks again.
    """
    real = edgar.requests
    failed: list[str] = []

    def get(url, **kwargs):
        cached = None
        if cache_dir is not None:
            cached = cache_dir / re.sub(r"[^A-Za-z0-9._-]+", "_", url.split("://", 1)[-1])
        if cached is not None and cached.is_file():
            payload = json.loads(cached.read_text(encoding="utf-8"))
        else:
            try:
                resp = real.get(url, **kwargs)
                resp.raise_for_status()
                payload = resp.json()
            except Exception:
                failed.append(url)
                raise
            finally:
                time.sleep(_PAUSE_SECONDS)
            if cached is not None:
                _write_atomic(cached, payload)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)

    edgar.requests = SimpleNamespace(get=get)
    try:
        yield failed
    finally:
        edgar.requests = real


def _sic_from_sec(symbol: str, snap) -> int | None:
    """The industry code, also for a reader whose snapshot carries none."""
    sic = getattr(snap, "sic", None)
    if sic is not None:
        return sic
    cik = snap.cik if snap is not None else edgar.ticker_to_cik(symbol)
    if not cik:
        return None
    try:
        resp = edgar.requests.get(f"https://data.sec.gov/submissions/CIK{cik}.json",
                                  headers=edgar._SEC_HEADERS, timeout=30)
        resp.raise_for_status()
        return int(resp.json()["sic"])
    except Exception:
        return None


def _months_before(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def measure(symbols: Sequence[str], *, cache_dir: Path | None = None,
            today: date | None = None) -> dict:
    """Build one snapshot per symbol and count the gaps per metric and SIC class."""
    today = today or date.today()
    cutoff = _months_before(today, _OLD_MONTHS)

    def zero() -> dict[str, int]:
        return dict.fromkeys(("total", *CLASSES), 0)

    def count(row: dict[str, int], cls: str) -> None:
        row["total"] += 1
        row[cls] += 1

    per_class = zero()
    missing = {m: zero() for m in METRICS}
    checks = {c: zero() for c in _CHECKS}
    hits: dict[str, list[str]] = {c: [] for c in _CHECKS}
    no_snapshot: list[str] = []
    sic_unknown: list[str] = []

    with _sec_requests(cache_dir) as failed:
        if not edgar._load_cik_map():
            raise TickerFileUnavailable("SEC ticker file unavailable, nothing measured")
        for n, symbol in enumerate(symbols, 1):
            snap = edgar.get_snapshot(symbol)
            sic = _sic_from_sec(symbol, snap)
            cls = sic_class(sic)
            count(per_class, cls)
            if sic is None:
                sic_unknown.append(symbol)
            if snap is None:
                no_snapshot.append(symbol)
            for metric in METRICS:
                if getattr(snap, metric, None) is None:
                    count(missing[metric], cls)
            margin = getattr(snap, "gross_margin", None)
            found = {
                "quality_empty": margin is None
                and getattr(snap, "operating_margin", None) is None,
                "gross_margin_above_1": margin is not None and margin > 1.0,
                "fiscal_year_old": snap is not None and snap.fiscal_period_end < cutoff,
            }
            for check, hit in found.items():
                if hit:
                    count(checks[check], cls)
                    hits[check].append(symbol)
            if n % 50 == 0:
                print(f"{n}/{len(symbols)}", file=sys.stderr)

    return {
        "as_of": today.isoformat(),
        "symbols": per_class,
        "missing": missing,
        **checks,
        **{f"{check}_symbols": names for check, names in hits.items()},
        "no_snapshot": no_snapshot,
        "sic_unknown": sic_unknown,
        "failed_requests": len(failed),
    }


def format_report(report: dict) -> str:
    def line(name: str, row: dict[str, int]) -> str:
        return f"{name:<22}" + "".join(f"{row[k]:>7}" for k in ("total", *CLASSES))

    lines = [
        f"Fundamentals gaps as of {report['as_of']}",
        f"{'':<22}" + "".join(f"{k:>7}" for k in ("total", *CLASSES)),
        line("symbols", report["symbols"]),
        "missing:",
        *(line(f"  {m}", report["missing"][m]) for m in METRICS),
        *(line(c, report[c]) for c in _CHECKS),
        "",
        f"(quality_empty: both margins missing. fiscal_year_old: ended over {_OLD_MONTHS} months ago.)",
    ]
    for title, key in (("no snapshot", "no_snapshot"), ("SIC unknown (in other)", "sic_unknown"),
                       ("gross margin above 1.0", "gross_margin_above_1_symbols"),
                       ("old fiscal year", "fiscal_year_old_symbols")):
        names = report[key]
        lines.append(f"{title} ({len(names)}): {' '.join(names)}".rstrip())
    if report["failed_requests"]:
        lines.append(f"WARNING: {report['failed_requests']} SEC requests failed; "
                     "their symbols may be counted as missing.")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Count what the SEC fundamentals reader cannot fill. No database.")
    parser.add_argument("--symbols-file", type=Path, default=None,
                        help="Symbols to measure (default: the nightly EDGAR universe).")
    parser.add_argument("--cache-dir", type=Path, default=None,
                        help="Keep and reuse the raw SEC JSON here.")
    parser.add_argument("--json", type=Path, default=None, help="Also write the counts here.")
    parser.add_argument("--as-of", type=date.fromisoformat, default=None,
                        help="Date the fiscal-year age is measured from (default: today).")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    symbols = read_symbols(args.symbols_file) if args.symbols_file else nightly_symbols()
    try:
        report = measure(symbols, cache_dir=args.cache_dir, today=args.as_of)
    except TickerFileUnavailable as exc:
        print(exc, file=sys.stderr)
        return 2
    print(format_report(report))
    if args.json is not None:
        _write_atomic(args.json, report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
