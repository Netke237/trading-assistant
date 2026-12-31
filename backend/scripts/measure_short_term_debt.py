"""Compare short-term debt rules with the filers' own debt total (#1116). Offline, read-only.

    python scripts/measure_short_term_debt.py --cache-dir D [--symbols-file F]

`D` is the `--cache-dir` that `measure_fundamentals_gaps.py` filled. No request is made
and no database is opened: a symbol whose CompanyFacts file is not there is counted and
skipped. Symbols default to the nightly EDGAR prefetch universe. Output is markdown.

The truth is `DebtLongtermAndShorttermCombinedAmount`, removed from the input of every
rule. Long-term only and the reader are `edgar`'s own functions on the facts.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from decimal import Decimal
from pathlib import Path
from typing import Sequence

# Ensure backend directory is in sys.path for standalone script execution
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.data import edgar
from app.scoring.fundamentals_scorer import _load_yaml_cfg, _threshold_pair
from scripts.measure_fundamentals_gaps import nightly_symbols, read_symbols

COMBINED_TAG = "DebtLongtermAndShorttermCombinedAmount"
# What the reader adds to the long-term figure; without these it is long-term only.
_SHORT_TERM_TAGS = ("ShortTermBorrowings", "CommercialPaper", "DebtCurrent",
                    "ShortTermBankLoansAndNotesPayable")
_FIRST_YEAR = 2021
_TICKER_URL = "https://www.sec.gov/files/company_tickers.json"


def _cache_file(cache_dir: Path, url: str) -> Path:
    """The name `measure_fundamentals_gaps._sec_requests` gives a URL's file."""
    return cache_dir / re.sub(r"[^A-Za-z0-9._-]+", "_", url.split("://", 1)[-1])


