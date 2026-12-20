"""The S&P 500, Nasdaq-100 and Dow 30 member lists: the ONLY code that reads or writes them.

Two copies of each list exist:

* the **runtime file** in ``backend/data/index_lists/<name>.csv`` (git-ignored). It is
  what the running backend reads and what the liquidity update writes, so a nightly
  rewrite never dirties a Git-tracked file;
* the **seed** in ``app/data/<name>.csv`` (committed). It is the fallback when the runtime
  file is missing or fails read validation, and what a fresh checkout starts from.

Read rule: the runtime file if it exists and passes read validation, else the seed. A bad
runtime file is logged as an error and never half-read. Read validation is structural only
(a ``symbol`` column, every ticker matches the ticker pattern, no duplicates, a loose floor
of rows); the exact row-count ranges that apply to freshly fetched pages belong to the
membership service, not here, so today's 517-row file loads.

Columns: ``symbol,sector,liquidity,name,industry``. ``liquidity`` is empty for ndx100 and
dow30. Columns this version does not know are kept on read and written back.

``retired.csv`` (runtime only) remembers ``symbol,sector,industry,removed_on`` of symbols
dropped from a list, so a removed symbol keeps its sector. It never adds a symbol to a scan
universe: only ``sector_map`` reads it.

No ``functools.lru_cache`` here on purpose: the files change while the backend runs, and
callers (``sector_map``) key their own caches on :func:`signature`.
"""
from __future__ import annotations

import csv
import logging
import os
import re
import shutil
import time
from pathlib import Path

logger = logging.getLogger(__name__)

LIST_NAMES: tuple[str, ...] = ("sp500", "ndx100", "dow30")
COLUMNS: tuple[str, ...] = ("symbol", "sector", "liquidity", "name", "industry")
RETIRED_COLUMNS: tuple[str, ...] = ("symbol", "sector", "industry", "removed_on")

# Loose structural floors (plan 3.1). The tight ranges of plan 3.3 rule 1 apply to fetched pages only.
FLOORS: dict[str, int] = {"sp500": 400, "ndx100": 80, "dow30": 25}

TICKER_RE = re.compile(r"[A-Z]{1,5}(\.[A-Z])?")

SEED_DIR = Path(__file__).resolve().parent                        # backend/app/data
RUNTIME_DIR = Path(__file__).resolve().parents[2] / "data" / "index_lists"   # backend/data/index_lists


class IndexListError(ValueError):
    """A list file is missing, unreadable or fails read validation."""


def _check_name(name: str) -> None:
    if name not in LIST_NAMES:
        raise ValueError(f"unknown index list {name!r}; expected one of {LIST_NAMES}")


def seed_path(name: str) -> Path:
    _check_name(name)
    return SEED_DIR / f"{name}.csv"


def runtime_path(name: str) -> Path:
    _check_name(name)
    return RUNTIME_DIR / f"{name}.csv"


def retired_path() -> Path:
    return RUNTIME_DIR / "retired.csv"


# ── reading ──────────────────────────────────────────────────────────────────

def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fields = [h.strip() for h in (reader.fieldnames or []) if h is not None]
        rows: list[dict[str, str]] = []
        for raw in reader:
            row = {(k or "").strip(): (v or "").strip() for k, v in raw.items() if k is not None}
            rows.append(row)
    return fields, rows


def validate_rows(name: str, fields: list[str], rows: list[dict]) -> None:
    """Structural read validation; raises IndexListError with the reason."""
    _check_name(name)
    if "symbol" not in fields:
        raise IndexListError("no 'symbol' column")
    seen: set[str] = set()
    for i, row in enumerate(rows, start=2):
        sym = (row.get("symbol") or "").strip()
        if not TICKER_RE.fullmatch(sym):
            raise IndexListError(f"line {i}: {sym!r} is not a valid ticker")
        if sym in seen:
            raise IndexListError(f"line {i}: duplicate ticker {sym}")
        seen.add(sym)
    if len(rows) < FLOORS[name]:
        raise IndexListError(f"{len(rows)} rows, below the floor of {FLOORS[name]}")


