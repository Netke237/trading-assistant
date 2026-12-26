"""Standalone contract test for INCOME-STAGE2-STUDY T7 (#1146): 2009-2026 macro events CSV.

Validates the committed ``docs/superpowers/measurements/income-validation/data/macro_events.csv``
and ``MANIFEST.json`` against the shared section 7 contract in
``app.services.income_validation_data``. No network or database access.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.services import income_validation_data as ivd  # noqa: E402

DATA_DIR = ivd.DEFAULT_MACRO_DIR
CSV_PATH = DATA_DIR / ivd.MACRO_FILENAME
MANIFEST_PATH = DATA_DIR / ivd.MANIFEST_FILENAME
COVERAGE_START = "2009-01-01"
COVERAGE_END = "2026-12-31"
EXPECTED_YEARS = [str(y) for y in range(2009, 2027)]
UNSCHEDULED_FOMC_EXCLUDED = ("2020-03-03", "2020-03-15")


def _load_manifest() -> dict:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def test_macro_events_files_exist_utf8_lf_no_bom() -> None:
    for path in (CSV_PATH, MANIFEST_PATH):
        assert path.is_file(), f"missing required file: {path}"
        raw = path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{path.name} must not have a UTF-8 BOM"
        assert b"\r" not in raw, f"{path.name} must use LF line endings only"
        raw.decode("utf-8")


def test_macro_events_manifest_and_coverage() -> None:
    problems = ivd.verify_manifest(DATA_DIR, expected_files=(ivd.MACRO_FILENAME,))
    assert problems == [], f"manifest verification failed: {problems}"

    macro = ivd.load_macro_events(DATA_DIR, verify=True)
    assert macro.manifest_verified is True
    assert macro.coverage_start == COVERAGE_START
    assert macro.coverage_end == COVERAGE_END
    assert macro.sha256 == ivd.sha256_lf(CSV_PATH)
    assert ivd.check_macro_coverage(macro, COVERAGE_START, COVERAGE_END) == []


def test_macro_events_csv_schema_weekdays_sorted_unique() -> None:
    text = CSV_PATH.read_text(encoding="utf-8")
    assert text.endswith("\n"), "macro_events.csv must end with a trailing newline"
    lines = text.split("\n")[:-1]
    assert lines[0] == "name,date"
    assert all(lines[1:]), "macro_events.csv must not contain blank rows"

    events = ivd.parse_macro_events_csv(text)
    assert len(events) == len(lines) - 1

    prev_key: tuple[str, str] | None = None
    for ev in events:
        name, date_str = ev["name"], ev["date"]
        assert name in ivd.MACRO_EVENT_NAMES
        assert COVERAGE_START <= date_str <= COVERAGE_END
        d = dt.date.fromisoformat(date_str)
        assert d.weekday() < 5, f"{name} on {date_str} falls on a weekend"
        key = (date_str, name)
        if prev_key is not None:
            assert key > prev_key, f"rows out of order or duplicated: {prev_key} -> {key}"
        prev_key = key


def test_macro_events_manifest_metadata_and_counts() -> None:
    manifest = _load_manifest()
    meta = manifest["files"][ivd.MACRO_FILENAME]
    events = ivd.parse_macro_events_csv(CSV_PATH.read_text(encoding="utf-8"))
    counts = ivd.compute_macro_counts_by_year(events)

    assert meta["sha256"] == ivd.sha256_lf(CSV_PATH)
    assert meta["rows"] == len(events)
    assert meta["first_date"] == events[0]["date"]
    assert meta["last_date"] == events[-1]["date"]
    assert list(meta["counts_by_year"].keys()) == EXPECTED_YEARS
    assert meta["counts_by_year"] == counts

    urls = meta["source_urls"]
    assert any("federalreserve.gov" in u for u in urls)
    assert any("bls.gov" in u for u in urls)
    ivd.parse_strict_iso_date(meta["retrieved"], field_name="retrieved")

    notes = manifest["notes"]
    assert isinstance(notes["cancelled_fomc"], dict)
    assert isinstance(notes["rescheduled_releases"], list)


def test_macro_events_annual_counts_and_documented_exceptions() -> None:
    manifest = _load_manifest()
    events = ivd.parse_macro_events_csv(CSV_PATH.read_text(encoding="utf-8"))
    counts = ivd.compute_macro_counts_by_year(events)
    cancelled_fomc = manifest["notes"]["cancelled_fomc"]
    rescheduled = manifest["notes"]["rescheduled_releases"]

    fomc_dates = {ev["date"] for ev in events if ev["name"] == "FOMC"}
    for excluded in UNSCHEDULED_FOMC_EXCLUDED:
        assert excluded not in fomc_dates, f"unscheduled FOMC date {excluded} must be excluded"

    assert counts["2020"]["FOMC"] == 7
    assert "2020" in cancelled_fomc and str(cancelled_fomc["2020"]).strip()

    for yr in EXPECTED_YEARS:
        fomc_n = counts[yr]["FOMC"]
        if fomc_n != 8:
            assert yr in cancelled_fomc and str(cancelled_fomc[yr]).strip(), (
                f"FOMC count {fomc_n} in {yr} is != 8 and not documented in notes.cancelled_fomc"
            )

    shifted_or_cancelled_years: set[tuple[str, str]] = set()
    for entry in rescheduled:
        assert isinstance(entry, dict)
        assert entry.get("name") in ("CPI", "JOBS", "FOMC")
        if entry.get("changes_year_count"):
            for yr in entry.get("affected_years", ()):
                shifted_or_cancelled_years.add((str(yr), entry["name"]))

    for yr in EXPECTED_YEARS:
        for ev_name in ("CPI", "JOBS"):
            n = counts[yr][ev_name]
            if n != 12:
                assert (yr, ev_name) in shifted_or_cancelled_years, (
                    f"{ev_name} count {n} in {yr} is != 12 and not documented with "
                    "changes_year_count=true in notes.rescheduled_releases"
                )
