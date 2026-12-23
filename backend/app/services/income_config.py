"""Income / Wheel scanner rules: loader and health check (INCOME-SCANNER-T1, #915).

Reads backend/config/income_rules.yaml. This module is deliberately self-contained:
it does not join config_health's three-file report (that report and its pinned tests
stay as they were); `health()` is Income's own check, served at
GET /api/income/config-health.

SAFETY: Income code never imports an order, broker, exposure, daily-risk or auto-trade
module (tests/test_income_never_reaches_orders.py). Keep it that way.
"""
from __future__ import annotations

import datetime as _dt
import os
import re
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

CONFIG_PATH = Path(__file__).parent.parent.parent / "config" / "income_rules.yaml"
_MARKET_TZ = ZoneInfo("America/New_York")
_STRICT_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_strict_date(val: Any) -> _dt.date | None:
    """Parse strict YYYY-MM-DD (or unquoted YAML datetime.date, never datetime.datetime).

    Only literal None returns None; falsy values ('', False, 0, []) raise ValueError.
    """
    if val is None:
        return None
    if isinstance(val, _dt.date) and not isinstance(val, _dt.datetime):
        return val
    if isinstance(val, str) and _STRICT_ISO_DATE_RE.fullmatch(val):
        return _dt.date.fromisoformat(val)
    raise ValueError(f"must be a YYYY-MM-DD date or null (got {val!r})")

MODE_IDS = ("monthly_churn", "low_risk_weekly", "set_and_forget", "aggressive_assignment")
CLOUD_IDS = ("cloud2", "cloud3", "cloud4")
RSI_TIER_ORDER = ("wait_at_or_above", "otm_put", "atm_put", "buy_shares", "long_call")

_REQUIRED_TOP = ("labels", "market_safety", "cash_reserve", "universe", "leveraged_mapping",
                 "ripster", "entry_timing", "rsi_tiers", "put_selection", "earnings")
_MODE_NUMERIC = ("dte_min", "dte_max", "min_yield_pct", "min_chance_of_profit_pct",
                 "breakeven_buffer_min_pct", "breakeven_buffer_max_pct")


class IncomeConfigError(RuntimeError):
    """income_rules.yaml is missing, unreadable or unusable."""


# A plain module-level cache, NOT functools.lru_cache: config_health's coverage test requires
# every lru_cache loader to register in its three-file report, and Income keeps its own health().
_loaded: dict | None = None


def load_income_rules() -> dict:
    global _loaded
    if _loaded is not None:
        return _loaded
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            doc = yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as exc:
        raise IncomeConfigError(f"income_rules.yaml unreadable: {type(exc).__name__}") from exc
    errors = validate(doc)["errors"]
    if errors:
        raise IncomeConfigError("income_rules.yaml invalid: " + "; ".join(e["message"] for e in errors))
    _loaded = doc
    return doc


def _err(path: str, message: str) -> dict:
    return {"file": "income_rules.yaml", "path": path, "message": message}


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def _pct(v: Any) -> bool:
    return _num(v) and 0 <= v <= 100


