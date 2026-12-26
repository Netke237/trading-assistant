"""INCOME-STAGE2-STUDY T1 (#1145): read-only input loaders and validation helpers.

Loads daily OHLCV bars (read-only Postgres or fixture JSON), CBOE VIX history CSV with
MANIFEST.json sha256 verification, and macro-event CSV (FOMC, CPI, JOBS) with MANIFEST.json
verification and coverage checks.

Two price scales are stored per bar row:
  * ``raw_open`` / ``raw_high`` / ``raw_low`` / ``raw_close``: stored unadjusted OHLC.
  * ``open`` / ``high`` / ``low`` / ``close`` and ``candles`` (keyed by ``"time"``):
    adjusted OHLC (``stored * adj_factor`` on all four OHLC fields).
  * ``adj_factor`` of ``None`` defaults to ``1.0``; symbols where every row has
    ``adj_factor == 1.0`` (including ``None``) are flagged ``raw_scale_unknown = True``.

Shared macro MANIFEST.json schema (contract with T7 #1146):
{
  "files": {
    "macro_events.csv": {
      "sha256": "<64-char lowercase hex sha256 of LF-normalised macro_events.csv>",
      "first_date": "YYYY-MM-DD",
      "last_date": "YYYY-MM-DD",
      "coverage_start": "YYYY-MM-DD",
      "coverage_end": "YYYY-MM-DD",
      "rows": <int>,
      "counts_by_year": {
        "2009": {"CPI": 12, "FOMC": 8, "JOBS": 12}
      },
      "source_urls": ["https://www.federalreserve.gov/...", "https://www.bls.gov/..."],
      "retrieved": "YYYY-MM-DD"
    }
  },
  "notes": {
    "cancelled_fomc": {"2020": "..."},
    "rescheduled_releases": []
  }
}

``first_date`` / ``last_date`` match the CSV's actual earliest and latest event dates;
``coverage_start`` / ``coverage_end`` record the full calendar span archived (same start year
as ``first_date`` and same end year as ``last_date``, enclosing ``[first_date, last_date]``).

SAFETY: Income code never imports an order, broker, exposure, daily-risk or auto-trade
module (tests/test_income_never_reaches_orders.py). This module never imports app.database
and performs read-only SELECT queries only.
"""
from __future__ import annotations

import asyncio
import bisect
import csv
import datetime as dt
import hashlib
import json
import math
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_REPO = Path(__file__).resolve().parents[3]
DEFAULT_VIX_DIR = _REPO / "docs" / "superpowers" / "measurements" / "options-profiles" / "data"
DEFAULT_MACRO_DIR = _REPO / "docs" / "superpowers" / "measurements" / "income-validation" / "data"
DEFAULT_START = "2009-01-01"

REQUIRED_BENCHMARKS = ("SPY", "QQQ")
MACRO_EVENT_NAMES = ("FOMC", "CPI", "JOBS")
VIX_FILENAME = "VIX.csv"
MACRO_FILENAME = "macro_events.csv"
MANIFEST_FILENAME = "MANIFEST.json"
VIX_MAX_STALE_DAYS = 7

SQL_BARS = (
    "SELECT symbol, date, open, high, low, close, volume, adj_factor "
    "FROM ohlcv_daily WHERE symbol = ANY($1::text[]) AND date >= $2 AND date <= $3 "
    "ORDER BY symbol, date"
)

_STRICT_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_YEAR_RE = re.compile(r"^\d{4}$")
_DSN_DRIVER_RE = re.compile(r"^postgres(?:ql)?\+[A-Za-z0-9_]+://")


# ---------------------------------------------------------------------------
# Small validation and hashing helpers
# ---------------------------------------------------------------------------

