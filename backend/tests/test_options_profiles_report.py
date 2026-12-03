"""Tests for the verdict registry, report writers and CLI of
backend/scripts/options_profiles_offline_study.py (OPTIONS-PROFILES-MEASURE, T3).

Synthetic, deterministic data only: no database, no network. Output goes to tmp_path.
"""
from __future__ import annotations

import copy
import json
import math
import random
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import options_profiles_offline_study as ops  # noqa: E402

import datetime as dt  # noqa: E402


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def gen_rows(seed, n, start=dt.date(2021, 1, 4), drift=0.0004):
    rng = random.Random(seed)
    d, px, rows = start, 100.0, []
    while len(rows) < n:
        if d.weekday() < 5:
            c = px * (1 + rng.gauss(drift, 0.012))
            rows.append({"date": d.isoformat(), "open": px,
                         "high": max(px, c) * (1 + abs(rng.gauss(0, 0.004))),
                         "low": min(px, c) * (1 - abs(rng.gauss(0, 0.004))),
                         "close": c, "volume": 1_000_000})
            px = c
        d += dt.timedelta(days=1)
    return rows


@pytest.fixture(scope="module")
def profiles():
    return ops.load_profiles()


@pytest.fixture(scope="module")
def study(profiles):
    raw = {"SPY": gen_rows(1, 700)}
    for i in range(3):
        raw[f"S{i}"] = gen_rows(10 + i, 700)
    universe, spy, _ = ops.build_universe(raw, max_symbols=0, min_bars=500)
    return ops.run_study(
        universe, spy, profiles, ops.load_thresholds(), vix=ops.load_vix(),
        strides={"Intraday": 60, "Swing": 60, "SemiAnnual": 100}, source="fixture")


def fake_sweep(n_sel=500, n_held=100, no_effect=False, cap=None, verdict=None, winner="40",
               iv_modelled=False):
    verdict = verdict or ops.VERDICT_CANDIDATE
    return {
        "name": "x", "current": "20", "no_effect": no_effect, "verdict_cap": cap,
        "iv_modelled": iv_modelled, "winner": winner, "verdict": verdict,
        "recommendation": {"value": winner} if verdict == ops.VERDICT_CANDIDATE else None,
        "plateau": {"ok": True, "edge": False, "neighbours": []},
        "points": {"20": {"selection": {"n": n_sel, "diff": 0.0, "se": None},
                          "heldout": {"n": n_held, "diff": 0.0, "se": None}, "is_current": True},
                   "40": {"selection": {"n": n_sel, "diff": 1.0, "se": 0.1},
                          "heldout": {"n": n_held, "diff": 1.0, "se": 0.1},
                          "is_current": False}},
    }


def fake_shortlist(sel_dates=500, held_dates=40, diff_sel=0.5, diff_held=0.5, se=0.2,
                   held_thin=False, sel_thin=False):
    def part(n, diff, thin):
        c = {"n_a": 100, "n_b": 100, "diff_of_means": diff, "se_date_clustered": se}
        return {"dates_with_arms": n, "thin": thin,
                "comparisons": {"top10_vs_rank11_20": c, "top10_vs_top20": c}}
    return {"dates_ge_20": sel_dates + held_dates, "candidate_dates": sel_dates + held_dates,
            "selection": part(sel_dates, diff_sel, sel_thin),
            "heldout": part(held_dates, diff_held, held_thin)}


ADVERSARIAL = [
    None,
    {},
    {"sweep": fake_sweep(10**6, 10**6)},
    {"sweep": fake_sweep(10**6, 10**6, verdict=ops.VERDICT_NONE)},
    {"sweep": fake_sweep(10**6, 10**6), "shortlist": fake_shortlist(10**6, 10**6)},
    {"shortlist": fake_shortlist(10**6, 10**6)},
    {"sweep": fake_sweep(10**6, 10**6), "iv_modelled": False, "measurable": True,
     "status": "measured"},
]


# ---------------------------------------------------------------------------
# Registry coverage
# ---------------------------------------------------------------------------

