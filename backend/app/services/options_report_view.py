"""Options report display only. Never feed this view back to a writer or order."""
from __future__ import annotations

import re

from app.data.option_identity import (
    _Unavailable, _decode, _require, projection_text, validate_option_identity,
)
from app.services.scan_report_lifecycle import _OVERRIDE_KEYS, _safe_key, _safe_string
from app.services.scan_reports import ERROR_CODES, TRIGGERS, ScanReportStorageError


_IDENTITY = {"strike", "right", "contract", "expiry", "qty", "action", "spreadType"}
_SOURCES = {
    "options.worker.guard_scoring", "options.worker.scoring", "options.worker.gate_scoring",
    "options.regime_gate", "options.reward_risk", "options.exit_stop", "options.scoring",
    "options.confidence_gate", "options.fundamentals_gate", "options.contract_rules",
    "options.event_window", "options.dte_window", "options.shortlist",
}
_CONFIG = {
    "stock_scorer._load_config", "contract_validator._load_config", "signal_confidence.load_backtest_cfg",
    "strategy_engine.internal_configuration", "provider_internal_settings",
}


def _text(key, value):
    if key == "source":
        return value in _SOURCES or _safe_string(key, value)
    if key == "configuration_unavailable":
        return value in _CONFIG
    if key in {"fields_unavailable", "input_fields_unavailable"}:
        return len(value) <= 256 and all(
            _safe_key(part) or part == "[unavailable_field]"
            for part in re.sub(r"\[[0-9]+\]", "", value).split("."))
    if key == "accepted":
        return _safe_string("symbol", value)
    if key == "horizon" and value == "swing":
        return True
    if key == "reason" and value in {"excluded_by_scan_policy", "data_processing_failed", "diagnostic_unavailable"}:
        return True
    return _safe_string(key, value)


def _clean(value, key=""):
    """Remove identity everywhere first. Rebuild only the validated slots."""
    if isinstance(value, dict):
        return {k: _clean(v, k) for k, v in value.items()
                if _safe_key(k) and k not in _IDENTITY
                and k not in {"identity_reason", "identity_unavailable", "spread_reason", "spread_unavailable"}
                and (key not in {"overrides", "params_override"} or k in _OVERRIDE_KEYS)}
    if isinstance(value, list):
        return [_clean(item, key) for item in value]
    if isinstance(value, str):
        return value if _text(key, value) else None
    if isinstance(value, (bool, float)) or type(value) is int and abs(value) <= 2**53 - 1:
        return value
    return None


def _refuse(slot, reason):
    slot.update(identity_unavailable=True, identity_reason=reason or "malformed")


def _restore(slot, identity):
    slot.update(strike=identity.strike, right=identity.right, expiry=identity.expiry)


def _slots(row, key):
    values = row.get(key)
    if not isinstance(values, list):
        return []
    for index, value in enumerate(values):
        if not isinstance(value, dict):
            values[index] = {}
    return values


def _legs(row, spread, refusal, source):
    if spread and spread.reason:
        row.update(spread_unavailable=True, spread_reason=spread.reason)
    elif not spread and ("legs" in row or isinstance(source, dict) and source.get("spreadType")):
        row.update(spread_unavailable=True, spread_reason=refusal or "malformed")
    if (spread and not spread.reason and spread.kind
            and isinstance(source, dict) and source.get("spreadType") == spread.kind):
        row["spreadType"] = spread.kind
    for index, slot in enumerate(_slots(row, "legs")):
        if not spread or index >= len(spread.legs):
            _refuse(slot, refusal)
            continue
        leg = spread.legs[index]
        if leg.identity and leg.qty <= 2**53 - 1:
            _restore(slot, leg.identity)
            slot.update(action=leg.action, qty=leg.qty)
        else:
            _refuse(slot, leg.reason)


def _result(raw, row, blocked):
    if not isinstance(raw, dict):
        return None
    if "candidates" not in raw:
        return _clean(raw)
    allowed = projection_text(raw, mode="options", unavailable=[])
    try:
        _require(raw, report_run_id=row.id, report_generation=row.generation, report_persistence="saved")
    except _Unavailable as error:
        blocked = error.reason
    view = validate_option_identity(raw, mode="options")
    blocked = blocked or view.reason
    result = _clean(raw)
    for index, candidate in enumerate(_slots(result, "candidates")):
        valid = None if blocked else view.candidates[index]
        details = candidate.get("contractDetails")
        if valid and valid.selected.identity and f"result.candidates[{index}].contract" in allowed:
            candidate["contract"] = valid.selected.label
            _restore(details, valid.selected.identity)
        else:
            _refuse(candidate, blocked or valid.selected.reason or valid.spread.reason)
        source = raw["candidates"][index]
        _legs(candidate, valid.spread if valid else None, blocked, source)
        for pos, alt in enumerate(_slots(candidate, "alternatives")):
            item = valid.alternatives[pos] if valid and pos < len(valid.alternatives) else None
            if item and item.identity:
                _restore(alt, item.identity)
            else:
                _refuse(alt, blocked or (item.reason if item else valid.alternatives_reason))
            _legs(alt, item.spread if item else None, alt.get("identity_reason"),
                  source["alternatives"][pos] if item else None)
    return result


def present_options_report(row):
    """Check envelope ownership separately from the nested result version."""
    try:
        report = _decode(row.envelope_json)
        _require(report, schema_version=1, category="options", run_id=row.id,
                 generation=row.generation, status=row.status, persistence="saved")
        if report.get("trigger") not in TRIGGERS or report.get("error_code") not in (*ERROR_CODES, None):
            raise ValueError
        out = {k: report[k] for k in ("schema_version", "category", "run_id", "generation",
                                       "status", "trigger", "persistence", "error_code")}
        for key in ("started_at", "ended_at"):
            value = report.get(key)
            out[key] = value if isinstance(value, str) and _safe_string("timestamp", value) else None
        for key in ("inputs", "dispatch_inputs", "diagnostics"):
            out[key] = _clean(report.get(key))
        out["diagnostics_available"] = report.get("diagnostics_available") is True
        blocked = "flagged" if report.get("result_unavailable", False) is not False else None
        if row.status != "complete":
            blocked = "unsupported"
        out["result"] = _result(report.get("result"), row, blocked)
        return out
    except (_Unavailable, ValueError, TypeError, RecursionError, KeyError):
        raise ScanReportStorageError("Scan report storage unavailable") from None