def _finite(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def parse_strict_iso_date(val: Any, *, field_name: str = "date") -> str:
    """Validate a strict YYYY-MM-DD date string (or datetime.date, never datetime.datetime)."""
    if isinstance(val, dt.date) and not isinstance(val, dt.datetime):
        return val.isoformat()
    if isinstance(val, str) and _STRICT_ISO_DATE_RE.fullmatch(val):
        try:
            dt.date.fromisoformat(val)
        except ValueError as exc:
            raise ValueError(f"invalid calendar {field_name}: {val!r}") from exc
        return val
    raise ValueError(f"{field_name} must be YYYY-MM-DD (got {val!r})")


def _to_number(val: Any, *, field_name: str) -> float:
    if isinstance(val, bool) or val is None:
        raise ValueError(f"{field_name} must be a finite number (got {val!r})")
    try:
        num = float(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a finite number (got {val!r})") from exc
    if not math.isfinite(num):
        raise ValueError(f"{field_name} must be finite (got {val!r})")
    return num


def _lf_bytes(path: Path) -> bytes:
    """File bytes with CRLF folded to LF so Windows checkouts match POSIX manifests."""
    return path.read_bytes().replace(bytes([13, 10]), bytes([10]))


def sha256_lf(path: Path) -> str:
    """Hex sha256 digest of ``path`` after folding CRLF to LF."""
    return hashlib.sha256(_lf_bytes(path)).hexdigest()


def _is_plain_filename(name: str) -> bool:
    return bool(name) and name not in (".", "..") and not any(c in name for c in "/\\:") and Path(name).name == name


def verify_manifest(data_dir: Path, expected_files: Sequence[str] = ()) -> list[str]:
    """Return problem strings for ``data_dir/MANIFEST.json`` (empty list = valid)."""
    problems: list[str] = []
    root = Path(data_dir).resolve()
    manifest_path = root / MANIFEST_FILENAME
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"manifest unreadable: {type(exc).__name__}"]

    if not isinstance(manifest, dict):
        return ["manifest root must be a JSON object"]
    files = manifest.get("files")
    if not isinstance(files, dict):
        return ["manifest 'files' must be a JSON object"]

    for req in expected_files:
        if req not in files:
            problems.append(f"{req} missing from manifest")

    for fname, meta in sorted(files.items()):
        if not isinstance(fname, str) or not _is_plain_filename(fname):
            problems.append(f"invalid manifest filename {fname!r}")
            continue
        if not isinstance(meta, dict):
            problems.append(f"{fname} manifest entry must be an object")
            continue
        expected_sha = meta.get("sha256")
        if not isinstance(expected_sha, str) or not _SHA256_HEX_RE.fullmatch(expected_sha):
            problems.append(f"{fname} manifest sha256 invalid")
            continue
        target = (root / fname).resolve()
        if target.parent != root or not target.is_file():
            problems.append(f"{fname} missing")
            continue
        if sha256_lf(target) != expected_sha:
            problems.append(f"{fname} sha256 differs")
    return problems


# ---------------------------------------------------------------------------
# Universe selection
# ---------------------------------------------------------------------------

def study_universe_symbols(cfg: dict, override: Sequence[str] | None = None) -> list[str]:
    """Sorted unique symbols to load; ``SPY`` and ``QQQ`` are always included."""
    selected: set[str] = set(REQUIRED_BENCHMARKS)
    if override:
        for sym in override:
            if not isinstance(sym, str) or not sym.strip():
                raise ValueError(f"invalid symbol {sym!r}")
            selected.add(sym.strip())
    else:
        uni = cfg["universe"]
        selected |= {s.strip() for s in uni["mega_caps"]}
        selected |= {s.strip() for s in uni["beginner_etfs"]}
        selected |= {s.strip() for s in cfg["leveraged_mapping"].values()}
    return sorted(selected)


# ---------------------------------------------------------------------------
# Daily bars (raw and adjusted scales)
# ---------------------------------------------------------------------------

@dataclass
class SymbolBars:
    """Sorted daily bars for one symbol on both raw (stored) and adjusted price scales.

    ``open`` / ``high`` / ``low`` / ``close`` and ``candles`` hold adjusted prices
    (``raw * adj_factor``); ``raw_*`` hold the stored unadjusted prices.
    """

    symbol: str
    dates: list[str]
    ords: list[int]
    raw_open: list[float]
    raw_high: list[float]
    raw_low: list[float]
    raw_close: list[float]
    open: list[float]
    high: list[float]
    low: list[float]
    close: list[float]
    volume: list[float]
    adj_factor: list[float]
    raw_scale_unknown: bool
    index: dict[str, int] = field(default_factory=dict)
    candles: list[dict] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.dates)

    @property
    def first_date(self) -> str | None:
        return self.dates[0] if self.dates else None

    @property
    def last_date(self) -> str | None:
        return self.dates[-1] if self.dates else None

    def raw_close_by_date(self, date_iso: str) -> float | None:
        idx = self.index.get(date_iso)
        return None if idx is None else self.raw_close[idx]

    def adj_close_by_date(self, date_iso: str) -> float | None:
        idx = self.index.get(date_iso)
        return None if idx is None else self.close[idx]

    def candles_in_range(self, start_iso: str, end_iso: str) -> list[dict]:
        """Adjusted OHLCV candle dicts (keyed by ``"time"``) within ``[start_iso, end_iso]``."""
        lo = bisect.bisect_left(self.dates, start_iso)
        hi = bisect.bisect_right(self.dates, end_iso)
        return self.candles[lo:hi]