def test_every_profile_key_is_in_the_registry(profiles):
    ids = {d["id"] for d in ops.REGISTRY_DEFS}
    uncovered = []
    for p in profiles:
        for key in ops._flatten(p):
            item = ops.registry_item_for_key(key)
            if item is None or item not in ids:
                uncovered.append(key)
    assert uncovered == []


def test_an_unknown_profile_key_is_reported_uncovered():
    assert ops.registry_item_for_key("scanSettings.someNewKnob") is None
    assert ops.registry_item_for_key("scanOverrides.some_new_override") is None


def test_registry_ids_are_unique_and_kinds_valid():
    ids = [d["id"] for d in ops.REGISTRY_DEFS]
    assert len(ids) == len(set(ids))
    assert {d["kind"] for d in ops.REGISTRY_DEFS} <= {
        "underlying", "iv_path", "score_floor", "shortlist", "judgement", "structural"}
    needed = {"hold_bounds", "dte_multiplier", "dte_band", "delta_hard", "delta_preferred",
              "min_stock_score", "direction_conviction", "atr_target_stop",
              "stop_premium_fraction", "iv_abs_thresholds", "max_iv_abs", "iv_rank_thresholds",
              "event_windows", "liquidity", "shortlist_cap", "fundamentals_gate",
              "confidence_gate", "spreads_block", "universe"}
    assert needed <= set(ids)


# ---------------------------------------------------------------------------
# Status rules
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("item", ops.REGISTRY_DEFS, ids=lambda d: d["id"])
@pytest.mark.parametrize("ev", ADVERSARIAL)
def test_unmeasurable_item_is_never_measured(item, ev):
    status, reason = ops.assign_status(item, copy.deepcopy(ev))
    assert status in ("measured", "thin", "judgement-only")
    assert reason
    kind = item["kind"]
    if kind in ("judgement", "structural"):
        assert status == "judgement-only"
    if kind in ("iv_path", "score_floor"):
        assert status == "thin"
    if status == "measured":
        assert kind in ("underlying", "shortlist")


def test_iv_path_reason_text():
    item = next(d for d in ops.REGISTRY_DEFS if d["id"] == "delta_preferred")
    status, reason = ops.assign_status(item, {"sweep": fake_sweep(10**6, 10**6)})
    assert status == "thin"
    assert reason == "IV modelled from realised vol, no option data"


def test_judgement_reasons_come_from_the_registry():
    for d in ops.REGISTRY_DEFS:
        if d["kind"] == "judgement":
            assert d["judgement_reason"], d["id"]
    liq = next(d for d in ops.REGISTRY_DEFS if d["id"] == "liquidity")
    assert "bid/ask" in ops.assign_status(liq, None)[1]


def under():
    return next(d for d in ops.REGISTRY_DEFS if d["id"] == "direction_conviction")


def test_underlying_measured_needs_n_heldout_and_effect():
    assert ops.assign_status(under(), {"sweep": fake_sweep()})[0] == "measured"
    assert ops.assign_status(under(), {"sweep": fake_sweep(n_sel=299)})[0] == "thin"
    assert ops.assign_status(under(), {"sweep": fake_sweep(n_held=59)})[0] == "thin"
    assert ops.assign_status(under(), {"sweep": fake_sweep(no_effect=True)})[0] == "thin"
    assert ops.assign_status(under(), {"sweep": fake_sweep(cap="thin")})[0] == "thin"
    assert ops.assign_status(under(), {"sweep": None})[0] == "thin"
    assert ops.assign_status(under(), None)[0] == "thin"


def test_hold_bounds_without_a_sweep_are_thin():
    item = next(d for d in ops.REGISTRY_DEFS if d["id"] == "hold_bounds")
    status, reason = ops.assign_status(item, {"sweep": fake_sweep(10**6, 10**6)})
    assert status == "thin" and "no hold-bound sweep" in reason


def test_min_stock_score_is_capped_at_thin():
    item = next(d for d in ops.REGISTRY_DEFS if d["id"] == "min_stock_score")
    status, reason = ops.assign_status(item, {"sweep": fake_sweep(10**6, 10**6)})
    assert status == "thin" and "score" in reason


def sl_item():
    return next(d for d in ops.REGISTRY_DEFS if d["id"] == "shortlist_cap")


