"""SEC EDGAR client — CIK lookup, CompanyFacts fetch, concept mapping, snapshot builder."""
from __future__ import annotations

import json
import logging
import math
import os
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

import requests
import yaml

from app.services.config_health import config_health

_log = logging.getLogger(__name__)
_SEC_HEADERS = {
    "User-Agent": "Bamendjou/1.0 (lenetke@googlemail.com)",
    "Accept-Encoding": "gzip",
}

# Written to the stored row's `source`. The store refetches rows without it, so bump
# it when a reader change must replace what is already stored (String(20)).
READER_VERSION = "sec_edgar:v4"


# ---------------------------------------------------------------------------
# FundamentalsSnapshot dataclass
# ---------------------------------------------------------------------------

@dataclass
class FundamentalsSnapshot:
    symbol: str
    fiscal_period_end: date
    filed_date: Optional[date]
    cik: str
    # Raw fields
    revenue: Optional[Decimal] = None
    net_income: Optional[Decimal] = None
    eps_diluted: Optional[Decimal] = None
    gross_profit: Optional[Decimal] = None
    operating_income: Optional[Decimal] = None
    op_cash_flow: Optional[Decimal] = None
    capex: Optional[Decimal] = None
    total_debt: Optional[Decimal] = None
    stockholders_eq: Optional[Decimal] = None
    current_assets: Optional[Decimal] = None
    current_liab: Optional[Decimal] = None
    shares_diluted: Optional[Decimal] = None
    # Derived (computed from raw)
    revenue_growth_yoy: Optional[float] = None
    eps_growth_yoy: Optional[float] = None
    gross_margin: Optional[float] = None
    operating_margin: Optional[float] = None
    fcf: Optional[Decimal] = None
    debt_to_equity: Optional[float] = None
    current_ratio: Optional[float] = None
    share_growth_yoy: Optional[float] = None
    # Prior-year raw (for growth calculations)
    prev_revenue: Optional[Decimal] = None
    prev_eps_diluted: Optional[Decimal] = None
    prev_shares_diluted: Optional[Decimal] = None
    # SEC industry code, and the metric names that do not apply to that industry.
    # The values above are still computed.
    sic: Optional[int] = None
    not_applicable: frozenset[str] = frozenset()


# ---------------------------------------------------------------------------
# CIK lookup  (TTL-based cache — refreshes weekly, backoff on failure)
# ---------------------------------------------------------------------------

_CIK_MAP: dict[str, str] | None = None
_CIK_MAP_LOADED_AT: float = 0.0
_CIK_MAP_FAILED_AT: float = 0.0
_CIK_LOCK = threading.Lock()
_CIK_REFRESH_SECONDS: float = 7 * 24 * 3600  # one week
_CIK_FAIL_BACKOFF_SECONDS: float = 60.0       # wait 60 s before retrying after failure


def _load_cik_map() -> dict[str, str]:
    """Return {TICKER: zero-padded-CIK-10-chars}.

    Thread-safe: a threading.Lock guards the read-check-write sequence so
    concurrent callers cannot each see a stale map and each dispatch a fetch
    (TOCTOU race on the two separate globals).

    TTL: refreshes weekly on success.  On failure, honours a 60-second backoff
    before retrying — prevents a thundering-herd against a downed SEC endpoint
    when prefetch_universe calls ticker_to_cik() for hundreds of symbols in
    quick succession.  Stale map is returned if available; empty dict otherwise.
    """
    global _CIK_MAP, _CIK_MAP_LOADED_AT, _CIK_MAP_FAILED_AT

    with _CIK_LOCK:
        now = time.monotonic()
        # Return cached map if still within TTL
        if _CIK_MAP is not None and (now - _CIK_MAP_LOADED_AT) < _CIK_REFRESH_SECONDS:
            return _CIK_MAP
        # Honour failure backoff — do not hammer a downed endpoint
        if (now - _CIK_MAP_FAILED_AT) < _CIK_FAIL_BACKOFF_SECONDS:
            return _CIK_MAP if _CIK_MAP is not None else {}
        try:
            url = "https://www.sec.gov/files/company_tickers.json"
            resp = requests.get(url, headers=_SEC_HEADERS, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            _CIK_MAP = {
                row["ticker"].upper(): str(row["cik_str"]).zfill(10)
                for row in data.values()
            }
            _CIK_MAP_LOADED_AT = now  # timestamp only updated on success
            return _CIK_MAP
        except Exception as exc:
            _log.warning("CIK map fetch failed: %s", exc)
            _CIK_MAP_FAILED_AT = now  # arm backoff
            return _CIK_MAP if _CIK_MAP is not None else {}


def ticker_to_cik(symbol: str) -> str | None:
    """Return zero-padded 10-char CIK for symbol, or None if unmapped.

    Exact match first; else `.` read as `-`, the SEC ticker file's form (BRK.B -> BRK-B).
    """
    cik_map = _load_cik_map()
    ticker = symbol.upper()
    return cik_map.get(ticker) or cik_map.get(ticker.replace(".", "-"))


# ---------------------------------------------------------------------------
# Concept mapping
# ---------------------------------------------------------------------------

_CONCEPT_MAP: dict[str, list[str]] = {
    "revenue": [
        # Total revenue first: the contract-revenue tags leave out lease, insurance,
        # interest and derivative revenue.
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "RevenuesNetOfInterestExpense",
    ],
    "net_income": ["NetIncomeLoss"],
    "eps_diluted": ["EarningsPerShareDiluted", "EarningsPerShareBasic"],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "op_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment"],
    "stockholders_eq": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "current_assets": ["AssetsCurrent"],
    "current_liab": ["LiabilitiesCurrent"],
    "shares_diluted": [
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        "CommonStockSharesOutstanding",
    ],
    # total_debt intentionally omitted — handled by _total_debt_at_end().
}