def _extract_bar_date(row: dict, symbol: str) -> str:
    has_date = "date" in row and row["date"] is not None
    has_time = "time" in row and row["time"] is not None
    if not has_date and not has_time:
        raise ValueError(f"{symbol}: bar row missing 'date' or 'time'")
    d_val = parse_strict_iso_date(row["date"], field_name=f"{symbol}.date") if has_date else None
    t_val = parse_strict_iso_date(row["time"], field_name=f"{symbol}.time") if has_time else None
    if d_val is not None and t_val is not None and d_val != t_val:
        raise ValueError(f"{symbol}: bar row 'date' ({d_val}) disagrees with 'time' ({t_val})")
    return d_val if d_val is not None else t_val  # type: ignore[return-value]


def make_symbol_bars(symbol: str, rows: Iterable[dict]) -> SymbolBars:
    """Validate and build sorted two-scale bars for ``symbol`` (no minimum bar count)."""
    clean: dict[str, tuple[float, float, float, float, float, float]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"{symbol}: bar row must be a mapping")
        d = _extract_bar_date(row, symbol)
        if d in clean:
            raise ValueError(f"{symbol}: duplicate bar date {d}")

        raw_factor = row.get("adj_factor")
        factor = 1.0 if raw_factor is None else _to_number(raw_factor, field_name=f"{symbol}[{d}].adj_factor")
        if factor <= 0:
            raise ValueError(f"{symbol}[{d}]: adj_factor must be > 0 (got {factor})")

        ro = _to_number(row.get("open"), field_name=f"{symbol}[{d}].open")
        rh = _to_number(row.get("high"), field_name=f"{symbol}[{d}].high")
        rl = _to_number(row.get("low"), field_name=f"{symbol}[{d}].low")
        rc = _to_number(row.get("close"), field_name=f"{symbol}[{d}].close")
        if not all(x > 0 for x in (ro, rh, rl, rc)):
            raise ValueError(f"{symbol}[{d}]: OHLC prices must be > 0")
        if rh < rl:
            raise ValueError(f"{symbol}[{d}]: high ({rh}) is below low ({rl})")

        raw_vol = row.get("volume")
        vol = 0.0 if raw_vol is None else _to_number(raw_vol, field_name=f"{symbol}[{d}].volume")
        if vol < 0:
            raise ValueError(f"{symbol}[{d}]: volume must be >= 0 (got {vol})")

        clean[d] = (ro, rh, rl, rc, vol, factor)

    dates = sorted(clean)
    raw_open = [clean[d][0] for d in dates]
    raw_high = [clean[d][1] for d in dates]
    raw_low = [clean[d][2] for d in dates]
    raw_close = [clean[d][3] for d in dates]
    volume = [clean[d][4] for d in dates]
    adj_factor = [clean[d][5] for d in dates]
    adj_open = [ro * f for ro, f in zip(raw_open, adj_factor)]
    adj_high = [rh * f for rh, f in zip(raw_high, adj_factor)]
    adj_low = [rl * f for rl, f in zip(raw_low, adj_factor)]
    adj_close = [rc * f for rc, f in zip(raw_close, adj_factor)]
    for i, d in enumerate(dates):
        if not all(_finite(x) and x > 0 for x in (adj_open[i], adj_high[i], adj_low[i], adj_close[i])):
            raise ValueError(f"{symbol}[{d}]: adjusted OHLC prices must be finite and > 0")
        if adj_high[i] < adj_low[i]:
            raise ValueError(f"{symbol}[{d}]: adjusted high is below adjusted low")

    raw_scale_unknown = all(f == 1.0 for f in adj_factor)
    sb = SymbolBars(
        symbol=symbol,
        dates=dates,
        ords=[dt.date.fromisoformat(d).toordinal() for d in dates],
        raw_open=raw_open,
        raw_high=raw_high,
        raw_low=raw_low,
        raw_close=raw_close,
        open=adj_open,
        high=adj_high,
        low=adj_low,
        close=adj_close,
        volume=volume,
        adj_factor=adj_factor,
        raw_scale_unknown=raw_scale_unknown,
    )
    sb.index = {d: i for i, d in enumerate(dates)}
    sb.candles = [
        {
            "time": d,
            "open": sb.open[i],
            "high": sb.high[i],
            "low": sb.low[i],
            "close": sb.close[i],
            "volume": sb.volume[i],
        }
        for i, d in enumerate(dates)
    ]
    return sb


