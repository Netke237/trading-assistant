"""scripts/measure_short_term_debt.py (#1116) on the committed reader fixtures. No network.

Every expected count and ratio below is hand-read from the fixture values.
"""
import json
from datetime import date
from pathlib import Path

from app.data import edgar
from scripts import measure_short_term_debt as st

FIX = Path(__file__).parent / "fixtures" / "edgar_reader"
_NAMES = {"ICE": "ice_st_debt.json", "ACN": "acn_st_debt.json", "BC": "bc_st_debt.json",
          "EMR": "emr_st_debt.json", "LEG": "leg_st_debt.json"}


def _rows(facts: dict, tag: str, *values: tuple[str, int]) -> None:
    """Add hand-made 10-K FY instant rows to a fixture."""
    units = facts["facts"]["us-gaap"].setdefault(tag, {"units": {"USD": []}})["units"]["USD"]
    units += [{"end": end, "val": val, "form": "10-K", "fp": "FY", "filed": "2026-02-01"}
              for end, val in values]


def _cache(tmp_path: Path) -> Path:
    """The fixtures as `measure_fundamentals_gaps.py --cache-dir` would have written them."""
    cache = tmp_path / "cache"
    cache.mkdir()
    tickers = {}
    for n, (symbol, name) in enumerate({**_NAMES, "GONE": None}.items()):
        if name is None:   # in the ticker file, but its CompanyFacts file is not cached
            tickers[str(n)] = {"ticker": symbol, "cik_str": 999}
            continue
        facts = json.loads((FIX / name).read_text(encoding="utf-8"))
        tickers[str(n)] = {"ticker": symbol, "cik_str": facts["cik"]}
        if symbol == "ICE":   # an older year (counted) and one before 2021 (not counted)
            _rows(facts, "LongTermDebtNoncurrent", ("2023-12-31", 100), ("2020-12-31", 100))
            _rows(facts, st.COMBINED_TAG, ("2023-12-31", 150), ("2020-12-31", 100))
        if symbol == "EMR":
            _rows(facts, "StockholdersEquity", ("2025-09-30", 20_000_000_000))
        if symbol == "ACN":
            _rows(facts, "StockholdersEquity", ("2024-08-31", 28_000_000_000))
        (cache / f"data.sec.gov_api_xbrl_companyfacts_CIK{facts['cik']:010d}.json").write_text(
            json.dumps(facts), encoding="utf-8")
    (cache / "www.sec.gov_files_company_tickers.json").write_text(
        json.dumps(tickers), encoding="utf-8")
    return cache


def test_table_and_band_crossings_from_a_cache_dir_without_a_request(
        tmp_path, monkeypatch, capsys):
    def no_network(*args, **kwargs):
        raise AssertionError("network request")

    monkeypatch.setattr(edgar.requests, "get", no_network)
    cache = _cache(tmp_path)
    before = sorted(p.name for p in cache.iterdir())

    report = st.measure(["ICE", "ACN", "BC", "EMR", "GONE", "NOPE"], cache)

    # (within 1%, over by >5%, under by >5%); LEG is cached but not asked for.
    assert report["newest"] == {"n": 3, "rules": {
        "Long-term only (today)": (2, 0, 1),
        "+ ShortTermBorrowings": (1, 1, 1),
        "+ CommercialPaper": (0, 1, 0),
        "+ larger of the two": (0, 2, 0),
        "+ STB minus current maturities": (2, 0, 1),
        "+ DebtCurrent minus maturities (rejected)": (3, 0, 0),
        "reader": (3, 0, 0),
    }}
    assert report["every"]["n"] == 4   # ICE 2023 too (150 tagged, 100 read)
    assert report["every"]["rules"]["Long-term only (today)"] == (2, 0, 2)
    assert report["not_cached"] == ["GONE"]
    assert report["unmapped"] == ["NOPE"]
    # ACN changes within a band. EMR: 8,924M -> 13,116M over equity 20,000M crosses 0.5.
    assert report["changed"] == [{
        "symbol": "ACN", "end": date(2024, 8, 31),
        "long_term": 78_628_000, "reader": 1_024_857_000,
        "de_before": 0.0028, "de_after": 0.0366, "band_before": "Low", "band_after": "Low",
    }, {
        "symbol": "EMR", "end": date(2025, 9, 30),
        "long_term": 8_924_000_000, "reader": 13_116_000_000,
        "de_before": 0.4462, "de_after": 0.6558, "band_before": "Low", "band_after": "Medium",
    }]
    # The scorer's inclusive boundaries, and no band on negative equity.
    assert [st.band(de, 1) for de in (0.5, 0.51, 1.99, 2.0)] == ["Low", "Medium", "Medium", "High"]
    assert st.band(-1.0, -1) is None

    symbols = tmp_path / "symbols.txt"
    symbols.write_text("ICE ACN BC EMR\n", encoding="utf-8")
    assert st.main(["--cache-dir", str(cache), "--symbols-file", str(symbols)]) == 0
    out = capsys.readouterr().out
    assert "| reader | 3 | 0 | 0 |" in out
    assert "crosses a scoring band (1)" in out
    assert "| EMR | 2025-09-30 | 8,924 | 13,116 | 0.45 | 0.66 | Low -> Medium |" in out
    assert sorted(p.name for p in cache.iterdir()) == before   # read-only

    (cache / "www.sec.gov_files_company_tickers.json").unlink()
    assert st.main(["--cache-dir", str(cache), "--symbols-file", str(symbols)]) == 2