# Subtracted from revenue when the filer has no gross profit / operating income line
# (annual snapshot only). Kept out of _CONCEPT_MAP so the quarterly series never reads
# a cost as a profit. `OperatingExpenses` is left out: it can exclude cost of sales.
_COST_OF_REVENUE_TAGS = (
    "CostOfRevenue",
    "CostOfGoodsAndServicesSold",
    "CostOfGoodsSold",
    "CostOfServices",
    "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
)
_TOTAL_COST_TAGS = ("CostsAndExpenses",)

# Tried after the field's _CONCEPT_MAP tags, in the annual snapshot only, never in the
# quarterly series. For some filers this tag is a small part of revenue (LNT), so it may
# only fill a year end that no _CONCEPT_MAP tag covers.
_ANNUAL_ONLY_TAGS = {"revenue": ("RegulatedAndUnregulatedOperatingRevenue",)}


def _us_gaap(facts: object) -> dict:
    if not isinstance(facts, dict):
        return {}
    inner = facts.get("facts")
    if not isinstance(inner, dict):
        return {}
    gaap = inner.get("us-gaap")
    return gaap if isinstance(gaap, dict) else {}


def _row_at_end(rows: list[dict], target_end: date) -> dict | None:
    for r in rows:
        if _iso(r.get("end")) == target_end:
            return r
    return None


def _prev_at_end(rows: list[dict], target_end: date) -> Decimal | None:
    best_row: dict | None = None
    best_dist: int | None = None
    for r in rows:
        end = _iso(r.get("end"))
        if end is None:
            continue
        span = (target_end - end).days
        if 330 <= span <= 400:
            dist = abs(span - 365)
            if best_dist is None or dist < best_dist:
                best_dist = dist
                best_row = r
    return _to_decimal(best_row.get("val")) if best_row is not None else None


def _pick_annual_values(units: list[dict]) -> list[dict]:
    """Return FY annual filings sorted by end date, newest first.

    Keeps only 10-K/10-K/A FY rows with a valid ISO end date and finite numeric
    value. Rows that include a start date must span 330-400 days (drops Q4 and
    other stub durations even when labeled 10-K/FY); instant rows omitting
    start are kept. Deduplicates by normalized ISO end date, keeping the row
    with the latest valid ISO filed date.
    """
    seen: dict[str, dict] = {}
    seen_filed: dict[str, date] = {}
    seen_end: dict[str, date] = {}
    for u in units:
        if not isinstance(u, dict):
            continue
        if u.get("form") not in ("10-K", "10-K/A") or u.get("fp") != "FY":
            continue
        end = _iso(u.get("end"))
        if end is None or _to_decimal(u.get("val")) is None:
            continue
        raw_start = u.get("start")
        if raw_start is not None and raw_start != "":
            start = _iso(raw_start)
            if start is None or not (330 <= (end - start).days <= 400):
                continue
        end_key = end.isoformat()
        filed = _iso(u.get("filed")) or date.min
        if end_key not in seen or filed > seen_filed[end_key]:
            seen[end_key] = u
            seen_filed[end_key] = filed
            seen_end[end_key] = end
    return [
        seen[k]
        for k in sorted(seen.keys(), key=lambda k: seen_end[k], reverse=True)
    ]


