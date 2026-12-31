"""ADOPT-NESTED-VARIANT-PARAMS (#1109): mean_reversion_multi's dotted tuner keys are stored nested,
which is the form a scan reads.

Runs on a temp copy of the REAL backend ``app/``, ``scripts/`` and ``config/`` so the published
evidence is fresh. Only the copy is ever written; the live config is never touched.
"""
from __future__ import annotations

import shutil

import pytest
import yaml
from fastapi.testclient import TestClient

from app.main import app
from app.routers.stock_scan import StockScanRequest, _merge_strategy_params, _multi_params
from app.services import cell_adopt
from app.services import horizon_verdicts as hv
from app.services import strategy_param_store as store
from app.services.horizon_tuning.walk_forward_cell import combo_params

BASE = "/api/stocks/horizon-cells"
MULTI = "mean_reversion_multi"
MULTI_CELLS = [(MULTI, "Bullish", h) for h in ("Quarterly", "SemiAnnual", "Annual")]
PASSING = sorted(k for k, c in hv.load_cells(hv.BACKEND_ROOT / hv.VERDICTS_RELPATH).items()
                 if c["passes_bar"])


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    dst = tmp_path_factory.mktemp("real_backend") / "backend"
    for part in ("app", "scripts", "config"):
        shutil.copytree(hv.BACKEND_ROOT / part, dst / part,
                        ignore=shutil.ignore_patterns("__pycache__", "*.bak.*"))
    return dst


@pytest.fixture()
def env(template, tmp_path, monkeypatch):
    root = tmp_path / "backend"
    shutil.copytree(template, root)
    cfg = root / hv.PARAMS_RELPATH
    monkeypatch.setattr(store, "CFG", cfg)
    monkeypatch.setattr(cell_adopt, "ROOT", root)
    monkeypatch.setattr(store, "_CACHE", None)
    return root, cfg


@pytest.fixture()
def client():
    return TestClient(app)


def url(cell):
    return f"{BASE}/{cell[0]}/{cell[1]}/{cell[2]}"


def verdict_of(client, cell):
    return client.get(url(cell)).json()["cell_verdict"]


def adopt(client, cell):
    got = client.get(url(cell)).json()
    return client.post(f"{url(cell)}/adopt",
                       json={"evidence_sha256": got["cell_verdict"]["evidence_ref"]["evidence_sha256"],
                             "expected_state_version": got["state_version"]})


def scan_request(strategy, horizon):
    return StockScanRequest(universe=["AAPL"], direction="Bullish", horizon="Position",
                            strategy=strategy, params_horizon=horizon)


def final_params(root, cell):
    return hv.load_cells(root / hv.VERDICTS_RELPATH)[cell]["final_params"]


def edit_config(cfg, mutate):
    doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    mutate(doc["strategies"][MULTI]["active"]["bullish"])
    cfg.write_text(yaml.safe_dump(doc), encoding="utf-8")
    store._CACHE = None


def publish(root, cell, params):
    """Replace one cell's validated parameters in the copied verdict file."""
    p = root / hv.VERDICTS_RELPATH
    doc = yaml.safe_load(p.read_text(encoding="utf-8"))
    row = next(c for c in doc["cells"] if (c["strategy"], c["direction"], c["horizon"]) == cell)
    row["final_params"] = params
    row["final_params_hash"] = hv.final_params_hash(params)
    p.write_text(yaml.safe_dump(doc), encoding="utf-8")


def test_every_passing_cell_adopts_and_a_scan_uses_the_tuners_settings(env, client):
    root, cfg = env
    assert len(PASSING) == 19
    for cell in PASSING:
        strategy, direction, horizon = cell
        r = adopt(client, cell)
        assert r.status_code == 200, (cell, r.json())
        assert r.json()["cell_verdict"]["state"] == hv.ADOPTED, (cell, r.json())
        tuned = combo_params(strategy, direction, final_params(root, cell))
        if strategy == MULTI:
            assert _multi_params(scan_request(strategy, horizon)) == tuned, cell
        else:
            assert _merge_strategy_params(strategy, direction, {}, horizon) \
                == {**store.get_exit(strategy), **tuned}, cell
    assert {c: verdict_of(client, c)["state"] for c in PASSING} == {c: hv.ADOPTED for c in PASSING}


@pytest.mark.parametrize("cell", MULTI_CELLS)
def test_a_multi_scan_runs_the_tuned_rsi_and_vwap_settings(env, client, cell):
    assert adopt(client, cell).status_code == 200
    vp = _multi_params(scan_request(MULTI, cell[2]))["variant_params"]
    assert vp["mean_reversion_rsi"]["rsi_oversold"] == 40
    assert vp["mean_reversion_vwap_daily"]["vwap_lookback"] == 50
    assert vp["mean_reversion_vwap_daily"]["vwap_deviation_pct"] == 0.03