def test_shortlist_cap_status_needs_per_partition_dates_and_unthin_heldout():
    it = sl_item()
    assert ops.assign_status(it, {"shortlist": fake_shortlist(60, 20)})[0] == "measured"
    assert ops.assign_status(it, {"shortlist": fake_shortlist(59, 20)})[0] == "thin"
    assert ops.assign_status(it, {"shortlist": fake_shortlist(60, 19)})[0] == "thin"
    assert ops.assign_status(it, {"shortlist": fake_shortlist(500, 40, held_thin=True)})[0] \
        == "thin"
    assert ops.assign_status(it, {"shortlist": fake_shortlist(500, 40, sel_thin=True)})[0] \
        == "thin"
    # global dates_ge_20 alone is never enough
    sl = fake_shortlist(5, 5)
    sl["dates_ge_20"] = 10**6
    assert ops.assign_status(it, {"shortlist": sl})[0] == "thin"
    # no reported difference -> thin
    sl = fake_shortlist()
    sl["heldout"]["comparisons"]["top10_vs_rank11_20"]["diff_of_means"] = None
    assert ops.assign_status(it, {"shortlist": sl})[0] == "thin"
    assert ops.assign_status(it, None)[0] == "thin"


def test_shortlist_keep_only_when_top10_not_significantly_worse():
    it = sl_item()
    good = {"shortlist": fake_shortlist()}
    assert ops.recommend(it, ops.assign_status(it, good)[0], good) == "keep"
    # top-10 clearly worse than ranks 11-20 in the selection partition
    bad = {"shortlist": fake_shortlist(diff_sel=-1.0, se=0.2)}
    assert ops.assign_status(it, bad)[0] == "measured"
    assert ops.recommend(it, "measured", bad) == "no evidence to change"
    bad_h = {"shortlist": fake_shortlist(diff_held=-1.0, se=0.2)}
    assert ops.recommend(it, "measured", bad_h) == "no evidence to change"
    # within noise stays keep
    noise = {"shortlist": fake_shortlist(diff_sel=-0.1, diff_held=-0.1, se=0.2)}
    assert ops.recommend(it, "measured", noise) == "keep"
    # never a candidate change
    for ev in (good, bad, bad_h, noise):
        assert ops.recommend(it, "measured", ev) != "candidate change, held-out confirmed"
    assert ops.recommend(it, "thin", good) == "no evidence to change"


def test_recommendation_rules():
    u, j = under(), next(d for d in ops.REGISTRY_DEFS if d["id"] == "liquidity")
    iv = next(d for d in ops.REGISTRY_DEFS if d["id"] == "delta_preferred")
    cand = {"sweep": fake_sweep()}
    st = ops.assign_status(u, cand)[0]
    assert ops.recommend(u, st, cand) == "candidate change, held-out confirmed"
    none = {"sweep": fake_sweep(verdict=ops.VERDICT_NONE)}
    assert ops.recommend(u, ops.assign_status(u, none)[0], none) == "keep"
    peak = {"sweep": fake_sweep(verdict=ops.VERDICT_PEAK)}
    assert ops.recommend(u, ops.assign_status(u, peak)[0], peak) == "keep"
    # thin never carries a candidate change, even if the sweep says so
    assert ops.recommend(iv, "thin", cand) == "no evidence to change"
    thin_u = {"sweep": fake_sweep(n_held=10)}
    assert ops.recommend(u, ops.assign_status(u, thin_u)[0], thin_u) == "no evidence to change"
    assert ops.recommend(j, "judgement-only", cand) == "judgement-only: Kenneth decides"
    # a measured status handed in for a judgement item cannot yield a candidate either
    assert ops.recommend(j, "measured", cand) == "judgement-only: Kenneth decides"
    assert ops.recommend(iv, "measured", cand) == "no evidence to change"


# ---------------------------------------------------------------------------
# Registry values come from the real sources
# ---------------------------------------------------------------------------

