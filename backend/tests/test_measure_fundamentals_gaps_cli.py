"""scripts/measure_fundamentals_gaps.py (#1068). SEC is faked at `requests.get`.

Five symbols, one per case; every expected count below is read off `_COMPANIES`.
"""
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from app.data import edgar
from scripts import measure_fundamentals_gaps as gaps

TODAY = date(2026, 12, 23)
BACKEND = Path(__file__).resolve().parents[1]


def _facts(year: int, flows: dict, prior: dict | None = None, instants: dict | None = None) -> dict:
    def row(y, val, flow):
        out = {"form": "10-K", "fp": "FY", "end": f"{y}-12-31", "val": val,
               "filed": f"{y + 1}-02-15"}
        if flow:
            out["start"] = f"{y}-01-01"
        return out

    tags: dict = {}
    for y, values, flow in ((year, flows, True), (year - 1, prior or {}, True),
                            (year, instants or {}, False)):
        for tag, val in values.items():
            tags.setdefault(tag, {"units": {"USD": []}})["units"]["USD"].append(row(y, val, flow))
    return {"facts": {"us-gaap": tags}}


_BALANCE = {"LongTermDebt": 40, "StockholdersEquity": 80}
_CURRENT = {"AssetsCurrent": 30, "LiabilitiesCurrent": 20}

# symbol -> (cik, sic, companyfacts)
_COMPANIES = {
    # Bank: revenue only. Missing gm, om, d/e, current ratio, growth.
    "BANK": ("0000000001", "6022", _facts(2025, {"Revenues": 100, "NetIncomeLoss": 10})),
    # REIT: everything but a current ratio.
    "LAND": ("0000000002", "6798", _facts(
        2025, {"Revenues": 100, "GrossProfit": 60, "OperatingIncomeLoss": 30},
        {"Revenues": 90}, _BALANCE)),
    # Utility: no gross profit.
    "POWR": ("0000000003", "4911", _facts(
        2025, {"Revenues": 100, "OperatingIncomeLoss": 30},
        {"Revenues": 90}, {**_BALANCE, **_CURRENT})),
    # Gross profit above revenue, fiscal year ended 36 months before TODAY.
    "OLDCO": ("0000000004", "3571", _facts(
        2023, {"Revenues": 100, "GrossProfit": 166, "OperatingIncomeLoss": 30},
        {"Revenues": 90}, {**_BALANCE, **_CURRENT})),
}
# GONE is not in the ticker file: no snapshot, no SIC.
_SYMBOLS = ["BANK", "LAND", "POWR", "OLDCO", "GONE"]


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        if self.payload is None:
            raise RuntimeError("404")

    def json(self):
        return self.payload


