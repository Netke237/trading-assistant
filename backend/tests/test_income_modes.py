"""INCOME-SCANNER-T10 (#928): one chain window per mode, with the hard-maximum fallback."""
from __future__ import annotations

import pytest

from app.services import income_chain

OK = {"status": "ok", "expiry": "2027-01-01", "dte": 11, "rows": [{}], "reason": None}
NO_EXPIRY = {"status": "no_expiry_in_window", "expiry": None, "dte": None, "rows": [],
             "reason": "no expiry in window"}
NO_CHAIN = {"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"}
HARD = {"dte_min": 60, "dte_max": 90, "dte_hard_max": 120}
SOFT = {"dte_min": 7, "dte_max": 15}


def _run(mode_cfg, results):
    calls: list[tuple] = []

    def chain_fn(sym, dte_min, dte_max, **_kw):
        calls.append((sym, dte_min, dte_max))
        return results[len(calls) - 1]

    return income_chain.fetch_mode_chain(mode_cfg, "TSLA", chain_fn=chain_fn), calls


def test_in_band_result_is_returned_from_one_call():
    result, calls = _run(HARD, [OK])
    assert result == OK and calls == [("TSLA", 60, 90)]


def test_no_expiry_in_band_tries_once_up_to_the_hard_maximum():
    later = dict(OK, dte=105)
    result, calls = _run(HARD, [NO_EXPIRY, later])
    assert result == later
    assert calls == [("TSLA", 60, 90), ("TSLA", 60, 120)]


@pytest.mark.parametrize("mode_cfg,first", [(SOFT, NO_EXPIRY), (HARD, NO_CHAIN)])
def test_no_second_fetch_without_a_hard_maximum_or_on_no_chain(mode_cfg, first):
    result, calls = _run(mode_cfg, [first])
    assert result == first and len(calls) == 1
