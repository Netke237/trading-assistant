"""Refresh the committed seed lists app/data/{sp500,ndx100,dow30}.csv from Wikipedia (#1106).

Plan docs/superpowers/plans/2026-12-24-index-seed-refresh-plan.md, section 2. The app's own refresh
(``index_membership_service.refresh``) writes only the runtime copies; this writes the seeds, with
that service's parsers, checks and change limits. Runtime files and retired.csv are not touched.

Each list is independent: a rejected or held list keeps its members. In a run that writes a
membership change, sectors are also brought up to date in the kept rows.

sector_overrides.csv is read but never written: config/horizon_verdicts.yaml cells hash it
(config/verdict_files.lock.json), so any edit turns the stored verdicts stale. The report names the
removed symbols whose sector this changes.

Run from repo root (needs internet):
    python backend/scripts/refresh_seed_lists.py --report report.md [--force]

    --report  Where to write the report (usable as a pull request body). Always written.
    --force   Skip the change limit (someone has looked at the changes). The page checks stay.

Exit code 0: every list updated or unchanged. 1: at least one list held or rejected.
"""
from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Optional

import httpx

# Allow running from repo root: python backend/scripts/refresh_seed_lists.py
sys.path.insert(0, str(Path(__file__).parent.parent))
from app.data import index_lists, sector_map  # noqa: E402
from app.data.sector_names import NORMALIZE  # noqa: E402
from app.services import index_membership_service as ims  # noqa: E402

logger = logging.getLogger(__name__)

# Not the app's User-Agent (ims.get_user_agent): that one names the owner's account.
USER_AGENT = "index-seed-refresh/1.0"
DOOR_LINE = "Door: one-way (removes symbols from the committed lists; Kenneth merges)"


@dataclass
class SeedOutcome(ims.ListOutcome):
    """``status`` is updated, unchanged, held or rejected."""
    unplaced: list[str] = field(default_factory=list)         # written rows with sector Unknown
    no_liquidity: list[str] = field(default_factory=list)     # new S&P symbols
    sector_notes: list[str] = field(default_factory=list)     # corrected sectors in kept seed rows
    sector_lost: list[str] = field(default_factory=list)      # removed, no sector anywhere now
    override_differs: list[str] = field(default_factory=list) # removed, its override says otherwise


def fetch_page(url: str) -> str:
    resp = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=30.0, follow_redirects=True)
    resp.raise_for_status()
    return resp.text


def _canonical(sector: str) -> str:
    return NORMALIZE.get(sector.strip(), sector.strip())


def _differs(a: str, b: str) -> bool:
    return _canonical(a) != _canonical(b)


def _known(sector: str) -> bool:
    return sector.strip() not in ("", "Unknown")


# ── the refresh ──────────────────────────────────────────────────────────────

def refresh_seeds(*, fetch: Optional[Callable[[str], str]] = None,
                  yf_sector: Optional[Callable[[str], Optional[str]]] = None,
                  force: bool = False) -> dict[str, SeedOutcome]:
    fetch = fetch or fetch_page
    pages: dict[str, list[dict]] = {}
    seeds: dict[str, list[dict]] = {}
    headers: dict[str, list[str]] = {}
    outcomes: dict[str, SeedOutcome] = {}

    for name in index_lists.LIST_NAMES:
        outcomes[name] = SeedOutcome("unchanged")
        try:
            rows = ims.PARSERS[name](fetch(ims.PAGE_URLS[name]))
            ims.validate_fetched(name, rows)
            pages[name] = rows
        except Exception as exc:    # noqa: BLE001 - any fetch or parse failure rejects this list only
            logger.error("seed refresh: %s page rejected: %s", name, exc)
            outcomes[name] = SeedOutcome("rejected", reason=f"{type(exc).__name__}: {exc}")
        try:
            seeds[name] = index_lists.seed_rows(name)
            headers[name] = index_lists._read_csv(index_lists.seed_path(name))[0]
        except index_lists.IndexListError as exc:
            outcomes[name] = SeedOutcome("rejected", reason=f"current seed unusable: {exc}")

    stored: dict[str, str] = {}
    for rows in seeds.values():
        for r in rows:
            if _known(r["sector"]):
                stored.setdefault(r["symbol"], r["sector"])
    ctx = ims._Ctx({r["symbol"]: r for r in pages.get("sp500", [])}, stored, {}, ims._read_overrides(),
                   yf_sector or ims.yfinance_sector)

    # membership: the rows each list will hold
    final = {name: [dict(r) for r in rows] for name, rows in seeds.items()}
    for name in seeds:
        if name not in pages:
            continue
        out = outcomes[name]
        old = {r["symbol"] for r in seeds[name]}
        new = {r["symbol"] for r in pages[name]}
        out.added, out.removed = sorted(new - old), sorted(old - new)
        changes = len(out.added) + len(out.removed)
        if not changes:
            continue
        if changes > ims.CHANGE_LIMITS[name] and not force:
            out.status = "held"
            out.reason = f"{changes} changes, over the limit of {ims.CHANGE_LIMITS[name]}; needs manual approval"
            continue
        rows = ims._merge_rows(name, seeds[name], pages[name], ctx, keep_order=False)
        try:
            ims.validate_fetched(name, rows)
        except ims.FetchRejected as exc:
            out.status, out.reason = "rejected", str(exc)
            continue
        out.status, final[name] = "updated", rows

    updated = [name for name, out in outcomes.items() if out.status == "updated"]
    if not updated:
        return outcomes

    # rule 1: the S&P page's sector in every row that stays
    page_sector = {r["symbol"]: r["sector"] for r in pages.get("sp500", [])}
    if page_sector:
        for rows in final.values():
            for r in rows:
                page = page_sector.get(r["symbol"])
                if page and _differs(r["sector"], page):
                    r["sector"] = page

    # rule 2: gone from the S&P 500 but still listed elsewhere keeps the sector the app answered
    if "sp500" in updated:
        gone = set(outcomes["sp500"].removed)
        kept = {r["symbol"]: r["sector"] for r in seeds["sp500"] if r["symbol"] in gone and _known(r["sector"])}
        for name in ("ndx100", "dow30"):
            for r in final.get(name, []):
                sector = kept.get(r["symbol"])
                if sector and _differs(r["sector"], sector):
                    r["sector"] = _canonical(sector)

    # removed symbols now in no seed: the override file answers for them, unedited
    remaining = {r["symbol"] for rows in final.values() for r in rows}
    seen: set[str] = set()
    for name in updated:
        for r in seeds[name]:
            sym, sector = r["symbol"], r["sector"]
            if sym in remaining or sym in seen or not _known(sector):
                continue
            seen.add(sym)
            override = ctx.overrides.get(sym)
            if override is None:
                outcomes[name].sector_lost.append(f"{sym} ({_canonical(sector)})")
            elif _differs(override, sector):
                outcomes[name].override_differs.append(
                    f"{sym} (seed {_canonical(sector)}, override {override})")

    for name, rows in final.items():
        out = outcomes[name]
        before = {r["symbol"]: r["sector"] for r in seeds[name]}
        notes = [f"{r['symbol']} ({name}.csv): {before[r['symbol']] or '(empty)'} -> {r['sector']}"
                 for r in rows if r["symbol"] in before and _differs(before[r["symbol"]], r["sector"])]
        out.sector_notes.extend(notes)
        if name in updated:
            out.unplaced = [r["symbol"] for r in rows if not _known(r["sector"])]
            if name == "sp500":
                out.no_liquidity = [r["symbol"] for r in rows
                                    if r["symbol"] in set(out.added) and not r["liquidity"]]
        if name in updated or notes:
            index_lists._atomic_write(index_lists.seed_path(name), headers[name], rows)

    return outcomes


