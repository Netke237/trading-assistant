"""Membership refresh of the S&P 500, Nasdaq-100 and Dow 30 lists from Wikipedia.

INDEX-LISTS-AUTO-UPDATE plan 3.2 (what is fetched and how sectors resolve) and 3.3 (the safety
rules). Reads and writes the lists only through ``app.data.index_lists``.

Modes of :func:`refresh`:

* ``scheduled``: the nightly run. Writes a membership change only on the second sighting of the
  WHOLE identical member set (candidate in ``state.json``, at least 12 h apart). The only mode
  that reads or replaces the candidate, apart from ``apply`` which clears it.
* ``manual`` ("Run now", command line): same limits, no second sighting. ``skip_limit=True`` (the
  command line's ``--force``) also skips the change limit.
* ``preview``: fetches and reports adds/removes, writes nothing (no list, no state, no yfinance).
  The parsed pages come back in ``ListOutcome.fetched`` so an Apply can use them.
* ``apply``: writes the pages given in ``fetched=`` (a previewed membership). Change limit and
  second sighting skipped; rules 1, 4 and 5 kept; a write clears that list's candidate.

Each list is all-or-nothing and independent: a rejected or held list leaves the old list in force
and does not stop the others. This module takes NO lock and starts no scheduler: the pipeline
(T3) holds the writer lock around :func:`refresh`.

Sector resolution for a symbol (first hit wins): the S&P page (also for Nasdaq/Dow members that
are in it), the sector already stored on the row, a known sector stored in any other list, a
known sector in ``retired.csv``, ``sector_overrides.csv``, then yfinance. yfinance is therefore
asked only for symbols that have no known sector anywhere, and a source that gives nothing never
replaces a known sector, industry or name. ``Unknown`` is written only for a symbol that never
had a sector.
"""
from __future__ import annotations

import csv
import json
import logging
import re
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

import httpx
from bs4 import BeautifulSoup

from app.data import index_lists, sector_map
from app.data.sector_names import NORMALIZE

logger = logging.getLogger(__name__)

PAGE_URLS: dict[str, str] = {
    "sp500": "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
    "ndx100": "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies",
    "dow30": "https://en.wikipedia.org/wiki/List_of_Dow_Jones_Industrial_Average_companies",
}

# Same public identifier scripts/fill_sectors.py sends; overridable under index_lists.user_agent.
DEFAULT_USER_AGENT = "bamendjou-trading-assistant/1.0 (https://github.com/Netke237/trading-assistant)"
SETTINGS_YAML = Path(__file__).resolve().parents[2] / "config" / "settings.yaml"

# Plan 3.3 rule 1: exact row counts of a fetched page (inclusive).
ROW_RANGES: dict[str, tuple[int, int]] = {"sp500": (495, 510), "ndx100": (98, 105), "dow30": (30, 30)}
# Plan 3.3 rule 2: adds + removes allowed per run.
CHANGE_LIMITS: dict[str, int] = {"sp500": 20, "ndx100": 12, "dow30": 4}
SIGHTING_GAP = timedelta(hours=12)
KEEP_BACKUPS = 14
BACKUP_GLOB = "{name}.csv.*.membak"     # cannot match the volume step's "<name>.csv.bak"

CANONICAL_SECTORS = frozenset(NORMALIZE.values())
TICKER_RE = index_lists.TICKER_RE

MODES = ("scheduled", "manual", "preview", "apply")


class FetchRejected(ValueError):
    """A fetched page or a list about to be written breaks a rule 1 / rule 4 check."""


@dataclass
class ListOutcome:
    # preview | applied | updated | unchanged | held | waiting | rejected | skipped
    status: str
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    reason: str = ""
    fetched: Optional[list[dict]] = None
    backup: Optional[str] = None
    sector_changes: int = 0


@dataclass
class MembershipResult:
    mode: str
    ran_at: str
    lists: dict[str, ListOutcome]