def _extract_concept(facts: dict, field: str, target_end: date | None = None) -> list[dict]:
    """Select one winning concept's annual FY rows.

    Concepts are _CONCEPT_MAP[field], then _ANNUAL_ONLY_TAGS[field] (that is their
    priority order). When `target_end` is given, returns the highest-priority
    concept that has a valid FY row at exact `end == target_end` (preventing a
    secondary instant tag with a stray post-FY date from hijacking a primary
    concept).
    When `target_end` is None, returns the single concept with the newest valid
    FY `end` date, breaking ties by priority order.
    """
    gaap = _us_gaap(facts)
    best_rows: list[dict] = []
    best_end: date | None = None
    for concept in (*_CONCEPT_MAP.get(field, []), *_ANNUAL_ONLY_TAGS.get(field, ())):
        entry = gaap.get(concept)
        if not isinstance(entry, dict):
            continue
        units = entry.get("units")
        if not isinstance(units, dict):
            continue
        rows: list[dict] = []
        for unit_key in ("USD", "shares", "USD/shares"):
            vals = units.get(unit_key)
            if isinstance(vals, list):
                picked = _pick_annual_values(vals)
                if picked:
                    rows = picked
                    break
        if not rows:
            continue
        if target_end is not None:
            if _row_at_end(rows, target_end) is not None:
                return rows
            continue
        cand_end = _iso(rows[0].get("end"))
        if cand_end is not None and (best_end is None or cand_end > best_end):
            best_end = cand_end
            best_rows = rows
    return best_rows


# ---------------------------------------------------------------------------
# Quarterly parsing (pure; valuation lines)
# ---------------------------------------------------------------------------

_QUARTER_DAYS = (80, 100)
_YEAR_DAYS = (350, 380)
_PERIODIC_FORMS = ("10-Q", "10-Q/A", "10-K", "10-K/A")
_ANNUAL_FORMS = ("10-K", "10-K/A")

# parse_quarterly_fundamentals key -> _CONCEPT_MAP field
_QUARTERLY_FIELDS = {
    "eps": "eps_diluted",
    "revenue": "revenue",
    "gross_profit": "gross_profit",
    "operating_income": "operating_income",
}


@dataclass(frozen=True)
class PeriodFigure:
    """One reported figure for one period. `first_filed` is the EARLIEST filing
    that reported the period (later filings repeat it as a comparative)."""
    start: date
    end: date
    val: Decimal
    first_filed: date
    tag: str


@dataclass
class ConceptSeries:
    quarters: list[PeriodFigure] = field(default_factory=list)       # Q1-Q3 (no Q4: T2)
    fiscal_years: list[PeriodFigure] = field(default_factory=list)   # reported FY figure

    @property
    def annual_only(self) -> bool:
        return not self.quarters and bool(self.fiscal_years)


def _iso(s) -> date | None:
    try:
        return date.fromisoformat(s) if s else None
    except (TypeError, ValueError):
        return None


def parse_quarterly_concept(facts: dict, field_name: str) -> ConceptSeries:
    """Quarterly and fiscal-year figures for one _CONCEPT_MAP field.

    Period-keyed (start|end) dedupe keeping the EARLIEST filing, because XBRL
    repeats a period as a comparative in later filings and only the first filing
    dates when the number became knowable. Tags are tried in _CONCEPT_MAP order;
    a period already reported under an earlier tag keeps that tag. A missing
    period is simply absent (a gap, never zero). Year-to-date figures (6/9
    months) are neither quarters nor years and are skipped. Q4 is not computed.
    """
    gaap = facts.get("facts", {}).get("us-gaap", {})
    best: dict[str, PeriodFigure] = {}
    for concept in _CONCEPT_MAP.get(field_name, []):
        found: dict[str, PeriodFigure] = {}
        units = gaap.get(concept, {}).get("units", {})
        for unit_key in ("USD", "shares", "USD/shares"):
            for u in units.get(unit_key, []):
                if u.get("form") not in _PERIODIC_FORMS:
                    continue
                start, end, filed = _iso(u.get("start")), _iso(u.get("end")), _iso(u.get("filed"))
                val = _to_decimal(u.get("val"))
                if start is None or end is None or filed is None or val is None:
                    continue
                key = f"{start}|{end}"
                cur = found.get(key)
                if cur is None or filed < cur.first_filed:
                    found[key] = PeriodFigure(start, end, val, filed, concept)
        for key, fig in found.items():
            best.setdefault(key, fig)   # an earlier tag keeps the period

    out = ConceptSeries()
    for fig in best.values():
        days = (fig.end - fig.start).days
        if _QUARTER_DAYS[0] <= days <= _QUARTER_DAYS[1]:
            out.quarters.append(fig)
        elif _YEAR_DAYS[0] <= days <= _YEAR_DAYS[1]:
            out.fiscal_years.append(fig)
    out.quarters.sort(key=lambda f: f.end)
    out.fiscal_years.sort(key=lambda f: f.end)
    return out