def test_registry_rows_read_current_values_from_sources(profiles):
    rows = ops.build_registry_rows(profiles)
    by = {}
    for r in rows:
        by.setdefault(r["item"], []).append(r)
    assert by["min_stock_score"][0]["current"] == ops.load_min_stock_score() == 45
    sp = {r["horizon"]: r["current"] for r in by["stop_premium_fraction"]}
    assert sp == {"Intraday": 0.8, "Swing": 0.7, "SemiAnnual": 0.6}
    assert by["max_iv_abs"][0]["current"] == 70.0
    iv = {r["horizon"]: r["current"] for r in by["iv_abs_thresholds"]}
    assert iv["Swing"] == {"pass_max": 34, "caution_max": 55}
    assert iv["SemiAnnual"] == {"pass_max": 44, "caution_max": 65}
    assert iv["Intraday"] == {"pass_max": None, "caution_max": None}
    band = {r["horizon"]: r["current"] for r in by["dte_band"]}
    assert band["Swing"] == {"min_dte": 36, "max_dte": 71}
    assert band["SemiAnnual"] == {"min_dte": 180, "max_dte": 215}
    assert band["Intraday"] == {"min_dte": 23, "max_dte": 58}
    hold = {r["horizon"]: r["current"] for r in by["hold_bounds"]}
    assert hold["SemiAnnual"] == {"holdMin": 90, "holdMax": 105}
    assert by["delta_hard"][0]["current"] == {"min_delta": 0.2, "max_delta": 0.85}
    assert by["delta_preferred"][0]["current"] == {"min": 0.3, "max": 0.7}
    ev = {r["horizon"]: r["current"] for r in by["event_windows"]}
    assert ev["SemiAnnual"] == {"event_reject_days": 7, "event_caution_days": 30}
    assert ev["Swing"] is None or ev["Swing"] == {}
    cap = {(r["horizon"], r["direction"], r["tier"]): r["current"] for r in by["shortlist_cap"]}
    assert cap[("Swing", "Bullish", "Loose")] == 20
    assert cap[("Swing", "Bearish", "Baseline")] == 10
    assert cap[("SemiAnnual", "Bullish", "Restrictive")] == 10
    liq = {(r["horizon"], r["tier"]): r["current"] for r in by["liquidity"]}
    assert liq[("Swing", "Restrictive")]["min_open_interest"] == 1000
    assert liq[("SemiAnnual", "Restrictive")]["min_volume"] == 50
    assert len(by["direction_conviction"]) == 6
    fl = {(r["horizon"], r["direction"]): r["current"] for r in by["direction_conviction"]}
    assert fl[("Swing", "Bullish")] == 30 and fl[("Intraday", "Bearish")] is None
    atr = {(r["horizon"], r["direction"]): r["current"] for r in by["atr_target_stop"]}
    assert atr[("Swing", "Bullish")] == {"target": 3, "stop": 1.5}
    assert atr[("SemiAnnual", "Bearish")] == {"target": 2.5, "stop": 1.5}


# ---------------------------------------------------------------------------
# Study -> verdicts
# ---------------------------------------------------------------------------

def test_study_carries_verdicts_and_source(study):
    assert study["meta"]["source"] == "fixture"
    rows = study["verdicts"]
    assert rows and {"item", "id", "status", "reason", "recommendation", "evidence",
                     "current"} <= set(rows[0])
    ids = {d["id"] for d in ops.REGISTRY_DEFS if d["kind"] != "structural"}
    assert {r["item"] for r in rows} == ids
    for r in rows:
        kind = next(d["kind"] for d in ops.REGISTRY_DEFS if d["id"] == r["item"])
        if kind in ("judgement",):
            assert r["status"] == "judgement-only"
        if kind in ("iv_path", "score_floor"):
            assert r["status"] == "thin"
        if r["status"] == "judgement-only":
            assert r["recommendation"] == "judgement-only: Kenneth decides"
        assert r["evidence"]
    assert study["meta"]["limits"] == ops.LIMITS


def test_synthetic_fixture_run_has_no_measured_with_tiny_n(study):
    # 3 symbols, a handful of dates: n >= 300 can never be reached
    assert not [r for r in study["verdicts"] if r["status"] == "measured"]


# ---------------------------------------------------------------------------
# Report writers
# ---------------------------------------------------------------------------

def read_all(d: Path):
    return {p.name: p.read_bytes() for p in sorted(d.iterdir())}