def _cached_facts(cache_dir: Path, cik: str) -> dict | None:
    path = _cache_file(cache_dir, f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _without(facts: dict, tags: tuple[str, ...]) -> dict:
    gaap = edgar._us_gaap(facts)
    return {"facts": {"us-gaap": {k: v for k, v in gaap.items() if k not in tags}}}


def _value(facts: dict, tag: str, end) -> Decimal | None:
    row = edgar._row_at_end(edgar._debt_annual_rows(edgar._us_gaap(facts), tag), end)
    return edgar._to_decimal(row.get("val")) if row is not None else None


def _maturities_inside(facts: dict, end, long_term: Decimal) -> Decimal:
    """Current maturities held by the long-term figure: what it has beyond its
    non-current tag, else (no such tag) the current-maturities tag."""
    noncurrent = [v for tag in ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations")
                  if (v := _value(facts, tag, end)) is not None and v <= long_term]
    if noncurrent:
        return long_term - max(noncurrent)
    for tag in ("LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"):
        if (v := _value(facts, tag, end)) is not None:
            return v
    return Decimal(0)


def _rule_totals(facts: dict, end) -> dict[str, Decimal] | None:
    """Each rule's total at `end`, or None without a long-term figure."""
    facts = _without(facts, (COMBINED_TAG,))
    long_term = edgar._total_debt_at_end(_without(facts, _SHORT_TERM_TAGS), end)
    if long_term is None:
        return None
    borrowings, paper, debt_current = (
        _value(facts, tag, end) or Decimal(0)
        for tag in ("ShortTermBorrowings", "CommercialPaper", "DebtCurrent"))
    inside = _maturities_inside(facts, end, long_term)
    return {
        "Long-term only (today)": long_term,
        "+ ShortTermBorrowings": long_term + borrowings,
        "+ CommercialPaper": long_term + paper,
        "+ larger of the two": long_term + max(borrowings, paper),
        "+ STB minus current maturities": long_term + max(borrowings - inside, Decimal(0)),
        "+ DebtCurrent minus maturities (rejected)":
            long_term + max(debt_current - inside, Decimal(0)),
        "reader": edgar._total_debt_at_end(facts, end),
    }


def _table(samples: list[tuple[dict[str, Decimal], Decimal]]) -> dict:
    """(within 1%, over by >5%, under by >5%) per rule, from (totals, truth) pairs."""
    rules: dict[str, tuple[int, int, int]] = {}
    for name in samples[0][0] if samples else ():
        errors = [totals[name] / truth - 1 for totals, truth in samples]
        rules[name] = (sum(abs(e) <= Decimal("0.01") for e in errors),
                       sum(e > Decimal("0.05") for e in errors),
                       sum(e < Decimal("-0.05") for e in errors))
    return {"n": len(samples), "rules": rules}


def band(debt_to_equity: float | None, equity) -> str | None:
    """The fundamentals scorer's risk label: inclusive at both thresholds, and none
    on negative equity."""
    if debt_to_equity is None or debt_to_equity < 0 or (equity is not None and equity < 0):
        return None
    strong, weak = _threshold_pair(_load_yaml_cfg().get("fundamentals_gate") or {},
                                   "debt_to_equity", 0.5, 2.0, invert=True)
    if debt_to_equity <= strong:
        return "Low"
    return "High" if debt_to_equity >= weak else "Medium"


def _load_company(cache_dir: Path, symbol: str, cik: str):
    """(cik, facts, latest snapshot) as `edgar.get_snapshot` would pick them, from the
    cache; None when the CompanyFacts file is missing."""
    facts = _cached_facts(cache_dir, cik)
    if facts is None:
        return None
    snap = edgar._build_snapshot(symbol, cik, facts)
    old_cik = edgar._load_predecessor_ciks().get(symbol.upper()) if snap is None else None
    if old_cik is not None:
        cik, facts = old_cik, _cached_facts(cache_dir, old_cik)
        if facts is None:
            return None
        snap = edgar._build_snapshot(symbol, cik, facts)
    return cik, facts, snap


def measure(symbols: Sequence[str], cache_dir: Path) -> dict:
    """Error tables and latest-year changes. Raises FileNotFoundError without the
    cached SEC ticker file."""
    ticker_file = _cache_file(cache_dir, _TICKER_URL)
    ciks = {row["ticker"].upper(): str(row["cik_str"]).zfill(10)
            for row in json.loads(ticker_file.read_text(encoding="utf-8")).values()}

    seen: set[str] = set()   # one company can list two symbols
    newest: list = []
    every: list = []
    changed: list[dict] = []
    unmapped: list[str] = []
    not_cached: list[str] = []
    no_snapshot: list[str] = []
    for symbol in symbols:
        cik = ciks.get(symbol.upper()) or ciks.get(symbol.upper().replace(".", "-"))
        if cik is None:
            unmapped.append(symbol)
            continue
        if cik in seen:
            continue
        seen.add(cik)
        company = _load_company(cache_dir, symbol, cik)
        if company is None:
            not_cached.append(symbol)
            continue
        _, facts, snap = company

        samples = []
        rows = edgar._debt_annual_rows(edgar._us_gaap(facts), COMBINED_TAG)   # newest first
        for row in rows:
            end = edgar._iso(row.get("end"))
            truth = edgar._to_decimal(row.get("val"))
            if end.year < _FIRST_YEAR or truth <= 0:
                continue
            totals = _rule_totals(facts, end)
            if totals is not None:
                samples.append((totals, truth))
        every += samples
        newest += samples[:1]

        if snap is None:
            no_snapshot.append(symbol)
            continue
        long_term = edgar._total_debt_at_end(
            _without(facts, _SHORT_TERM_TAGS), snap.fiscal_period_end)
        if snap.total_debt == long_term:
            continue
        before = edgar._safe_div(long_term, snap.stockholders_eq)
        after = snap.debt_to_equity
        changed.append({
            "symbol": symbol, "end": snap.fiscal_period_end,
            "long_term": long_term, "reader": snap.total_debt,
            "de_before": None if before is None else round(before, 4),
            "de_after": None if after is None else round(after, 4),
            "band_before": band(before, snap.stockholders_eq),
            "band_after": band(after, snap.stockholders_eq),
        })

    return {
        "symbols": len(symbols),
        "newest": _table(newest),
        "every": _table(every),
        "changed": sorted(changed, key=lambda c: c["symbol"]),
        "unmapped": unmapped,
        "not_cached": not_cached,
        "no_snapshot": no_snapshot,
    }


def _crosses(change: dict) -> bool:
    bands = (change["band_before"], change["band_after"])
    return None not in bands and bands[0] != bands[1]


def _changes_table(changes: list[dict]) -> list[str]:
    def millions(value: Decimal | None) -> str:
        return "-" if value is None else f"{value / 1_000_000:,.0f}"

    def ratio(value: float | None) -> str:
        return "-" if value is None else f"{value:.2f}"

    lines = ["| symbol | year end | long-term only (M) | reader (M) | D/E before | D/E after | band |",
             "|---|---|---|---|---|---|---|"]
    for c in changes:
        label = f"{c['band_before'] or '-'} -> {c['band_after'] or '-'}"
        lines.append(f"| {c['symbol']} | {c['end']} | {millions(c['long_term'])} | "
                     f"{millions(c['reader'])} | {ratio(c['de_before'])} | "
                     f"{ratio(c['de_after'])} | {label} |")
    return lines


def format_report(report: dict) -> str:
    lines = [f"# Short-term debt rules against {COMBINED_TAG}", ""]
    for key, title in (("newest", "Newest year with the tag, one per filer"),
                       ("every", f"Every fiscal year since {_FIRST_YEAR}")):
        table = report[key]
        lines += [f"## {title} (n={table['n']})", "",
                  "| rule | within 1% | over by >5% | under by >5% |", "|---|---|---|---|"]
        lines += [f"| {name} | {within} | {over} | {under} |"
                  for name, (within, over, under) in table["rules"].items()]
        lines.append("")
    crossings = [c for c in report["changed"] if _crosses(c)]
    for title, changes in (("Latest snapshot year: total differs from long-term only",
                            report["changed"]),
                           ("Of those, debt-to-equity crosses a scoring band", crossings)):
        lines += [f"## {title} ({len(changes)})", "", *_changes_table(changes), ""]
    lines.append(f"Symbols asked for: {report['symbols']}")
    for title, key in (("Not in the SEC ticker file", "unmapped"),
                       ("CompanyFacts not in the cache, skipped", "not_cached"),
                       ("No snapshot", "no_snapshot")):
        names = report[key]
        lines.append(f"{title} ({len(names)}): {' '.join(names)}".rstrip())
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare short-term debt rules on cached SEC data. Offline, read-only.")
    parser.add_argument("--cache-dir", type=Path, required=True,
                        help="CompanyFacts cache of measure_fundamentals_gaps.py.")
    parser.add_argument("--symbols-file", type=Path, default=None,
                        help="Symbols to measure (default: the nightly EDGAR universe).")
    args = parser.parse_args(argv)
    symbols = read_symbols(args.symbols_file) if args.symbols_file else nightly_symbols()
    try:
        report = measure(symbols, args.cache_dir)
    except FileNotFoundError as exc:
        print(f"SEC ticker file not in the cache, nothing measured: {exc.filename}",
              file=sys.stderr)
        return 2
    print(format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