def parse_quarterly_fundamentals(facts: dict) -> dict[str, ConceptSeries]:
    """EPS (diluted, basic fallback), revenue, gross profit and operating income."""
    return {name: parse_quarterly_concept(facts, f) for name, f in _QUARTERLY_FIELDS.items()}


# ---------------------------------------------------------------------------
# Arithmetic helpers  (defined before _compute_total_debt which calls _to_decimal)
# ---------------------------------------------------------------------------

def _to_decimal(val: float | int | str | None) -> Decimal | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        d = Decimal(str(val))
    except Exception:
        return None
    return d if d.is_finite() else None


def _safe_div(num: Decimal | None, den: Decimal | None) -> float | None:
    if (
        num is None
        or den is None
        or not num.is_finite()
        or not den.is_finite()
        or den == 0
    ):
        return None
    try:
        res = num / den
        if not res.is_finite():
            return None
        f = float(res)
        return f if math.isfinite(f) else None
    except Exception:
        return None


def _yoy_growth(current: Decimal | None, previous: Decimal | None) -> float | None:
    if (
        current is None
        or previous is None
        or not current.is_finite()
        or not previous.is_finite()
        or previous == 0
    ):
        return None
    try:
        res = (current - previous) / abs(previous)
        if not res.is_finite():
            return None
        f = float(res)
        return f if math.isfinite(f) else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# CompanyFacts fetch
# ---------------------------------------------------------------------------

def fetch_company_facts(cik: str, timeout: float = 30) -> dict | None:
    """Fetch CompanyFacts JSON from EDGAR. Returns raw dict or None on error."""
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    try:
        resp = requests.get(url, headers=_SEC_HEADERS, timeout=timeout)
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        _log.warning("CompanyFacts fetch failed for CIK %s: %s", cik, exc)
        return None


# ---------------------------------------------------------------------------
# Industry code (SIC) and the metrics that do not apply to it
# ---------------------------------------------------------------------------

def fetch_company_submissions(cik: str, timeout: float = 30) -> dict | None:
    """Fetch the submissions record from EDGAR. Returns raw dict or None on error."""
    url = f"https://data.sec.gov/submissions/CIK{cik}.json"
    try:
        resp = requests.get(url, headers=_SEC_HEADERS, timeout=timeout)
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        _log.warning("Submissions fetch failed for CIK %s: %s", cik, exc)
        return None


def _sic_of(record: object) -> int | None:
    raw = record.get("sic") if isinstance(record, dict) else None
    if type(raw) is int:
        return raw
    if isinstance(raw, str) and raw.isascii() and raw.isdigit():
        return int(raw)
    return None


def not_applicable_for_sic(sic: int | None) -> frozenset[str]:
    """Metric names that do not apply to industry code `sic`."""
    if sic is None:
        return frozenset()
    # Banks, brokers and insurers; real estate and REITs.
    if 6000 <= sic <= 6599 or sic == 6798:
        return frozenset({"gross_margin", "current_ratio"})
    # Utilities.
    if 4900 <= sic <= 4949 or sic == 4991:
        return frozenset({"gross_margin"})
    return frozenset()


# ---------------------------------------------------------------------------
# Predecessor CIKs
# ---------------------------------------------------------------------------

PREDECESSOR_CIKS_PATH: Path = (
    Path(__file__).resolve().parents[2] / "config" / "edgar_predecessor_ciks.yaml"
)


def parse_predecessor_ciks(doc: object) -> dict[str, str]:
    """symbol -> zero-padded CIK from the parsed file; raises on any fault."""
    out: dict[str, str] = {}
    for symbol, entry in doc.items():
        cik = entry["cik"]
        if not isinstance(cik, str) or not cik.isdigit():
            raise ValueError(f"{symbol}: cik must be a quoted string of digits")
        out[str(symbol).upper()] = cik.zfill(10)
    return out


def _predecessor_ciks_or_no_overrides(doc: object) -> dict[str, str]:
    """What the loader holds for this document: any fault means no overrides."""
    try:
        return parse_predecessor_ciks(doc)
    except Exception:
        return {}