def test_write_outputs_files_and_header(study, tmp_path):
    paths = ops.write_outputs(study, tmp_path / "o")
    names = sorted(p.name for p in paths)
    assert names == ["LIMITS.md", "per-tier-table.md", "results.json", "sweeps.md",
                     "verdicts.md"]
    out = tmp_path / "o"
    for n in ("LIMITS.md", "per-tier-table.md", "sweeps.md", "verdicts.md"):
        assert (out / n).read_text(encoding="utf-8").splitlines()[0] == "FIXTURE - NOT EVIDENCE"
    doc = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert doc["meta"]["source"] == "fixture"
    assert doc["verdicts"]
    real = copy.deepcopy(study)
    real["meta"]["source"] = "real"
    ops.write_outputs(real, tmp_path / "r")
    for n in ("LIMITS.md", "per-tier-table.md", "sweeps.md", "verdicts.md"):
        assert (tmp_path / "r" / n).read_text(encoding="utf-8").splitlines()[0] == "REAL DATA"


def test_write_outputs_is_byte_identical_on_rerun(study, tmp_path):
    ops.write_outputs(study, tmp_path / "a")
    ops.write_outputs(copy.deepcopy(study), tmp_path / "b")
    a, b = read_all(tmp_path / "a"), read_all(tmp_path / "b")
    assert a.keys() == b.keys() and a == b
    assert all(b"\r" not in v for v in a.values())


def test_limits_md_covers_plan_2_6(study, tmp_path):
    ops.write_outputs(study, tmp_path)
    text = (tmp_path / "LIMITS.md").read_text(encoding="utf-8").lower()
    for phrase in ("bid/ask", "iv crush", "earnings", "skew", "dividends", "modelled",
                   "stop-first", "calendar", "survivorship", "event rule", "continuous",
                   "regime", "#189"):
        assert phrase in text, phrase


def test_per_tier_table_has_all_18_profiles_side_by_side(study, profiles, tmp_path):
    ops.write_outputs(study, tmp_path)
    text = (tmp_path / "per-tier-table.md").read_text(encoding="utf-8")
    for p in profiles:
        assert p["name"].replace("_Bullish", "").replace("_Bearish", "") in text
    assert "Bullish" in text and "Bearish" in text
    assert ops.TIER_EFFECT_TEXT in text
    # one row per horizon + tier (9), carrying both directions
    rows = [ln for ln in text.splitlines() if ln.startswith("| Intraday | ")
            or ln.startswith("| Swing | ") or ln.startswith("| SemiAnnual | ")]
    assert len(rows) == 9


def test_verdicts_md_has_evidence_and_position_note(study, tmp_path):
    ops.write_outputs(study, tmp_path)
    text = (tmp_path / "verdicts.md").read_text(encoding="utf-8")
    assert "results.json" in text and "sweeps.md" in text
    for term in ("Position", "Quarterly", "Annual", "recommendation only"):
        assert term in text
    assert "judgement-only: Kenneth decides" in text
    assert "thin" in text


def test_sweeps_md_sections(study, tmp_path):
    ops.write_outputs(study, tmp_path)
    text = (tmp_path / "sweeps.md").read_text(encoding="utf-8").lower()
    for term in ("plateau", "held-out", "ablation", "vix", "stop-premium", "fixed-k",
                 "shortlist"):
        assert term in text, term