def build_symbol_bars_map(
    raw: dict[str, list[dict]],
    *,
    symbols: Sequence[str] | None = None,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, SymbolBars]:
    """Build ``SymbolBars`` per symbol with optional symbol and date bounds (no min-bar floor)."""
    if start is not None:
        start = parse_strict_iso_date(start, field_name="start")
    if end is not None:
        end = parse_strict_iso_date(end, field_name="end")
    if start is not None and end is not None and start > end:
        raise ValueError(f"start ({start}) is after end ({end})")

    allowed = None if symbols is None else set(symbols)
    out: dict[str, SymbolBars] = {}
    for sym in sorted(raw):
        if allowed is not None and sym not in allowed:
            continue
        rows = raw[sym]
        if start is not None or end is not None:
            filtered = []
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError(f"{sym}: bar row must be a mapping")
                d = _extract_bar_date(row, sym)
                if (start is None or d >= start) and (end is None or d <= end):
                    filtered.append(row)
            rows = filtered
        if rows:
            out[sym] = make_symbol_bars(sym, rows)
    return out


def load_bars_json(path: Path) -> dict[str, list[dict]]:
    """Load fixture bars from ``{symbol: [bars]}`` or ``[{"symbol": s, "bars": [...]}]``."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(doc, dict):
        out: dict[str, list[dict]] = {}
        for key, val in doc.items():
            if not isinstance(val, list):
                raise ValueError(f"bars JSON value for {key!r} must be a list")
            out[str(key)] = list(val)
        return out
    if isinstance(doc, list):
        out = {}
        for idx, item in enumerate(doc):
            if not isinstance(item, dict) or "symbol" not in item or not isinstance(item.get("bars"), list):
                raise ValueError(f"bars JSON entry #{idx} must have 'symbol' and list 'bars'")
            out[str(item["symbol"])] = list(item["bars"])
        return out
    raise ValueError("bars JSON root must be a dict or a list")


def normalise_dsn(dsn: str) -> str:
    """Strip SQLAlchemy driver suffixes so asyncpg accepts the URL. Never logs ``dsn``."""
    return _DSN_DRIVER_RE.sub("postgresql://", dsn)


async def _read_bars_db_async(
    dsn: str,
    symbols: list[str],
    start_date: dt.date,
    end_date: dt.date,
    connect: Callable[..., Any] | None = None,
) -> dict[str, list[dict]]:
    if connect is None:
        import asyncpg

        connect = asyncpg.connect
    conn = await connect(
        normalise_dsn(dsn),
        server_settings={"default_transaction_read_only": "on"},
    )
    try:
        async with conn.transaction(readonly=True):
            rows = await conn.fetch(SQL_BARS, symbols, start_date, end_date)
    finally:
        await conn.close()

    out: dict[str, list[dict]] = {}
    for row in rows:
        out.setdefault(str(row["symbol"]), []).append({
            "date": row["date"].isoformat(),
            "open": None if row["open"] is None else float(row["open"]),
            "high": None if row["high"] is None else float(row["high"]),
            "low": None if row["low"] is None else float(row["low"]),
            "close": None if row["close"] is None else float(row["close"]),
            "volume": None if row["volume"] is None else float(row["volume"]),
            "adj_factor": None if row["adj_factor"] is None else float(row["adj_factor"]),
        })
    return out


def read_bars_db(
    dsn: str,
    symbols: Sequence[str],
    *,
    start: str = DEFAULT_START,
    end: str,
    connect: Callable[..., Any] | None = None,
) -> dict[str, list[dict]]:
    """Strictly read-only SELECT reader with no min-bar floor. ``dsn`` is never logged."""
    start_iso = parse_strict_iso_date(start, field_name="start")
    end_iso = parse_strict_iso_date(end, field_name="end")
    start_d = dt.date.fromisoformat(start_iso)
    end_d = dt.date.fromisoformat(end_iso)
    if start_d > end_d:
        raise ValueError(f"start ({start_iso}) is after end ({end_iso})")
    sym_list = sorted({s.strip() for s in symbols if isinstance(s, str) and s.strip()})
    if not sym_list:
        raise ValueError("symbols list must not be empty")
    return asyncio.run(_read_bars_db_async(dsn, sym_list, start_d, end_d, connect))


# ---------------------------------------------------------------------------
# VIX CSV loader
# ---------------------------------------------------------------------------

@dataclass
class VixSeries:
    """CBOE VIX daily closes with non-look-ahead lookups and Stage-1 window dicts."""

    dates: list[str]
    ords: list[int]
    values: list[float]
    sha256: str
    manifest_verified: bool
    filename: str = VIX_FILENAME

    @property
    def rows(self) -> int:
        return len(self.dates)

    @property
    def first_date(self) -> str | None:
        return self.dates[0] if self.dates else None

    @property
    def last_date(self) -> str | None:
        return self.dates[-1] if self.dates else None

    def exact(self, date_iso: str) -> float | None:
        idx = bisect.bisect_left(self.dates, date_iso)
        if idx < len(self.dates) and self.dates[idx] == date_iso:
            return self.values[idx]
        return None

    def asof(self, date_iso: str, max_stale_days: int = VIX_MAX_STALE_DAYS) -> float | None:
        """Latest close on or before ``date_iso``; never returns a future close."""
        target = dt.date.fromisoformat(parse_strict_iso_date(date_iso)).toordinal()
        idx = bisect.bisect_right(self.ords, target) - 1
        if idx < 0 or target - self.ords[idx] > max_stale_days:
            return None
        return self.values[idx]

    def window(self, start_iso: str, end_iso: str) -> list[dict]:
        """Return ``[{"time": "YYYY-MM-DD", "close": float}, ...]`` in ``[start_iso, end_iso]``."""
        lo = bisect.bisect_left(self.dates, start_iso)
        hi = bisect.bisect_right(self.dates, end_iso)
        return [{"time": self.dates[i], "close": self.values[i]} for i in range(lo, hi)]


def parse_vix_csv(text: str, *, sha256: str = "", manifest_verified: bool = False) -> VixSeries:
    """Parse CBOE VIX history CSV (``DATE,OPEN,HIGH,LOW,CLOSE`` with ``MM/DD/YYYY``)."""
    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames or "DATE" not in reader.fieldnames or "CLOSE" not in reader.fieldnames:
        raise ValueError("VIX CSV must include DATE and CLOSE columns")
    pts: dict[str, float] = {}
    for row in reader:
        raw_date = str(row.get("DATE") or "").strip()
        raw_close = str(row.get("CLOSE") or "").strip()
        if not raw_date and not raw_close:
            continue
        try:
            m, d, y = raw_date.split("/")
            iso = dt.date(int(y), int(m), int(d)).isoformat()
            close = float(raw_close)
        except (TypeError, ValueError):
            continue
        if math.isfinite(close) and close > 0:
            pts[iso] = close
    if not pts:
        raise ValueError("VIX CSV contains no valid positive closes")
    dates = sorted(pts)
    return VixSeries(
        dates=dates,
        ords=[dt.date.fromisoformat(d).toordinal() for d in dates],
        values=[pts[d] for d in dates],
        sha256=sha256,
        manifest_verified=manifest_verified,
    )


def load_vix(data_dir: Path = DEFAULT_VIX_DIR, *, verify: bool = True) -> VixSeries:
    """Load ``VIX.csv`` from ``data_dir``, verifying ``MANIFEST.json`` when ``verify`` is True."""
    root = Path(data_dir)
    if verify:
        problems = verify_manifest(root, expected_files=(VIX_FILENAME,))
        if problems:
            raise ValueError("VIX data manifest mismatch: " + "; ".join(problems))
    csv_path = root / VIX_FILENAME
    digest = sha256_lf(csv_path)
    return parse_vix_csv(
        csv_path.read_text(encoding="utf-8"),
        sha256=digest,
        manifest_verified=verify,
    )


# ---------------------------------------------------------------------------
# Macro events CSV loader and manifest contract (section 7)
# ---------------------------------------------------------------------------

@dataclass
class MacroEventsData:
    """Validated scheduled macro events (FOMC, CPI, JOBS) and manifest metadata."""

    events: list[dict[str, str]]
    sha256: str
    manifest_verified: bool
    filename: str
    first_date: str | None
    last_date: str | None
    coverage_start: str | None
    coverage_end: str | None
    counts_by_year: dict[str, dict[str, int]]

    @property
    def rows(self) -> int:
        return len(self.events)


def compute_macro_counts_by_year(events: Sequence[dict[str, str]]) -> dict[str, dict[str, int]]:
    """Per-year event counts keyed by 4-digit year with all three event names present."""
    counts: dict[str, dict[str, int]] = {}
    for ev in events:
        year = ev["date"][:4]
        bucket = counts.setdefault(year, {name: 0 for name in MACRO_EVENT_NAMES})
        bucket[ev["name"]] += 1
    return {yr: {name: counts[yr][name] for name in sorted(MACRO_EVENT_NAMES)} for yr in sorted(counts)}


def parse_macro_events_csv(text: str) -> list[dict[str, str]]:
    """Parse and strictly validate section 7 macro CSV (``name,date``, weekdays, sorted, unique)."""
    lines = text.replace("\r\n", "\n").splitlines()
    if not lines or lines[0] != "name,date":
        raise ValueError("macro CSV header must be exactly 'name,date'")
    events: list[dict[str, str]] = []
    prev_key: tuple[str, str] | None = None
    for line_no, raw in enumerate(lines[1:], start=2):
        if not raw:
            continue
        parts = raw.split(",")
        if len(parts) != 2:
            raise ValueError(f"macro CSV line {line_no}: expected 2 columns, got {len(parts)}")
        name, date_str = parts[0], parts[1]
        if name not in MACRO_EVENT_NAMES:
            raise ValueError(f"macro CSV line {line_no}: invalid event name {name!r}")
        iso = parse_strict_iso_date(date_str, field_name=f"macro CSV line {line_no} date")
        if dt.date.fromisoformat(iso).weekday() >= 5:
            raise ValueError(f"macro CSV line {line_no}: {iso} is not a weekday")
        key = (iso, name)
        if prev_key is not None:
            if key == prev_key:
                raise ValueError(f"macro CSV line {line_no}: duplicate row ({name}, {iso})")
            if key < prev_key:
                raise ValueError(f"macro CSV line {line_no}: rows must be sorted by (date, name)")
        prev_key = key
        events.append({"name": name, "date": iso})
    if not events:
        raise ValueError("macro CSV contains no events")
    return events


def _validate_macro_manifest(
    manifest: dict,
    events: Sequence[dict[str, str]],
    counts: dict[str, dict[str, int]],
) -> tuple[str, str]:
    meta = manifest["files"][MACRO_FILENAME]
    first_date = events[0]["date"]
    last_date = events[-1]["date"]

    if meta.get("first_date") != first_date:
        raise ValueError(f"macro manifest first_date mismatch (expected {first_date}, got {meta.get('first_date')!r})")
    if meta.get("last_date") != last_date:
        raise ValueError(f"macro manifest last_date mismatch (expected {last_date}, got {meta.get('last_date')!r})")

    cov_start = parse_strict_iso_date(meta.get("coverage_start"), field_name="macro manifest coverage_start")
    cov_end = parse_strict_iso_date(meta.get("coverage_end"), field_name="macro manifest coverage_end")
    if cov_start > first_date or cov_end < last_date:
        raise ValueError(
            f"macro manifest coverage [{cov_start}, {cov_end}] does not enclose events [{first_date}, {last_date}]"
        )
    if cov_start[:4] != first_date[:4] or cov_end[:4] != last_date[:4]:
        raise ValueError(
            f"macro manifest coverage years [{cov_start}, {cov_end}] must match event boundary years "
            f"[{first_date[:4]}, {last_date[:4]}]"
        )

    man_rows = meta.get("rows")
    if not isinstance(man_rows, int) or isinstance(man_rows, bool) or man_rows != len(events):
        raise ValueError(f"macro manifest rows mismatch (expected {len(events)}, got {man_rows!r})")

    man_counts = meta.get("counts_by_year")
    if not isinstance(man_counts, dict) or man_counts != counts:
        raise ValueError("macro manifest counts_by_year mismatch")
    for yr in man_counts:
        if not isinstance(yr, str) or not _YEAR_RE.fullmatch(yr):
            raise ValueError(f"macro manifest counts_by_year has invalid year key {yr!r}")

    urls = meta.get("source_urls")
    if (
        not isinstance(urls, list)
        or not urls
        or not all(isinstance(u, str) and (u.startswith("https://") or u.startswith("http://")) for u in urls)
    ):
        raise ValueError("macro manifest source_urls must be a non-empty list of http(s) URLs")

    parse_strict_iso_date(meta.get("retrieved"), field_name="macro manifest retrieved")

    notes = manifest.get("notes")
    if not isinstance(notes, dict):
        raise ValueError("macro manifest notes must be a JSON object")
    if not isinstance(notes.get("cancelled_fomc"), dict):
        raise ValueError("macro manifest notes.cancelled_fomc must be a JSON object")
    if not isinstance(notes.get("rescheduled_releases"), list):
        raise ValueError("macro manifest notes.rescheduled_releases must be a list")

    return cov_start, cov_end


def load_macro_events(data_dir: Path = DEFAULT_MACRO_DIR, *, verify: bool = True) -> MacroEventsData:
    """Load ``macro_events.csv`` from ``data_dir`` with full section 7 manifest validation."""
    root = Path(data_dir)
    if verify:
        problems = verify_manifest(root, expected_files=(MACRO_FILENAME,))
        if problems:
            raise ValueError("macro data manifest mismatch: " + "; ".join(problems))
    csv_path = root / MACRO_FILENAME
    digest = sha256_lf(csv_path)
    events = parse_macro_events_csv(csv_path.read_text(encoding="utf-8"))
    counts = compute_macro_counts_by_year(events)
    cov_start: str | None = None
    cov_end: str | None = None
    if verify:
        manifest = json.loads((root / MANIFEST_FILENAME).read_text(encoding="utf-8"))
        cov_start, cov_end = _validate_macro_manifest(manifest, events, counts)
    return MacroEventsData(
        events=events,
        sha256=digest,
        manifest_verified=verify,
        filename=MACRO_FILENAME,
        first_date=events[0]["date"],
        last_date=events[-1]["date"],
        coverage_start=cov_start,
        coverage_end=cov_end,
        counts_by_year=counts,
    )


def load_macro_events_csv(csv_path: Path) -> MacroEventsData:
    """Load a fixture macro CSV without manifest verification (fixture runs only)."""
    path = Path(csv_path)
    digest = sha256_lf(path)
    events = parse_macro_events_csv(path.read_text(encoding="utf-8"))
    return MacroEventsData(
        events=events,
        sha256=digest,
        manifest_verified=False,
        filename=path.name,
        first_date=events[0]["date"],
        last_date=events[-1]["date"],
        coverage_start=None,
        coverage_end=None,
        counts_by_year=compute_macro_counts_by_year(events),
    )


def check_macro_coverage(macro: MacroEventsData, start: str, end: str) -> list[str]:
    """Return problem strings when ``macro`` does not cover ``[start, end]``."""
    start_iso = parse_strict_iso_date(start, field_name="start")
    end_iso = parse_strict_iso_date(end, field_name="end")
    cov_start = macro.coverage_start if macro.coverage_start is not None else macro.first_date
    cov_end = macro.coverage_end if macro.coverage_end is not None else macro.last_date
    problems: list[str] = []
    if cov_start is None or cov_end is None:
        return ["macro CSV has no coverage dates"]
    if cov_start > start_iso:
        problems.append(f"macro coverage starts {cov_start}, after requested start {start_iso}")
    if cov_end < end_iso:
        problems.append(f"macro coverage ends {cov_end}, before requested end {end_iso}")
    return problems