def _hand_edit_nested(block):
    block["Annual"]["variant_params"]["mean_reversion_rsi"]["rsi_oversold"] = 35


def _drop_tuned_variant(block):
    block["variants"] = ["mean_reversion_bb", "mean_reversion_vwap_daily"]


@pytest.mark.parametrize("mutate", [_hand_edit_nested, _drop_tuned_variant])
def test_a_later_change_to_what_a_scan_reads_is_a_params_mismatch(env, client, mutate):
    root, cfg = env
    cell = (MULTI, "Bullish", "Annual")
    assert adopt(client, cell).json()["cell_verdict"]["state"] == hv.ADOPTED
    edit_config(cfg, mutate)
    assert verdict_of(client, cell)["reason"] == hv.PARAMS_MISMATCH


def test_a_stored_block_in_the_dotted_form_is_a_params_mismatch(env, client):
    root, cfg = env
    cell = (MULTI, "Bullish", "Annual")
    assert adopt(client, cell).json()["cell_verdict"]["state"] == hv.ADOPTED
    dotted = final_params(root, cell)
    edit_config(cfg, lambda block: block.__setitem__("Annual", dict(dotted)))
    assert verdict_of(client, cell)["reason"] == hv.PARAMS_MISMATCH


@pytest.mark.parametrize("strategy,params,named", [
    (MULTI, {"mean_reversion_foo.x": 1}, "mean_reversion_foo.x"),
    (MULTI, {"pullback_ema.tolerance": 0.05}, "pullback_ema.tolerance"),
    (MULTI, {"variants": ["mean_reversion_rsi"], "mean_reversion_bb.bb_std": 2.0}, "mean_reversion_bb.bb_std"),
    (MULTI, {"variants": ["mean_reversion_vwap"], "mean_reversion_vwap.vwap_dev_pct": 1.0},
     "mean_reversion_vwap.vwap_dev_pct, variants"),
    (MULTI, {"mean_reversion_rsi.rsi_oversld": 40}, "mean_reversion_rsi.rsi_oversld"),
    (MULTI, {"mean_reversion_rsi.direction": "Bearish"}, "mean_reversion_rsi.direction"),
    (MULTI, {"mean_reversion_rsi.bars": 1}, "mean_reversion_rsi.bars"),
    (MULTI, {"mean_reversion_rsi.rsi_oversold.x": 1}, "mean_reversion_rsi.rsi_oversold.x"),
    (MULTI, {"rsi_oversold": 40}, "rsi_oversold"),
    (MULTI, {"variant_params": {"mean_reversion_rsi": {"rsi_oversold": 40}}}, "variant_params"),
    ("pullback_ema", {"mean_reversion_rsi.rsi_oversold": 40}, "mean_reversion_rsi.rsi_oversold"),
    (MULTI, {"variants": ["mean_reversion_rsi", "mean_reversion_foo"], "min_confirmations": 1}, "variants"),
    (MULTI, {"variants": ["mean_reversion_rsi", "mean_reversion_vwap"], "min_confirmations": 1}, "variants"),
    (MULTI, {"variants": "mean_reversion_rsi"}, "variants"),
])
def test_a_setting_a_scan_would_ignore_is_refused_and_nothing_is_written(env, client, strategy, params, named):
    root, cfg = env
    cell = (strategy, "Bullish", "Annual")
    publish(root, cell, params)
    before = cfg.read_bytes()
    r = adopt(client, cell)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "params_not_applied", r.json()
    assert r.json()["detail"]["message"].endswith(f": {named}")
    assert cfg.read_bytes() == before


def test_a_tuned_variant_list_in_the_params_decides_which_keys_apply(env, client):
    root, cfg = env
    cell = (MULTI, "Bullish", "Annual")
    publish(root, cell, {"variants": ["pullback_ema"], "min_confirmations": 1, "pullback_ema.tolerance": 0.05})
    r = adopt(client, cell)
    assert r.status_code == 200 and r.json()["cell_verdict"]["state"] == hv.ADOPTED, r.json()
    shape = _multi_params(scan_request(MULTI, "Annual"))
    assert shape["variants"] == ["pullback_ema"]
    assert shape["variant_params"]["pullback_ema"]["tolerance"] == 0.05


def test_the_published_evidence_stays_fresh_for_every_cell():
    cells = hv.load_cells(hv.BACKEND_ROOT / hv.VERDICTS_RELPATH)
    assert len(cells) == 60
    assert {k: hv.stale_members(c, hv.BACKEND_ROOT) for k, c in cells.items()} == {k: [] for k in cells}