def test_safe_write_refuses_paths_outside_out(tmp_path):
    out = tmp_path / "o"
    out.mkdir()
    for bad in ("../x.txt", "a/b.txt", "..", "/abs.txt", "C:\\x.txt"):
        with pytest.raises(ValueError):
            ops._safe_write(out, bad, "x")
    assert not (tmp_path / "x.txt").exists()
    ops._safe_write(out, "ok.txt", "a\nb\n")
    assert (out / "ok.txt").read_bytes() == b"a\nb\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def test_cli_writes_directory_and_keeps_stdout_clean(tmp_path, monkeypatch, capsys):
    raw = [{"symbol": "SPY", "bars": gen_rows(1, 650)},
           {"symbol": "S0", "bars": gen_rows(10, 650)}]
    f = tmp_path / "bars.json"
    f.write_text(json.dumps(raw))
    out = tmp_path / "out"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    rc = ops.main(["--bars-json", str(f), "--vix-dir", str(ops.DEFAULT_VIX_DIR),
                   "--min-bars", "500", "--max-symbols", "0",
                   "--stride", "Intraday=60", "--stride", "Swing=60",
                   "--stride", "SemiAnnual=100", "--out", str(out)])
    assert rc == 0
    cap = capsys.readouterr()
    assert cap.out == ""
    assert "walking" in cap.err
    assert sorted(p.name for p in out.iterdir()) == [
        "LIMITS.md", "per-tier-table.md", "results.json", "sweeps.md", "verdicts.md"]
    doc = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert doc["meta"]["source"] == "fixture" and len(doc["per_tier_table"]) == 18
    assert (out / "verdicts.md").read_text(encoding="utf-8").startswith("FIXTURE - NOT EVIDENCE")


def test_cli_requires_out_and_source(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert ops.main([]) == 2
    f = tmp_path / "b.json"
    f.write_text("[]")
    assert ops.main(["--bars-json", str(f)]) == 2
    assert "--out" in capsys.readouterr().err


def test_cli_refuses_out_that_is_a_file(tmp_path, monkeypatch, capsys):
    f = tmp_path / "b.json"
    f.write_text("[]")
    target = tmp_path / "afile"
    target.write_text("x")
    assert ops.main(["--bars-json", str(f), "--out", str(target)]) == 2
    assert target.read_text() == "x"


def test_cli_db_url_env_never_printed(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MY_DSN", "postgresql://u:topsecret@h/db")

    def boom(*a, **k):
        raise RuntimeError("no db in tests")

    monkeypatch.setattr(ops, "read_bars_db", boom)
    with pytest.raises(RuntimeError):
        ops.main(["--db-url-env", "MY_DSN", "--out", str(tmp_path / "o")])
    cap = capsys.readouterr()
    assert "topsecret" not in cap.out + cap.err


# ---------------------------------------------------------------------------
# Modelled-IV sweeps can never back `measured`
# ---------------------------------------------------------------------------

SWEEP_ITEMS = [d for d in ops.REGISTRY_DEFS if d.get("sweep")]


@pytest.mark.parametrize("item", SWEEP_ITEMS, ids=lambda d: d["id"])
def test_iv_modelled_sweep_is_never_measured(item):
    status, reason = ops.assign_status(item, {"sweep": fake_sweep(10**6, 10**6,
                                                                  iv_modelled=True)})
    assert status != "measured"
    if item["kind"] == "underlying":
        assert reason == "sweep metric passes through modelled IV (option-proxy return)"


def test_atr_target_stop_is_thin_even_with_perfect_sweep():
    item = next(d for d in ops.REGISTRY_DEFS if d["id"] == "atr_target_stop")
    assert ops.assign_status(item, {"sweep": fake_sweep(10**6, 10**6, iv_modelled=True)})[0]         == "thin"


def test_trend_floor_reads_only_the_underlying_sweep():
    item = next(d for d in ops.REGISTRY_DEFS if d["id"] == "direction_conviction")
    assert item["sweep"] == ["trend_floor_underlying"]
    assert ops.assign_status(item, {"sweep": fake_sweep()})[0] == "measured"


def test_study_has_underlying_trend_sweep_and_proxy_one_is_supplementary(study):
    for label, g in study["groups"].items():
        sw = g["proxy"]["sweeps"]
        assert sw["trend_floor_underlying"]["iv_modelled"] is False
        assert sw["trend_floor_underlying"]["metric"] == "fwd_atr"
        assert sw["trend_floor"]["iv_modelled"] is True
        assert sw["trend_floor"]["metric"] == "opt_ret"
        assert sw["atr"]["iv_modelled"] is True
    row = next(r for r in study["verdicts"] if r["id"] == "direction_conviction|Swing|Bullish")
    assert row["sweep"] == "trend_floor_underlying"


def test_shortlist_study_heldout_thin_uses_its_own_minimum():
    assert ops.SHORTLIST_MIN_DATES_HELDOUT == 20 < ops.SHORTLIST_MIN_DATES == 60