# ── report ───────────────────────────────────────────────────────────────────

def _listing(label: str, items: list[str]) -> list[str]:
    return [f"- {label} ({len(items)}): {', '.join(items)}"] if items else []


def build_report(outcomes: dict[str, SeedOutcome], today: date, force: bool) -> str:
    summary = "; ".join(f"{n} {o.status} ({len(o.added)} added, {len(o.removed)} removed on the page)"
                        for n, o in outcomes.items())
    lines = [
        f"# Index seed lists refresh, {today.isoformat()}",
        "",
        DOOR_LINE,
        "",
        "## Evidence",
        "",
        f"Generated by `backend/scripts/refresh_seed_lists.py` on {today.isoformat()}"
        f"{' with --force (change limit skipped)' if force else ''}. A page that fails the row-count, "
        "ticker or column checks of the app's membership service is rejected.",
        f"Result: {summary}.",
        "",
        "## Starting the checks",
        "",
        'CI does not start by itself on a pull request opened by the workflow: click "Approve workflows '
        'to run" on the pull request. If the button is missing, close and reopen the pull request.',
        "",
        "## Source pages",
        "",
        *[f"- {n}: {url}" for n, url in ims.PAGE_URLS.items()],
        "",
        "## Sector overrides",
        "",
        "`sector_overrides.csv` is deliberately not edited: the cells of `config/horizon_verdicts.yaml` "
        "hash it (`config/verdict_files.lock.json`), so any edit turns every stored verdict stale. A "
        "removed symbol listed below as without a sector is answered as Unknown from now on.",
        "",
        "## Lists",
    ]
    for name, out in outcomes.items():
        lines += ["", f"### {name}: {out.status}", ""]
        if out.reason:
            lines.append("- Reason: `" + " ".join(out.reason.split()).replace("`", "'") + "`")
        if out.status == "held":
            lines.append("- Members not changed. After checking the changes, run the workflow with `force`.")
        lines += _listing("Added", out.added) + _listing("Removed", out.removed)
        lines += _listing("Unplaced (sector Unknown)", out.unplaced)
        lines += _listing("New S&P symbols without liquidity", out.no_liquidity)
        lines += _listing("Removed, now without a sector", out.sector_lost)
        lines += _listing("Removed, sector now from a differing override", out.override_differs)
        lines += [f"- Sector corrected: {note}" for note in out.sector_notes]
    return "\n".join(lines) + "\n"


def exit_code(outcomes: dict[str, SeedOutcome]) -> int:
    """1 when a list was held or rejected, else 0."""
    return 1 if any(o.status in ("held", "rejected") for o in outcomes.values()) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", required=True, type=Path, help="Where to write the report.")
    parser.add_argument("--force", action="store_true", help="Skip the change limit.")
    args = parser.parse_args(argv)

    today = date.today()
    outcomes = refresh_seeds(force=args.force)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(build_report(outcomes, today, args.force), encoding="utf-8")
    for name, out in outcomes.items():
        print(f"{name}: {out.status}" + (f" ({out.reason})" if out.reason else ""))
    print(f"Report: {args.report}")
    return exit_code(outcomes)


if __name__ == "__main__":
    sys.exit(main())