def _shape(fields: list[str], rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Every row carries all standard columns (empty when absent), then any extra column."""
    extras = [c for c in fields if c not in COLUMNS]
    return [{**{c: row.get(c, "") for c in COLUMNS}, **{c: row.get(c, "") for c in extras}} for row in rows]


def _read_validated(name: str, path: Path) -> list[dict[str, str]]:
    try:
        fields, rows = _read_csv(path)
    except (OSError, csv.Error, UnicodeDecodeError) as exc:
        raise IndexListError(f"cannot read {path}: {exc}") from exc
    validate_rows(name, fields, rows)
    return _shape(fields, rows)


def _load(name: str) -> tuple[Path, list[dict[str, str]]]:
    rt = runtime_path(name)
    if rt.exists():
        try:
            return rt, _read_validated(name, rt)
        except IndexListError as exc:
            logger.error("index list %s: runtime file %s is unusable (%s); using the committed seed",
                         name, rt, exc)
    seed = seed_path(name)
    if not seed.exists():
        raise IndexListError(f"{name}: no usable list file (runtime {rt}, seed {seed})")
    try:
        return seed, _read_validated(name, seed)
    except IndexListError as exc:
        raise IndexListError(f"{name}: seed {seed} is unusable: {exc}") from exc


def load_rows(name: str) -> list[dict[str, str]]:
    """The rows of list ``name``: the runtime file if valid, else the seed. Raises IndexListError
    when neither is usable."""
    return _load(name)[1]


def load_rows_with_path(name: str) -> tuple[Path, list[dict[str, str]]]:
    """(file read, rows) from ONE read, for callers that must back up exactly the file they read."""
    return _load(name)


def source_path(name: str) -> Path:
    """The file :func:`load_rows` reads right now (the runtime file or the seed)."""
    return _load(name)[0]


def seed_rows(name: str) -> list[dict[str, str]]:
    """The committed seed's rows, ignoring any runtime file."""
    return _read_validated(name, seed_path(name))


def symbols(name: str) -> list[str]:
    return [r["symbol"] for r in load_rows(name)]


_names_cache: tuple[tuple, dict[str, str]] | None = None


def member_name(symbol: str) -> str | None:
    """The company name the lists carry for ``symbol`` (first list that has one: S&P 500, Nasdaq-100,
    Dow 30), or None. The fallback of the company-name lookups when their curated table has none.
    Cached on the files' signature; an unusable list is skipped (its error is logged by the loader)."""
    global _names_cache
    key = (str(SEED_DIR), str(RUNTIME_DIR), signature(with_retired=False))
    if _names_cache is None or _names_cache[0] != key:
        names: dict[str, str] = {}
        for list_name in LIST_NAMES:
            try:
                rows = load_rows(list_name)
            except IndexListError:
                continue
            for r in rows:
                if r.get("name") and r["symbol"] not in names:
                    names[r["symbol"]] = r["name"]
        _names_cache = (key, names)
    return _names_cache[1].get(symbol)


def _stat_sig(path: Path) -> tuple[int, int]:
    try:
        st = path.stat()
    except OSError:
        return (0, 0)
    return (st.st_mtime_ns, st.st_size)


def signature(names: tuple[str, ...] = LIST_NAMES, *, with_retired: bool = True) -> tuple:
    """Changes whenever any runtime or seed file of ``names`` (or retired.csv) changes. For caches."""
    sig = [(n, _stat_sig(runtime_path(n)), _stat_sig(seed_path(n))) for n in names]
    if with_retired:
        sig.append(("retired", _stat_sig(retired_path())))
    return tuple(sig)


# ── writing ──────────────────────────────────────────────────────────────────

def _atomic_write(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n", extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({c: row.get(c, "") for c in fieldnames})
        _replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _replace(src: Path, dst: Path, attempts: int = 8) -> None:
    """os.replace with a short retry: Windows refuses to replace a file a reader has open."""
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.05 * (i + 1))


def _fieldnames(rows: list[dict]) -> list[str]:
    extras: list[str] = []
    for row in rows:
        for key in row:
            if key not in COLUMNS and key not in extras:
                extras.append(key)
    return list(COLUMNS) + extras


def write_rows(name: str, rows: list[dict]) -> Path:
    """Atomically write ``rows`` as the runtime file of list ``name``. Standard columns first, then
    any extra column the rows carry. Refuses a structurally invalid list (nothing is written)."""
    _check_name(name)
    fields = _fieldnames(rows)
    clean = [{k: ("" if v is None else str(v)) for k, v in r.items()} for r in rows]
    validate_rows(name, fields, clean)
    path = runtime_path(name)
    _atomic_write(path, fields, clean)
    return path


def ensure_runtime_files() -> list[str]:
    """First start: copy each committed seed to the runtime directory where no runtime file exists,
    so today's volumes are kept. Never overwrites. Returns the names copied."""
    copied: list[str] = []
    for name in LIST_NAMES:
        rt, seed = runtime_path(name), seed_path(name)
        if rt.exists() or not seed.exists():
            continue
        rt.parent.mkdir(parents=True, exist_ok=True)
        tmp = rt.with_name(rt.name + ".tmp")
        shutil.copyfile(seed, tmp)
        _replace(tmp, rt)
        copied.append(name)
    return copied


# ── retired.csv ──────────────────────────────────────────────────────────────

def read_retired() -> list[dict[str, str]]:
    path = retired_path()
    try:
        _, rows = _read_csv(path)
    except FileNotFoundError:
        return []
    except (OSError, csv.Error, UnicodeDecodeError) as exc:
        logger.error("retired.csv %s is unreadable (%s); removed symbols lose their stored sector", path, exc)
        return []
    return [{c: r.get(c, "") for c in RETIRED_COLUMNS} for r in rows if r.get("symbol")]


def retire_symbols(rows: list[dict], *, removed_on: str) -> int:
    """Record rows about to be dropped from a list. Only rows with a known sector (not empty, not
    'Unknown') are kept. A symbol already recorded is replaced. Returns the number recorded."""
    fresh: dict[str, dict[str, str]] = {}
    for r in rows:
        sym = (r.get("symbol") or "").strip()
        sector = (r.get("sector") or "").strip()
        if not sym or not sector or sector == "Unknown":
            continue
        fresh[sym] = {"symbol": sym, "sector": sector, "industry": (r.get("industry") or "").strip(),
                      "removed_on": removed_on}
    if not fresh:
        return 0
    merged = {r["symbol"]: r for r in read_retired()}
    merged.update(fresh)
    _atomic_write(retired_path(), list(RETIRED_COLUMNS), list(merged.values()))
    return len(fresh)
