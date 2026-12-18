"""Valuation coverage check (ANALYSIS-REDESIGN-P1 T12, #913).

    cd backend
    python -m app.cli.valuation_coverage                 # saved data only
    python -m app.cli.valuation_coverage --fetch         # may call the SEC and the split provider
    python -m app.cli.valuation_coverage --symbols AAPL,MSFT

Runs the same valuation the Analysis page runs (`valuation_section.build_valuation`)
for every symbol in the scan universe and prints how many got a reading, how many
did not, and how many per reason. READ-ONLY: it writes nothing to the database,
creates no table, runs no migration and (without --fetch) writes no cache file.

Without --fetch it reads only what is already saved: the earnings and split caches
on disk and the stored raw prices. A symbol with no saved earnings counts under
"Earnings not in the saved data". A saved split list that is older than the newest
stored price is treated as unknown (a split since then could be missing), never as
"no splits". The SEC company list is not saved on disk, so a symbol with no company
filings (no CIK) can only be told apart with --fetch.
"""
from __future__ import annotations

from dotenv import load_dotenv

load_dotenv()   # same root settings file the backend loads, BEFORE settings are imported

import argparse  # noqa: E402
import asyncio  # noqa: E402
import sys  # noqa: E402
from collections import Counter  # noqa: E402
from contextlib import contextmanager  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402
from datetime import date  # noqa: E402

from app.data import edgar  # noqa: E402
from app.services import valuation_section as vs  # noqa: E402

# (code, label): printed in this order, always, even at zero.
_NAMED = (
    ("no_cik", "No company filings (no CIK)"),
    ("too_few_quarters", "Too few reported quarters"),
    ("losing_money", "Losing money"),
    ("near_zero", "Earnings near zero"),
    ("price_history_not_raw", "Price history not raw"),
    ("split_history_unknown", "Split history unknown"),
    ("split_history_inconsistent", "Split history inconsistent"),
    ("stale_eps", "Earnings report too old"),
    ("no_reading_today", "No reading for today's price"),
)
_NOT_SAVED = "Earnings not in the saved data (or the SEC fetch failed)"


@dataclass
class Coverage:
    total: int = 0
    readings: int = 0
    reasons: dict[str, int] = field(default_factory=dict)


# ------------------------------------------------------------ saved-data readers

def _saved_eps(symbol: str, **_kw):
    doc = edgar._read_json(edgar._cache_path("eps", symbol))
    if doc is not None:
        try:
            return edgar._series_from_json(doc["series"]), None
        except (KeyError, TypeError, ValueError, ArithmeticError):
            pass
    raise LookupError(f"no saved earnings for {symbol}")   # the section reports eps_fetch_failed


def _saved_splits(symbol: str, newest_bar_date: date | None = None, **_kw):
    """The saved split list, or None (unknown) when missing, unreadable or older than the newest bar."""
    from app.services.valuation import Split
    doc = edgar._read_json(edgar._cache_path("splits", symbol))
    if doc is None:
        return None
    at = edgar._fetched_at(doc)
    if at is None or newest_bar_date is None or not newest_bar_date < at.date():
        return None
    try:
        return [Split(date.fromisoformat(d), float(r)) for d, r in doc["splits"]]
    except (KeyError, TypeError, ValueError):
        return None


@contextmanager
def _saved_data_only():
    """The section's two fetch hooks read saved files only, and are put back afterwards."""
    old = vs.get_eps_series, vs.get_splits
    vs.get_eps_series, vs.get_splits = _saved_eps, _saved_splits
    try:
        yield
    finally:
        vs.get_eps_series, vs.get_splits = old


@contextmanager
def _unchanged():
    yield


# ------------------------------------------------------------------- the count

async def collect(symbols: list[str], *, fetch: bool = False) -> Coverage:
    cov = Coverage()
    counts: Counter[str] = Counter()
    with (_unchanged() if fetch else _saved_data_only()):
        for sym in dict.fromkeys(s.strip().upper() for s in symbols if s.strip()):
            out = await vs.build_valuation(sym, is_index=False)
            cov.total += 1
            if out.available:
                cov.readings += 1
            else:
                counts[out.reason or "valuation_failed"] += 1
    cov.reasons = dict(counts)
    return cov


def format_block(cov: Coverage, *, fetch: bool) -> str:
    named = {c for c, _ in _NAMED}
    lines = ["Valuation coverage (" + ("saved data plus fresh fetches" if fetch
                                       else "saved data only, nothing fetched") + ")",
             f"Stocks checked: {cov.total}",
             f"Got a valuation reading: {cov.readings}",
             f"Got no valuation reading: {cov.total - cov.readings}"]
    for code, label in _NAMED:
        lines.append(f"  {label}: {cov.reasons.get(code, 0)}")
    if cov.reasons.get("eps_fetch_failed"):
        lines.append(f"  {_NOT_SAVED}: {cov.reasons['eps_fetch_failed']}")
    for code in sorted(c for c in cov.reasons if c not in named and c != "eps_fetch_failed"):
        lines.append(f"  {code}: {cov.reasons[code]}")
    if not fetch:
        lines.append("Note: without --fetch, a symbol with no saved earnings is counted as "
                     f"'{_NOT_SAVED}', which also hides symbols with no CIK.")
    return "\n".join(lines)


# ------------------------------------------------------------------------ main

def _check_database() -> None:
    from app.cli.mobile_auth import CliError, describe_database, refuse_if_wrong_database
    from app.config import get_settings
    url = get_settings().DATABASE_URL
    print(f"Database: {describe_database(url)}")
    try:
        refuse_if_wrong_database(url)
    except CliError as exc:
        raise SystemExit(f"ERROR: {exc}") from exc


def _scan_universe() -> list[str]:
    from app.services.ingestion_job import STALENESS_REFERENCE, ingestion_universe
    return [s for s in ingestion_universe() if s != STALENESS_REFERENCE]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli.valuation_coverage",
                                     description=__doc__.split("\n\n")[0])
    parser.add_argument("--fetch", action="store_true",
                        help="allow fresh SEC and split-provider fetches (default: saved data only)")
    parser.add_argument("--symbols", help="comma-separated symbols instead of the scan universe")
    args = parser.parse_args(argv)
    _check_database()
    symbols = args.symbols.split(",") if args.symbols else _scan_universe()
    cov = asyncio.run(collect(symbols, fetch=args.fetch))
    print(format_block(cov, fetch=args.fetch))
    return 0


if __name__ == "__main__":
    sys.exit(main())