@lru_cache(maxsize=1)
def _load_predecessor_ciks() -> dict[str, str]:
    """symbol -> predecessor CIK. Read once; any fault means no overrides."""
    try:
        return parse_predecessor_ciks(
            yaml.safe_load(PREDECESSOR_CIKS_PATH.read_text(encoding="utf-8")))
    except Exception as exc:
        _log.warning("predecessor CIK file %s unusable, no overrides: %s",
                     PREDECESSOR_CIKS_PATH, exc)
        return {}


# The health poll compares this cache's live value with the file on disk.
config_health.watch(
    file="edgar_predecessor_ciks.yaml",
    loader="edgar._load_predecessor_ciks",
    fn=_load_predecessor_ciks,
    project=_predecessor_ciks_or_no_overrides,
    on_unreadable={},
)


# ---------------------------------------------------------------------------
# Valuation data path: quarterly EPS + split list, each in its own JSON cache file
# ---------------------------------------------------------------------------

VALUATION_CACHE_DIR: Path = Path(__file__).resolve().parents[2] / "data" / "valuation_cache"
EPS_FETCH_TIMEOUT_SECONDS: float = 20.0   # on-demand fetch: fail fast with a reason


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _cache_path(kind: str, symbol: str) -> Path:
    safe = "".join(c for c in symbol.upper() if c.isalnum() or c in "-.")
    return VALUATION_CACHE_DIR / f"{kind}_{safe}.json"