@pytest.fixture
def sec(monkeypatch):
    """Fake SEC; returns the list of requested URLs."""
    pages = {"https://www.sec.gov/files/company_tickers.json": {
        str(i): {"ticker": s, "cik_str": int(c[0])}
        for i, (s, c) in enumerate(_COMPANIES.items())}}
    for cik, sic, facts in _COMPANIES.values():
        pages[f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"] = facts
        pages[f"https://data.sec.gov/submissions/CIK{cik}.json"] = {"sic": sic}
    calls: list[str] = []

    def fake_get(url, headers=None, timeout=None):
        calls.append(url)
        return _Response(pages.get(url))

    monkeypatch.setattr(edgar.requests, "get", fake_get)
    monkeypatch.setattr(gaps.time, "sleep", lambda s: None)
    _forget_ticker_map(monkeypatch)
    return calls


def _forget_ticker_map(monkeypatch):
    monkeypatch.setattr(edgar, "_CIK_MAP", None)
    monkeypatch.setattr(edgar, "_CIK_MAP_FAILED_AT", float("-inf"))


def _by_class(total, fin=0, reit=0, util=0, other=0):
    return {"total": total, "fin": fin, "reit": reit, "util": util, "other": other}


def test_missing_counts_per_metric_and_class(sec):
    report = gaps.measure(_SYMBOLS, today=TODAY)
    assert report["symbols"] == _by_class(5, fin=1, reit=1, util=1, other=2)
    assert report["missing"] == {
        "revenue": _by_class(1, other=1),
        "gross_margin": _by_class(3, fin=1, util=1, other=1),
        "operating_margin": _by_class(2, fin=1, other=1),
        "debt_to_equity": _by_class(2, fin=1, other=1),
        "current_ratio": _by_class(3, fin=1, reit=1, other=1),
        "revenue_growth_yoy": _by_class(2, fin=1, other=1),
    }
    assert report["no_snapshot"] == ["GONE"]
    assert report["sic_unknown"] == ["GONE"]


def test_quality_empty_high_gross_margin_and_old_fiscal_year(sec):
    report = gaps.measure(_SYMBOLS, today=TODAY)
    assert report["quality_empty"] == _by_class(2, fin=1, other=1)
    assert report["quality_empty_symbols"] == ["BANK", "GONE"]
    assert report["gross_margin_above_1"] == _by_class(1, other=1)
    assert report["gross_margin_above_1_symbols"] == ["OLDCO"]
    assert report["fiscal_year_old"] == _by_class(1, other=1)
    assert report["fiscal_year_old_symbols"] == ["OLDCO"]


@pytest.mark.parametrize("today, old", [
    (date(2027, 6, 30), 0),   # exactly 18 months after 2025-12-31
    (date(2027, 7, 1), 1),
])
def test_old_means_more_than_18_calendar_months(sec, today, old):
    assert gaps.measure(["BANK"], today=today)["fiscal_year_old"]["total"] == old


def test_reads_the_symbol_file_and_writes_the_json(sec, tmp_path, capsys):
    listed = tmp_path / "symbols.txt"
    listed.write_text("# S&P sample\nbank, land\n\nPOWR\nOLDCO GONE\nbank\n", encoding="utf-8")
    out = tmp_path / "out" / "report.json"

    assert gaps.main(["--symbols-file", str(listed), "--json", str(out),
                      "--as-of", "2026-12-23"]) == 0

    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["as_of"] == "2026-12-23"
    assert doc["symbols"]["total"] == 5
    assert doc["missing"]["gross_margin"]["total"] == 3
    text = capsys.readouterr().out
    lines = {line.split()[0]: line.split()[1:] for line in text.splitlines() if line.strip()}
    assert lines["gross_margin"] == ["3", "1", "0", "1", "1"]
    assert lines["quality_empty"] == ["2", "1", "0", "0", "1"]


def test_default_symbols_are_the_nightly_universe(monkeypatch):
    lists = {"SP500": ["AAA", "BBB"], "NDX100": ["BBB", "CCC"], "DOW30": ["AAA", "DDD"]}
    monkeypatch.setattr(gaps, "expand_universe", lambda keys: lists[keys[0]])
    assert gaps.nightly_symbols() == ["AAA", "BBB", "CCC", "DDD"]


def test_cache_dir_replays_the_same_sec_data_without_a_request(sec, tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    first = gaps.measure(_SYMBOLS, cache_dir=cache, today=TODAY)
    assert sec and list(cache.iterdir())

    sec.clear()
    _forget_ticker_map(monkeypatch)
    second = gaps.measure(_SYMBOLS, cache_dir=cache, today=TODAY)

    assert sec == []
    assert second == first


def test_without_cache_dir_nothing_is_written(sec, tmp_path, monkeypatch):
    listed = tmp_path / "symbols.txt"
    listed.write_text("BANK\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    writes: list = []
    monkeypatch.setattr(Path, "write_text", lambda *a, **k: writes.append(a))
    assert gaps.main(["--symbols-file", str(listed)]) == 0
    assert writes == []
    assert [p.name for p in tmp_path.iterdir()] == ["symbols.txt"]


def test_failed_requests_are_reported_and_not_cached(sec, tmp_path, monkeypatch):
    real_get = edgar.requests.get

    def no_facts(url, headers=None, timeout=None):
        return _Response(None) if "companyfacts" in url else real_get(url)

    monkeypatch.setattr(edgar.requests, "get", no_facts)
    cache = tmp_path / "cache"
    report = gaps.measure(["BANK"], cache_dir=cache, today=TODAY)
    assert report["failed_requests"] == 1
    assert report["no_snapshot"] == ["BANK"]
    assert not [p for p in cache.iterdir() if "companyfacts" in p.name]
    assert edgar.requests.get is no_facts    # the cache wrapper is removed again


def test_no_ticker_file_is_an_error_not_a_report_of_gaps(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(edgar.requests, "get", lambda url, **kw: _Response(None))
    _forget_ticker_map(monkeypatch)
    listed = tmp_path / "symbols.txt"
    listed.write_text("BANK\n", encoding="utf-8")
    assert gaps.main(["--symbols-file", str(listed)]) == 2
    captured = capsys.readouterr()
    assert "ticker file" in captured.err
    assert captured.out == ""


def test_never_loads_the_database_layer():
    """A fresh interpreter: the run imports neither app.database nor SQLAlchemy."""
    code = (
        "import sys\n"
        "from scripts import measure_fundamentals_gaps as g\n"
        "g.edgar.requests.get = lambda url, **kw: (_ for _ in ()).throw(RuntimeError('offline'))\n"
        "g.nightly_symbols()\n"
        "try:\n"
        "    g.measure(['AAPL'])\n"
        "except g.TickerFileUnavailable:\n"
        "    pass\n"
        "print(sorted(m for m in sys.modules if m == 'app.database' or m.startswith('sqlalchemy')))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"
