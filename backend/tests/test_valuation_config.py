"""T1 (#902): valuation.yaml loader validates on load; no silent defaults."""
import copy
import shutil

import pytest
import yaml

from app.services import config_loader

REQUIRED = ("windows_years", "min_bars", "max_multiple_factor", "k", "iqr_divisor",
            "max_eps_stale_days", "ttl_hours", "split_cache_ttl_days",
            "stretched_percentile", "max_ttm_span_days")


@pytest.fixture
def shipped() -> dict:
    config_loader.load_valuation_cfg.cache_clear()
    cfg = copy.deepcopy(config_loader.load_valuation_cfg())
    config_loader.load_valuation_cfg.cache_clear()
    return cfg


def test_shipped_values():
    config_loader.load_valuation_cfg.cache_clear()
    c = config_loader.load_valuation_cfg()
    assert c["windows_years"] == [1, 3, 5]
    assert c["min_bars"] == 40 and c["max_multiple_factor"] == 6 and c["k"] == 1
    assert c["iqr_divisor"] == 1.349 and c["max_eps_stale_days"] == 200
    assert c["ttl_hours"] == 168 and c["split_cache_ttl_days"] == 1
    assert c["stretched_percentile"] == 0.90 and c["max_ttm_span_days"] == 370


def test_scoring_and_risk_files_untouched_by_loader():
    assert "valuation" not in config_loader.load_scoring_cfg()


def _bad(shipped, **change):
    doc = copy.deepcopy(shipped)
    for k, v in change.items():
        if v is KeyError:
            doc.pop(k)
        else:
            doc[k] = v
    return doc


@pytest.mark.parametrize("key", REQUIRED)
def test_missing_key_names_the_key(shipped, key):
    with pytest.raises(ValueError, match=key):
        config_loader.validate_valuation_cfg(_bad(shipped, **{key: KeyError}))


def test_unknown_key_rejected(shipped):
    with pytest.raises(ValueError, match="surprise"):
        config_loader.validate_valuation_cfg(_bad(shipped, surprise=1))


@pytest.mark.parametrize("key,value", [
    ("windows_years", []), ("windows_years", [1, 0]), ("windows_years", [1, -3]),
    ("windows_years", "5"), ("windows_years", [True]),
    ("k", 0), ("k", -1), ("k", "1"),
    ("max_multiple_factor", -1), ("max_multiple_factor", "6"),
    ("stretched_percentile", 0), ("stretched_percentile", 1), ("stretched_percentile", 1.5),
    ("iqr_divisor", 0), ("max_eps_stale_days", 0), ("ttl_hours", 0),
    ("split_cache_ttl_days", 0), ("max_ttm_span_days", 0), ("min_bars", "40"),
    ("min_bars", True), ("k", None),
])
def test_bad_value_names_the_key(shipped, key, value):
    with pytest.raises(ValueError, match=key):
        config_loader.validate_valuation_cfg(_bad(shipped, **{key: value}))


def test_min_bars_floored_at_four(shipped):
    assert config_loader.validate_valuation_cfg(_bad(shipped, min_bars=1))["min_bars"] == 4


def test_zero_max_multiple_factor_allowed_switches_cap_off(shipped):
    assert config_loader.validate_valuation_cfg(_bad(shipped, max_multiple_factor=0))["max_multiple_factor"] == 0


def test_non_mapping_rejected():
    with pytest.raises(ValueError, match="mapping"):
        config_loader.validate_valuation_cfg([1, 2])


def test_loader_raises_clear_error_on_bad_file(tmp_path, monkeypatch, shipped):
    shipped["k"] = -2
    (tmp_path / "valuation.yaml").write_text(yaml.safe_dump(shipped))
    monkeypatch.setattr(config_loader, "_CONFIG_DIR", tmp_path)
    config_loader.load_valuation_cfg.cache_clear()
    try:
        with pytest.raises(ValueError, match="k"):
            config_loader.load_valuation_cfg()
    finally:
        config_loader.load_valuation_cfg.cache_clear()