# ── settings: User-Agent ─────────────────────────────────────────────────────

def get_user_agent() -> str:
    try:
        import yaml
        doc = yaml.safe_load(SETTINGS_YAML.read_text(encoding="utf-8")) or {}
        ua = ((doc.get("index_lists") or {}).get("user_agent") or "").strip()
    except Exception as exc:    # noqa: BLE001 - an unreadable settings file must not stop a run
        if not isinstance(exc, FileNotFoundError):
            logger.warning("index membership: cannot read %s (%s); using the default User-Agent", SETTINGS_YAML, exc)
        return DEFAULT_USER_AGENT
    return ua or DEFAULT_USER_AGENT


def fetch_page(url: str) -> str:
    resp = httpx.get(url, headers={"User-Agent": get_user_agent()}, timeout=30.0, follow_redirects=True)
    resp.raise_for_status()
    return resp.text


# ── parsers ──────────────────────────────────────────────────────────────────

_BRACKETS = re.compile(r"\s*\[[^\]]*\]")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", _BRACKETS.sub("", text)).strip()


def _ticker(text: str) -> str:
    return _clean(text).upper().replace("-", ".").replace(" ", "")


def _table_rows(html: str, wanted: dict[str, str]) -> list[dict[str, str]]:
    """Rows of ``table#constituents`` as {key: cell text}; ``wanted`` maps key -> header name."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", id="constituents")
    if table is None:
        raise FetchRejected('no table with id="constituents" in the page')
    trs = table.find_all("tr")
    header_tr = next((tr for tr in trs if tr.find("th")), None)
    if header_tr is None:
        raise FetchRejected("constituents table has no header row")
    header = [_clean(c.get_text(" ", strip=True)) for c in header_tr.find_all(["th", "td"])]
    idx: dict[str, int] = {}
    for key, head in wanted.items():
        if head not in header:
            raise FetchRejected(f'constituents table lacks the column "{head}" (has {header})')
        idx[key] = header.index(head)
    need = max(idx.values())
    out: list[dict[str, str]] = []
    for tr in trs:
        if tr is header_tr:
            continue
        cells = tr.find_all("td")
        if len(cells) <= need:
            continue
        out.append({k: cells[i].get_text(" ", strip=True) for k, i in idx.items()})
    return out


def parse_sp500(html: str) -> list[dict]:
    rows: list[dict] = []
    for r in _table_rows(html, {"symbol": "Symbol", "name": "Security", "sector": "GICS Sector",
                                "industry": "GICS Sub-Industry"}):
        sym = _ticker(r["symbol"])
        if not sym:
            continue
        raw = _clean(r["sector"])
        sector = NORMALIZE.get(raw)
        if sector is None:
            raise FetchRejected(f"sector {raw!r} for {sym} maps to no canonical sector "
                                f"(add it to app/data/sector_names.NORMALIZE)")
        rows.append({"symbol": sym, "name": _clean(r["name"]), "sector": sector, "industry": _clean(r["industry"])})
    return rows


def parse_ndx100(html: str) -> list[dict]:
    rows = _table_rows(html, {"symbol": "Ticker", "name": "Company", "industry": "ICB Subsector"})
    return [{"symbol": _ticker(r["symbol"]), "name": _clean(r["name"]), "sector": "", "industry": _clean(r["industry"])}
            for r in rows if _ticker(r["symbol"])]


def parse_dow30(html: str) -> list[dict]:
    rows = _table_rows(html, {"symbol": "Symbol", "name": "Company", "sector": "Sector"})
    return [{"symbol": _ticker(r["symbol"]), "name": _clean(r["name"]), "sector": "", "industry": ""}
            for r in rows if _ticker(r["symbol"])]


PARSERS: dict[str, Callable[[str], list[dict]]] = {"sp500": parse_sp500, "ndx100": parse_ndx100, "dow30": parse_dow30}


# ── validation (rule 1, and again on the list about to be written: rule 4) ───

def validate_fetched(name: str, rows: list[dict]) -> None:
    syms = [(r.get("symbol") or "") for r in rows]
    for s in syms:
        if not TICKER_RE.fullmatch(s):
            raise FetchRejected(f"{name}: {s!r} is not a valid ticker")
    seen: set[str] = set()
    for s in syms:
        if s in seen:
            raise FetchRejected(f"{name}: duplicate ticker {s}")
        seen.add(s)
    lo, hi = ROW_RANGES[name]
    if not lo <= len(rows) <= hi:
        want = f"exactly {lo}" if lo == hi else f"{lo}-{hi}"
        raise FetchRejected(f"{name}: {len(rows)} rows, expected {want}")
    if name == "sp500":
        for r in rows:
            sec = r.get("sector") or ""
            if sec not in CANONICAL_SECTORS and sec != "Unknown":
                raise FetchRejected(f"sp500: sector {sec!r} of {r.get('symbol')} is not a canonical sector")


# ── state.json ───────────────────────────────────────────────────────────────

def state_path() -> Path:
    return index_lists.RUNTIME_DIR / "state.json"


def read_state() -> dict:
    try:
        doc = json.loads(state_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.error("index lists: state.json unreadable (%s); starting from an empty state", exc)
        return {}
    return doc if isinstance(doc, dict) else {}


def write_state(state: dict) -> None:
    """Atomic. Keys this module does not know are written back as they were read."""
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    index_lists._replace(tmp, path)


def member_set_hash(rows: list[dict]) -> str:
    import hashlib
    return hashlib.sha256("\n".join(sorted(r["symbol"] for r in rows)).encode("utf-8")).hexdigest()


# ── sector sources ───────────────────────────────────────────────────────────

def _yf_key(symbol: str) -> str:
    return symbol.replace(".", "-")


def yfinance_sector(symbol: str) -> Optional[str]:
    """Canonical sector from yfinance, or None when the lookup fails, is empty or maps to nothing."""
    try:
        import yfinance as yf
        time.sleep(0.3)         # yfinance rate limits
        raw = (yf.Ticker(_yf_key(symbol)).info or {}).get("sector") or ""
    except Exception as exc:    # noqa: BLE001 - network, delisted, rate limit
        logger.warning("index membership: yfinance %s: %s", symbol, exc)
        return None
    return NORMALIZE.get(raw.strip()) if raw.strip() else None


def _read_overrides() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        with open(sector_map._OVERRIDES_CSV, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                sym, sec = (row.get("symbol") or "").strip(), (row.get("sector") or "").strip()
                if sym and sec and sec != "Unknown":
                    out[sym] = sec
    except FileNotFoundError:
        pass
    return out


def _known(value: Optional[str]) -> bool:
    return bool(value) and value != "Unknown"


@dataclass
class _Ctx:
    sp_page: dict[str, dict]            # symbol -> fetched S&P row (empty when the S&P page was not usable)
    stored_sector: dict[str, str]       # symbol -> known sector stored in any current list
    retired: dict[str, str]
    overrides: dict[str, str]
    yf: Optional[Callable[[str], Optional[str]]]


def _build_ctx(sp_rows: Optional[list[dict]], yf: Optional[Callable]) -> _Ctx:
    stored: dict[str, str] = {}
    for n in index_lists.LIST_NAMES:
        try:
            rows = index_lists.load_rows(n)
        except index_lists.IndexListError:
            continue
        for r in rows:
            if _known(r.get("sector")):
                stored.setdefault(r["symbol"], r["sector"])
    retired = {r["symbol"]: r["sector"] for r in index_lists.read_retired() if _known(r.get("sector"))}
    return _Ctx({r["symbol"]: r for r in (sp_rows or [])}, stored, retired, _read_overrides(), yf)


def _resolve_sector(sym: str, stored_here: str, ctx: _Ctx) -> str:
    page = ctx.sp_page.get(sym)
    if page and _known(page.get("sector")):
        return page["sector"]
    for candidate in (stored_here, ctx.stored_sector.get(sym), ctx.retired.get(sym), ctx.overrides.get(sym)):
        if _known(candidate):
            return candidate
    if ctx.yf is not None:
        got = ctx.yf(sym)
        if _known(got):
            return got
    return stored_here or "Unknown"


def _merge_rows(name: str, cur_rows: list[dict], fetched: list[dict], ctx: _Ctx, *, keep_order: bool) -> list[dict]:
    cur = {r["symbol"]: r for r in cur_rows}
    by_page = {r["symbol"]: r for r in fetched}
    order = [r["symbol"] for r in cur_rows if r["symbol"] in by_page] if keep_order else [r["symbol"] for r in fetched]
    out: list[dict] = []
    for sym in order:
        base = dict(cur.get(sym) or {c: "" for c in index_lists.COLUMNS})
        page = by_page[sym]
        sp = ctx.sp_page.get(sym)
        base["symbol"] = sym
        base["name"] = page.get("name") or base.get("name", "")
        base["industry"] = ((sp or {}).get("industry") or page.get("industry") or base.get("industry", ""))
        base["sector"] = _resolve_sector(sym, base.get("sector", ""), ctx)
        out.append(base)
    return out


# ── writing: backup, retire, write ───────────────────────────────────────────

_BACKUP_NAME = re.compile(r"\.(\d{8}T\d{6})(?:-(\d+))?\.membak$")


def _backup_key(path: Path) -> tuple[str, int]:
    m = _BACKUP_NAME.search(path.name)
    return (m.group(1), int(m.group(2) or 0)) if m else ("", 0)


def _backup(name: str, source: Path, now: datetime) -> Path:
    stamp = now.strftime("%Y%m%dT%H%M%S")
    directory = index_lists.RUNTIME_DIR
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / f"{name}.csv.{stamp}.membak"
    n = 0
    while dest.exists():
        n += 1
        dest = directory / f"{name}.csv.{stamp}-{n}.membak"
    shutil.copyfile(source, dest)
    kept = sorted(directory.glob(BACKUP_GLOB.format(name=name)), key=_backup_key)
    for old in kept[:-KEEP_BACKUPS]:
        try:
            old.unlink()
        except OSError as exc:
            logger.warning("index membership: cannot delete old backup %s: %s", old, exc)
    return dest


def _write(name: str, source: Path, cur_rows: list[dict], new_rows: list[dict], removed: list[str],
           now: datetime) -> Path:
    validate_fetched(name, new_rows)                                    # rule 4
    backup = _backup(name, source, now)                                 # rule 5
    gone = [r for r in cur_rows if r["symbol"] in set(removed)]
    if gone:
        index_lists.retire_symbols(gone, removed_on=now.date().isoformat())
    index_lists.write_rows(name, new_rows)                              # atomic, with the Windows retry
    return backup


# ── the refresh ──────────────────────────────────────────────────────────────

def _parse_time(text: str) -> Optional[datetime]:
    try:
        t = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _same_data(a: list[dict], b: list[dict]) -> bool:
    return ({r["symbol"]: {k: v for k, v in r.items()} for r in a}
            == {r["symbol"]: {k: v for k, v in r.items()} for r in b})


def refresh(mode: str, *, fetch: Optional[Callable[[str], str]] = None,
            yf_sector: Optional[Callable[[str], Optional[str]]] = None, now: Optional[datetime] = None,
            skip_limit: bool = False, fetched: Optional[dict[str, list[dict]]] = None) -> MembershipResult:
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; expected one of {MODES}")
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    fetch = fetch or fetch_page
    outcomes: dict[str, ListOutcome] = {}
    state = read_state() if mode in ("scheduled", "apply") else {}
    if mode == "scheduled":
        state["last_scheduled_run"] = now.isoformat()
        write_state(state)               # recorded even if this run fails below
    candidates: dict = state.setdefault("candidates", {}) if mode in ("scheduled", "apply") else {}

    # 1. fetch and validate every page (rule 1); an apply uses the previewed pages instead
    pages: dict[str, list[dict]] = {}
    if mode == "apply":
        for name, rows in (fetched or {}).items():
            try:
                validate_fetched(name, rows)
                pages[name] = rows
            except FetchRejected as exc:
                outcomes[name] = ListOutcome("rejected", reason=str(exc))
        for name in index_lists.LIST_NAMES:
            if name not in pages and name not in outcomes:
                outcomes[name] = ListOutcome("skipped", reason="not part of the previewed membership")
    else:
        for name in index_lists.LIST_NAMES:
            try:
                rows = PARSERS[name](fetch(PAGE_URLS[name]))
                validate_fetched(name, rows)
                pages[name] = rows
            except Exception as exc:     # noqa: BLE001 - any fetch or parse failure rejects this list only
                logger.error("index membership: %s page rejected: %s", name, exc)
                outcomes[name] = ListOutcome("rejected", reason=f"{type(exc).__name__}: {exc}")

    use_yf = None if mode == "preview" else (yf_sector or yfinance_sector)
    ctx = _build_ctx(pages.get("sp500"), use_yf)
    changed_state = False

    for name in index_lists.LIST_NAMES:
        if name not in pages:
            continue
        rows = pages[name]
        try:
            source, cur_rows = index_lists.load_rows_with_path(name)
        except index_lists.IndexListError as exc:
            outcomes[name] = ListOutcome("rejected", reason=f"current list unusable: {exc}")
            continue
        cur_syms = {r["symbol"] for r in cur_rows}
        new_syms = {r["symbol"] for r in rows}
        added, removed = sorted(new_syms - cur_syms), sorted(cur_syms - new_syms)
        out = ListOutcome("unchanged", added=added, removed=removed)
        outcomes[name] = out

        if mode == "preview":
            out.status, out.fetched = "preview", rows
            continue

        second_sighting = False
        if mode == "scheduled":
            sym_list = sorted(new_syms)
            prior = candidates.get(name)
            if isinstance(prior, dict) and prior.get("symbols") == sym_list:
                first = _parse_time(prior.get("first_seen", ""))
                second_sighting = first is not None and now - first >= SIGHTING_GAP
            else:
                candidates[name] = {"symbols": sym_list, "first_seen": now.isoformat()}
            changed_state = True

        membership_changed = bool(added or removed)
        if membership_changed:
            if len(added) + len(removed) > CHANGE_LIMITS[name] and not (skip_limit or mode == "apply"):
                out.status = "held"
                out.reason = (f"{len(added) + len(removed)} changes, over the limit of {CHANGE_LIMITS[name]}; "
                              f"needs manual approval")
                continue
            if mode == "scheduled" and not second_sighting:
                out.status = "waiting"
                out.reason = "first sighting of this member set; applied only when seen again 12 h or more later"
                continue
        new_rows = _merge_rows(name, cur_rows, rows, ctx, keep_order=not membership_changed)
        if not membership_changed and _same_data(new_rows, cur_rows):
            continue
        old_sector = {r["symbol"]: r.get("sector", "") for r in cur_rows}
        out.sector_changes = sum(1 for r in new_rows if r["symbol"] in old_sector and r["sector"] != old_sector[r["symbol"]])
        try:
            out.backup = str(_write(name, source, cur_rows, new_rows, removed, now))
        except (FetchRejected, index_lists.IndexListError, OSError) as exc:
            logger.error("index membership: %s not written: %s", name, exc)
            out.status, out.reason, out.backup = "rejected", str(exc), None
            continue
        out.status = "applied" if membership_changed else "updated"
        if candidates.pop(name, None) is not None:
            changed_state = True

    if changed_state and mode in ("scheduled", "apply"):
        write_state(state)
    return MembershipResult(mode=mode, ran_at=now.isoformat(), lists=outcomes)