def _whole(v: Any, lo: int, hi: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def validate(doc: Any) -> dict:
    """Pure check of a parsed document. Returns {"errors": [...], "warnings": [...]}."""
    errors: list[dict] = []
    warnings: list[dict] = []
    if not isinstance(doc, dict):
        return {"errors": [_err("", "income_rules.yaml is empty or not a mapping")], "warnings": []}
    for key in _REQUIRED_TOP:
        if not isinstance(doc.get(key), dict):
            errors.append(_err(key, f"missing block: {key}"))
    if errors:
        return {"errors": errors, "warnings": warnings}

    lab = doc["labels"]
    for k in ("unvalidated", "unvalidated_message", "nothing_sent"):
        if not isinstance(lab.get(k), str) or not lab[k].strip():
            errors.append(_err(f"labels.{k}", f"labels.{k} must be non-empty text"))

    ms = doc["market_safety"]
    for k in ("qqq_weekly_green_clouds_min", "event_window_days"):
        if not (isinstance(ms.get(k), int) and not isinstance(ms.get(k), bool) and ms[k] >= 0):
            errors.append(_err(f"market_safety.{k}", f"market_safety.{k} must be a whole number >= 0"))
    if not _pct(ms.get("vix_spike_pct")):
        errors.append(_err("market_safety.vix_spike_pct", "market_safety.vix_spike_pct must be 0-100"))
    if not isinstance(ms.get("macro_events"), list):
        errors.append(_err("market_safety.macro_events", "market_safety.macro_events must be a list"))

    cr = doc["cash_reserve"]
    for k in ("healthy_max_pct", "risky_pct"):
        if not _pct(cr.get(k)):
            errors.append(_err(f"cash_reserve.{k}", f"cash_reserve.{k} must be 0-100"))

    uni = doc["universe"]
    if not (_num(uni.get("min_market_cap_billion")) and uni["min_market_cap_billion"] > 0):
        errors.append(_err("universe.min_market_cap_billion", "universe.min_market_cap_billion must be > 0"))
    for k in ("min_iv_pct", "iv_sweet_spot_low_pct", "iv_sweet_spot_high_pct", "iv_flag_above_pct"):
        # Above 1 as well: a fraction such as 0.5 is the classic unit slip and would pass everything.
        if not _pct(uni.get(k)) or uni[k] <= 1:
            errors.append(_err(f"universe.{k}", f"universe.{k} must be on a 0-100 scale above 1 (50 means 50%, not 0.5)"))
    for k in ("beginner_etfs", "mega_caps"):
        v = uni.get(k)
        if not (isinstance(v, list) and v and all(isinstance(s, str) and s.strip() for s in v)):
            errors.append(_err(f"universe.{k}", f"universe.{k} must be a non-empty list of tickers"))

    lm = doc["leveraged_mapping"]
    if not lm:
        errors.append(_err("leveraged_mapping", "leveraged_mapping is empty"))
    for k, v in lm.items():
        if not (isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()):
            errors.append(_err(f"leveraged_mapping.{k}", f"leveraged_mapping.{k} must map a ticker to a ticker"))

    rip = doc["ripster"]
    for k in ("weekly_green_clouds_min", "daily_green_clouds_min"):
        if not (isinstance(rip.get(k), int) and 0 <= rip[k] <= len(CLOUD_IDS)):
            errors.append(_err(f"ripster.{k}", f"ripster.{k} must be a whole number 0-{len(CLOUD_IDS)}"))
    for c in CLOUD_IDS:
        cl = rip.get(c)
        if not isinstance(cl, dict):
            errors.append(_err(f"ripster.{c}", f"ripster.{c} is missing"))
            continue
        f, s = cl.get("fast"), cl.get("slow")
        ok_int = all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in (f, s))
        if not ok_int or f >= s:
            errors.append(_err(f"ripster.{c}", f"ripster.{c} needs whole-number periods with fast < slow"))
        if not isinstance(cl.get("verified"), bool):
            errors.append(_err(f"ripster.{c}.verified", f"ripster.{c}.verified must be true or false"))
        elif cl["verified"] is False:
            warnings.append({"file": "income_rules.yaml", "path": f"ripster.{c}",
                             "message": f"ripster.{c} periods {f}/{s} are unverified (spec question 1)"})

    et = doc["entry_timing"]
    for k in ("day_drop_min_pct", "day_drop_max_pct", "pullback_min_pct", "pullback_max_pct"):
        if not _pct(et.get(k)):
            errors.append(_err(f"entry_timing.{k}", f"entry_timing.{k} must be 0-100"))
    for lo, hi in (("day_drop_min_pct", "day_drop_max_pct"), ("pullback_min_pct", "pullback_max_pct")):
        if _pct(et.get(lo)) and _pct(et.get(hi)) and not et[lo] < et[hi]:
            errors.append(_err(f"entry_timing.{lo}", f"entry_timing.{lo} must be below {hi}"))
    if not _whole(et.get("pullback_lookback_sessions"), 2, 650):
        errors.append(_err("entry_timing.pullback_lookback_sessions",
                           "entry_timing.pullback_lookback_sessions must be a whole number 2-650"))
    rt = doc["rsi_tiers"]
    vals = [rt.get(k) for k in RSI_TIER_ORDER]
    if not all(_pct(v) for v in vals) or vals != sorted(vals, reverse=True) or len(set(vals)) != len(vals):
        errors.append(_err("rsi_tiers", "rsi_tiers must be 0-100 and strictly falling from wait_at_or_above to long_call"))
    if not _whole(rt.get("period"), 2, 50):
        errors.append(_err("rsi_tiers.period", "rsi_tiers.period must be a whole number 2-50"))

    ps = doc["put_selection"]
    if not _pct(ps.get("credit_fill_pct_between_bid_and_ask")):
        errors.append(_err("put_selection.credit_fill_pct_between_bid_and_ask",
                           "credit_fill_pct_between_bid_and_ask must be 0-100 (0 = the bid)"))
    if not _pct(ps.get("profit_take_pct")):
        errors.append(_err("put_selection.profit_take_pct", "profit_take_pct must be 0-100"))
    if not _whole(ps.get("contracts"), 1, 100):
        errors.append(_err("put_selection.contracts", "put_selection.contracts must be a whole number 1-100"))
    modes = ps.get("modes")
    if not isinstance(modes, dict) or tuple(modes) != MODE_IDS:
        errors.append(_err("put_selection.modes", f"put_selection.modes must be exactly {list(MODE_IDS)} in that order"))
    else:
        for mid, m in modes.items():
            if not isinstance(m, dict):
                errors.append(_err(f"put_selection.modes.{mid}", f"{mid} must be a mapping"))
                continue
            for k in _MODE_NUMERIC:
                if not _num(m.get(k)) or m[k] < 0:
                    errors.append(_err(f"put_selection.modes.{mid}.{k}", f"{mid}.{k} must be a number >= 0"))
            for k in _MODE_NUMERIC[2:]:
                if _num(m.get(k)) and m[k] > 100:
                    errors.append(_err(f"put_selection.modes.{mid}.{k}", f"{mid}.{k} must be 0-100"))
            if _num(m.get("dte_min")) and _num(m.get("dte_max")) and m["dte_min"] > m["dte_max"]:
                errors.append(_err(f"put_selection.modes.{mid}", f"{mid}: dte_min is above dte_max"))
            if _num(m.get("breakeven_buffer_min_pct")) and _num(m.get("breakeven_buffer_max_pct")) \
                    and m["breakeven_buffer_min_pct"] > m["breakeven_buffer_max_pct"]:
                errors.append(_err(f"put_selection.modes.{mid}", f"{mid}: breakeven buffer min is above max"))
            if m.get("yield_basis") not in ("period", "per_week"):
                errors.append(_err(f"put_selection.modes.{mid}.yield_basis",
                                   f"{mid}.yield_basis must be period or per_week"))
            if not isinstance(m.get("breakeven_buffer_is_ceiling"), bool):
                errors.append(_err(f"put_selection.modes.{mid}.breakeven_buffer_is_ceiling",
                                   f"{mid}.breakeven_buffer_is_ceiling must be true or false"))
            for k, floor in (("max_yield_pct", "min_yield_pct"),
                             ("max_chance_of_profit_pct", "min_chance_of_profit_pct")):
                if k in m and not (_pct(m[k]) and (not _num(m.get(floor)) or m[k] >= m[floor])):
                    errors.append(_err(f"put_selection.modes.{mid}.{k}",
                                       f"{mid}.{k} must be 0-100 and not below {floor}"))
            hard = m.get("dte_hard_max")
            if "dte_hard_max" in m and not (isinstance(hard, int) and not isinstance(hard, bool)
                                            and _num(m.get("dte_max")) and hard >= m["dte_max"]):
                errors.append(_err(f"put_selection.modes.{mid}.dte_hard_max",
                                   f"{mid}.dte_hard_max must be a whole number not below dte_max"))

    if doc["earnings"].get("action") not in ("flag", "drop"):
        errors.append(_err("earnings.action", "earnings.action must be flag or drop"))

    # The macro list is maintained by hand: always validate entries and valid_through,
    # even when unrelated config blocks already have errors.
    events = ms.get("macro_events")
    if isinstance(events, list):
        for idx, item in enumerate(events):
            if not isinstance(item, dict):
                errors.append(_err(f"market_safety.macro_events[{idx}]", "macro event must be a mapping"))
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                errors.append(_err(f"market_safety.macro_events[{idx}].name", "macro event name must be non-empty text"))
            try:
                ev_d = parse_strict_date(item.get("date"))
            except ValueError:
                ev_d = None
            if ev_d is None:
                errors.append(_err(f"market_safety.macro_events[{idx}].date", "macro event date must be YYYY-MM-DD"))

    through = ms.get("macro_events_valid_through")
    through_valid = True
    try:
        through_d = parse_strict_date(through)
    except ValueError:
        through_d = None
        through_valid = False
        errors.append(_err("market_safety.macro_events_valid_through", "must be a YYYY-MM-DD date or null"))
    today_et = _dt.datetime.now(_MARKET_TZ).date()
    if through_valid and (not isinstance(events, list) or not events or through_d is None or through_d < today_et):
        warnings.append({"file": "income_rules.yaml", "path": "market_safety.macro_events",
                         "message": "macro event list (FOMC, CPI, jobs) is empty or out of date: "
                                    "the macro-event check cannot protect the scan until it is filled in"})
    return {"errors": errors, "warnings": warnings}


def health() -> dict:
    """The Income config health report. Never raises. Re-reads the file on every call."""
    checked = ["income_rules.yaml parses", "blocks and keys present", "thresholds in 0-100 units",
               "four modes with consistent bands", "Ripster periods", "macro list freshness",
               "running config vs disk"]
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            disk = yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as exc:
        return {"ok": False, "checked": checked[:1], "pid": os.getpid(), "warnings": [], "stale": [],
                "errors": [_err("", f"income_rules.yaml unreadable: {type(exc).__name__}")]}
    result = validate(disk)
    stale: list[str] = []
    if not result["errors"]:
        try:
            if load_income_rules() != disk:
                stale.append("income_rules.yaml changed on disk: restart the backend to use it")
        except IncomeConfigError:
            stale.append("running config could not be loaded")
    return {"ok": not result["errors"] and not stale, "checked": checked, "pid": os.getpid(),
            "errors": result["errors"], "warnings": result["warnings"], "stale": stale}