def _write_json_atomic(path: Path, payload: dict) -> None:
    """Write beside the target, then replace: a reader never sees a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> dict | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _fetched_at(doc: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(doc["fetched_at"])
    except (KeyError, TypeError, ValueError):
        return None


def _figure_to_json(f: PeriodFigure) -> dict:
    return {"start": f.start.isoformat(), "end": f.end.isoformat(), "val": str(f.val),
            "first_filed": f.first_filed.isoformat(), "tag": f.tag}


def _figure_from_json(d: dict) -> PeriodFigure:
    return PeriodFigure(date.fromisoformat(d["start"]), date.fromisoformat(d["end"]),
                        Decimal(d["val"]), date.fromisoformat(d["first_filed"]), d["tag"])


def _series_to_json(series: dict[str, ConceptSeries]) -> dict:
    return {name: {"quarters": [_figure_to_json(f) for f in s.quarters],
                   "fiscal_years": [_figure_to_json(f) for f in s.fiscal_years]}
            for name, s in series.items()}


def _series_from_json(doc: dict) -> dict[str, ConceptSeries]:
    return {name: ConceptSeries([_figure_from_json(f) for f in s["quarters"]],
                                [_figure_from_json(f) for f in s["fiscal_years"]])
            for name, s in doc.items()}


def get_eps_series(symbol: str, *, now: datetime | None = None,
                   timeout: float = EPS_FETCH_TIMEOUT_SECONDS
                   ) -> tuple[dict[str, ConceptSeries] | None, str | None]:
    """Quarterly series for one symbol, from the 168 h disk cache or one SEC fetch.

    Returns (series, None) or (None, reason) with reason "no_cik" or
    "eps_fetch_failed" (SEC error or timeout; nothing is cached then).
    """
    from app.services.config_loader import load_valuation_cfg
    now = now or _utcnow()
    ttl = timedelta(hours=float(load_valuation_cfg()["ttl_hours"]))
    path = _cache_path("eps", symbol)
    doc = _read_json(path)
    if doc is not None:
        at = _fetched_at(doc)
        if at is not None and timedelta(0) <= now - at < ttl:
            try:
                return _series_from_json(doc["series"]), None
            except (KeyError, TypeError, ValueError, ArithmeticError):
                pass   # unreadable cache: fall through to a fresh fetch
    cik = ticker_to_cik(symbol)
    if not cik:
        return None, "no_cik"
    facts = fetch_company_facts(cik, timeout=timeout)
    if not facts:
        return None, "eps_fetch_failed"
    series = parse_quarterly_fundamentals(facts)
    _write_json_atomic(path, {"fetched_at": now.isoformat(), "series": _series_to_json(series)})
    return series, None


def _fetch_splits_from_history(symbol: str) -> list[tuple[date, float]] | None:
    """Split list from the `Stock Splits` column of ONE Ticker.history frame.

    None = unknown (raised, empty price frame, or no such column). A non-empty
    frame with no split rows is a genuine [] . Ticker.splits / get_splits() /
    Ticker.actions are never used: each is a separate fetch whose failure yfinance
    hides and returns as empty. The global hide_exceptions is left alone.
    """
    try:
        import yfinance as yf
        frame = yf.Ticker(symbol).history(period="max", actions=True)
    except Exception as exc:
        _log.warning("split history fetch failed for %s: %s", symbol, exc)
        return None
    if frame is None or len(frame) == 0 or "Stock Splits" not in frame.columns:
        return None
    out: list[tuple[date, float]] = []
    for ts, ratio in frame["Stock Splits"].items():
        try:
            r = float(ratio)
        except (TypeError, ValueError):
            return None
        if r != r:           # NaN
            continue
        if r != 0.0:
            out.append((ts.date(), r))
    return out


def get_splits(symbol: str, newest_bar_date: date | None = None, *,
               now: datetime | None = None, force_refresh: bool = False):
    """Split list (list[valuation.Split]) or None for "split history unknown".

    Own cache entry, TTL `split_cache_ttl_days`; always refetched when the newest
    raw price bar date is on or after the date the cached list was fetched (a split
    since then must not be missed). Only a successful fetch is stored.
    `force_refresh` skips the cache read (the live price jumped off the last raw close:
    a split may have gone ex today). A failed forced fetch is None, never the old list.
    """
    from app.services.config_loader import load_valuation_cfg
    from app.services.valuation import Split
    now = now or _utcnow()
    ttl = timedelta(days=float(load_valuation_cfg()["split_cache_ttl_days"]))
    path = _cache_path("splits", symbol)
    doc = None if force_refresh else _read_json(path)
    if doc is not None:
        at = _fetched_at(doc)
        if (at is not None and timedelta(0) <= now - at < ttl
                and (newest_bar_date is None or newest_bar_date < at.date())):
            try:
                return [Split(date.fromisoformat(d), float(r)) for d, r in doc["splits"]]
            except (KeyError, TypeError, ValueError):
                pass
    fetched = _fetch_splits_from_history(symbol)
    if fetched is None:
        return None
    _write_json_atomic(path, {"fetched_at": now.isoformat(),
                              "splits": [[d.isoformat(), r] for d, r in fetched]})
    return [Split(d, r) for d, r in fetched]


def prefetch_valuation_inputs(symbol: str) -> None:
    """Nightly hook: warm both caches so the Analysis page never waits on the SEC."""
    get_eps_series(symbol)
    get_splits(symbol, None)


# ---------------------------------------------------------------------------
# Total-debt aggregator  (long-term debt plus proven short-term debt)
# ---------------------------------------------------------------------------

# (non-current part, current part, aggregate). The lease-inclusive tags include finance
# leases, not operating leases. Short-term borrowings, commercial paper, bank loans
# and `DebtCurrent` are read only by `_short_term_outside`: added blindly, they double
# count for some filers.
_DEBT_FAMILIES = (
    ("LongTermDebtNoncurrent", "LongTermDebtCurrent", "LongTermDebt"),
    (
        "LongTermDebtAndCapitalLeaseObligations",
        "LongTermDebtAndCapitalLeaseObligationsCurrent",
        "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
    ),
)
# The filer's own total, includes short-term: read only when no long-term part is found.
_COMBINED_DEBT_TAG = "DebtLongtermAndShorttermCombinedAmount"
# How closely two tagged amounts must agree: as a share of the total being explained,
# and of the amount that explains it (so a small amount cannot match on the first).
_DEBT_TOLERANCE = Decimal("0.005")
_AMOUNT_TOLERANCE = Decimal("0.1")

def _debt_annual_rows(gaap: dict, concept: str) -> list[dict]:
    entry = gaap.get(concept)
    if not isinstance(entry, dict):
        return []
    units = entry.get("units")
    if not isinstance(units, dict):
        return []
    vals = units.get("USD")
    if not isinstance(vals, list):
        return []
    return _pick_annual_values(vals)


def _less_cost_at_end(
    facts: dict, revenue: Decimal | None, cost_tags: tuple[str, ...], target_end: date
) -> Decimal | None:
    """Revenue minus the first of `cost_tags` with an FY row at exact `target_end`."""
    if revenue is None:
        return None
    gaap = _us_gaap(facts)
    for concept in cost_tags:
        row = _row_at_end(_debt_annual_rows(gaap, concept), target_end)
        if row is not None:
            return revenue - _to_decimal(row.get("val"))
    return None


def _total_debt_at_end(facts: dict, target_end: date) -> Decimal | None:
    """Return total debt matched strictly at `target_end`.

    Long-term figure: a family of `_DEBT_FAMILIES` qualifies with a non-current part
    or an aggregate (a current part alone never does). With an aggregate, its value
    is the larger of the aggregate and its own parts' sum; without one, its
    non-current part plus its own current part, else the other family's. The larger
    qualifying value wins, and `_short_term_outside` is added to it.
    No qualifying family: the combined-debt tag, else None.
    """
    gaap = _us_gaap(facts)

    def _val_at(concept: str) -> Decimal | None:
        row = _row_at_end(_debt_annual_rows(gaap, concept), target_end)
        return _to_decimal(row.get("val")) if row is not None else None

    plain, lease = ([_val_at(tag) for tag in family] for family in _DEBT_FAMILIES)
    long_term: list[Decimal] = []
    for (noncurrent, current, aggregate), other in ((plain, lease), (lease, plain)):
        if aggregate is not None:
            parts = sum(v for v in (noncurrent, current) if v is not None)
            long_term.append(max(aggregate, parts))
        elif noncurrent is not None:
            borrowed = current if current is not None else other[1]
            long_term.append(noncurrent + (borrowed if borrowed is not None else 0))
    if long_term:
        figure = max(long_term)
        return figure + _short_term_outside(figure, plain, lease, _val_at)
    return _val_at(_COMBINED_DEBT_TAG)


def _short_term_outside(
    long_term: Decimal,
    plain: list[Decimal | None],
    lease: list[Decimal | None],
    val_at: Callable[[str], Decimal | None],
) -> Decimal:
    """Short-term debt the filing's own tags show to be outside `long_term`, else 0.

    `plain` and `lease` are [non-current, current, aggregate] values. One tag name
    means different things per filer, so nothing is added without that proof.
    """
    noncurrents = [f[0] for f in (plain, lease) if f[0] is not None]
    currents = [f[1] for f in (plain, lease) if f[1] is not None]
    borrowings = val_at("ShortTermBorrowings")
    debt_current = val_at("DebtCurrent")

    # No current maturities inside the figure: it is a non-current tag, and no
    # non-current + current pair adds up to it.
    if long_term in noncurrents and not any(
        current > 0 and abs(noncurrent + current - long_term) <= long_term * _DEBT_TOLERANCE
        for noncurrent in noncurrents
        for current in currents
    ):
        if borrowings is None:
            amount = debt_current
        elif debt_current is None:
            amount = borrowings
        else:
            amount = min(borrowings, debt_current)
        return max(amount, Decimal(0)) if amount is not None else Decimal(0)

    if debt_current is None:
        return Decimal(0)
    # The current maturities inside the figure.
    maturities = next(
        (current for noncurrent, current, _ in (plain, lease)
         if noncurrent is not None and current is not None
         and noncurrent + current <= long_term),
        None,
    )
    if maturities is None:
        maturities = next((long_term - n for n in noncurrents if n < long_term), None)
    if maturities is None:
        maturities = next(iter(currents), None)
    if maturities is None:
        return Decimal(0)

    # The first short-term amount that, with the maturities, makes up `DebtCurrent`.
    paper = val_at("CommercialPaper")
    bank = val_at("ShortTermBankLoansAndNotesPayable")

    def _sum(a: Decimal | None, b: Decimal | None) -> Decimal | None:
        return a + b if a is not None and b is not None else None

    for amount in (_sum(borrowings, paper), paper, borrowings, _sum(bank, paper), bank):
        if amount is None or amount <= 0:
            continue
        tolerance = min(debt_current * _DEBT_TOLERANCE, amount * _AMOUNT_TOLERANCE)
        if abs(maturities + amount - debt_current) <= tolerance:
            # The figure may already hold part of it (bank loans in an aggregate).
            inside = max((n for n in noncurrents if n <= long_term), default=None)
            if inside is None:
                return amount
            return max(min(amount, inside + debt_current - long_term), Decimal(0))
    return Decimal(0)


def _compute_total_debt(facts: dict, target_end: date | None = None) -> Decimal | None:
    """Return total debt at `target_end` (or newest valid FY end date)."""
    if target_end is not None:
        return _total_debt_at_end(facts, target_end)
    gaap = _us_gaap(facts)
    newest_end: date | None = None
    for concept in (*_DEBT_FAMILIES[0], *_DEBT_FAMILIES[1], _COMBINED_DEBT_TAG):
        rows = _debt_annual_rows(gaap, concept)
        if not rows:
            continue
        cand_end = _iso(rows[0].get("end"))
        if cand_end is not None and (newest_end is None or cand_end > newest_end):
            newest_end = cand_end
    if newest_end is None:
        return None
    return _total_debt_at_end(facts, newest_end)


# ---------------------------------------------------------------------------
# Snapshot builder
# ---------------------------------------------------------------------------

def _build_snapshot(symbol: str, cik: str, facts: dict) -> FundamentalsSnapshot | None:
    """Extract the latest FY snapshot + prior-year values, aligned on period_end."""
    # Newest FY end among every revenue tag and net income (ties: revenue's row), so a
    # revenue tag the company stopped using cannot pin the snapshot to an old year.
    # Equity, then current assets, only when neither has an FY row.
    newest = [rows[0] for f in ("revenue", "net_income") if (rows := _extract_concept(facts, f))]
    for fallback in ("stockholders_eq", "current_assets"):
        if not newest:
            newest = _extract_concept(facts, fallback)[:1]
    anchor_row = max(newest, key=lambda r: _iso(r.get("end")), default=None)
    if anchor_row is None:
        return None
    period_end = _iso(anchor_row.get("end"))
    if period_end is None:
        return None
    filed_date = _iso(anchor_row.get("filed"))

    def get_at_end(field: str) -> tuple[Decimal | None, list[dict]]:
        rows = _extract_concept(facts, field, target_end=period_end)
        row = _row_at_end(rows, period_end)
        return (_to_decimal(row.get("val")) if row is not None else None), rows

    rev, rev_rows = get_at_end("revenue")
    net_income, _ = get_at_end("net_income")
    eps, eps_rows = get_at_end("eps_diluted")
    gross_profit, _ = get_at_end("gross_profit")
    op_income, _ = get_at_end("operating_income")
    if gross_profit is None:
        gross_profit = _less_cost_at_end(facts, rev, _COST_OF_REVENUE_TAGS, period_end)
    if op_income is None:
        op_income = _less_cost_at_end(facts, rev, _TOTAL_COST_TAGS, period_end)
    ocf, _ = get_at_end("op_cash_flow")
    capex, _ = get_at_end("capex")
    total_debt = _total_debt_at_end(facts, period_end)
    eq, _ = get_at_end("stockholders_eq")
    ca, _ = get_at_end("current_assets")
    cl, _ = get_at_end("current_liab")
    shares, shares_rows = get_at_end("shares_diluted")

    prev_rev = _prev_at_end(rev_rows, period_end)
    prev_eps = _prev_at_end(eps_rows, period_end)
    prev_shares = _prev_at_end(shares_rows, period_end)

    # Derived
    fcf = (ocf - capex) if (ocf is not None and capex is not None) else ocf

    return FundamentalsSnapshot(
        symbol=symbol,
        fiscal_period_end=period_end,
        filed_date=filed_date,
        cik=cik,
        revenue=rev,
        net_income=net_income,
        eps_diluted=eps,
        gross_profit=gross_profit,
        operating_income=op_income,
        op_cash_flow=ocf,
        capex=capex,
        total_debt=total_debt,
        stockholders_eq=eq,
        current_assets=ca,
        current_liab=cl,
        shares_diluted=shares,
        prev_revenue=prev_rev,
        prev_eps_diluted=prev_eps,
        prev_shares_diluted=prev_shares,
        revenue_growth_yoy=_yoy_growth(rev, prev_rev),
        eps_growth_yoy=_yoy_growth(eps, prev_eps),
        gross_margin=_safe_div(gross_profit, rev),
        operating_margin=_safe_div(op_income, rev),
        fcf=fcf,
        debt_to_equity=_safe_div(total_debt, eq),
        current_ratio=_safe_div(ca, cl),
        share_growth_yoy=_yoy_growth(shares, prev_shares),
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def get_snapshot(symbol: str) -> FundamentalsSnapshot | None:
    """Full pipeline: ticker→CIK→CompanyFacts→FundamentalsSnapshot, plus industry code.

    When the mapped CIK's record has no fiscal-year anchor, a predecessor CIK from
    `PREDECESSOR_CIKS_PATH` is read instead and carried on the snapshot. A failed
    fetch or build does not fall back.

    Returns None on any failure (unmapped ticker, network error, parse error).
    A failed industry-code fetch only leaves `sic` None.
    """
    cik = ticker_to_cik(symbol)
    if not cik:
        _log.debug("No CIK for %s — fundamentals unavailable", symbol)
        return None
    facts = fetch_company_facts(cik)
    if not facts:
        return None
    try:
        snap = _build_snapshot(symbol, cik, facts)
        if snap is None:
            old_cik = _load_predecessor_ciks().get(symbol.upper())
            if old_cik is None:
                return None
            cik, facts = old_cik, fetch_company_facts(old_cik)
            if not facts:
                return None
            snap = _build_snapshot(symbol, cik, facts)
            if snap is None:
                return None
    except Exception as exc:
        _log.warning("Snapshot build failed for %s: %s", symbol, exc)
        return None
    snap.sic = _sic_of(fetch_company_submissions(cik))
    snap.not_applicable = not_applicable_for_sic(snap.sic)
    return snap
