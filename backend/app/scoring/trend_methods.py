"""Pure, versioned multi-factor trend engine and cross-method comparison (#1142 / P02.3).

Zero I/O except ``load_trend_methods_config(path=None)``.
Reuses ``trend_assessment.TIMEFRAME_SPECS`` and period-end NYSE helpers,
``composite_trigger_evaluator._NOMINAL_SPAN_SECONDS``, and (lazily, to avoid
circular imports) ``stock_scorer`` math primitives.
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal, Mapping

import yaml

from app.scoring.trend_assessment import (
    TIMEFRAME_SPECS,
    _INTRADAY_COMPLETION_SECONDS,
    last_trading_day_of_month,
    last_trading_day_of_week,
)
from app.services.scheduling_tz import MARKET_TZ

CONFIG_PATH = Path(__file__).parent.parent.parent / "config" / "trend_methods.yaml"
MULTI_FACTOR_TREND_WINDOW_BARS = 252

Status = Literal["PASS", "CAUTION", "REJECT"]
Direction = Literal["Bullish", "Bearish"]
DataState = Literal["Complete", "Partial", "Unavailable"]
FrameMarketDir = Literal["bullish", "bearish", "neutral", "unavailable"]
DirectionalQual = Literal["qualified", "unqualified", "unavailable"]
AlignmentLabel = Literal[
    "Fully aligned",
    "Partially aligned",
    "Conflicting",
    "Emerging",
    "Countertrend",
    "Opposite",
    "Indeterminate",
    "Unavailable",
]
StructuralState = Literal[
    "rising",
    "falling",
    "expanding",
    "consolidating",
    "reversal_risk",
    "unavailable",
]

FACTOR_NAMES: tuple[str, ...] = (
    "ma_alignment",
    "slopes",
    "market_structure",
    "directional_strength",
    "relative_strength",
    "higher_timeframe",
)

MULTI_FACTOR_REASONS: frozenset[str] = frozenset(
    {
        "ok",
        "insufficient_bars",
        "invalid_bar_data",
        "insufficient_confirmed_swings",
        "insufficient_bars_for_adx",
        "zero_atr_latest_bar",
        "di_tie",
        "di_spread_below_min",
        "di_opposes_direction",
        "weak_adx",
        "no_rs_references",
        "partial_rs_references",
        "benchmark_endpoint_mismatch",
        "missing_as_of_timestamp",
        "undated_benchmark_with_as_of",
        "duplicate_bar_key",
        "market_benchmark_unavailable",
        "formula_not_enabled",
        "invalid_trend_methods_config",
        "unsupported_horizon_preset",
        "unknown_trend_method",
        "incomplete_factors",
        "missing_primary_evidence",
        "conflicting_primary_frames",
        "indeterminate_alignment",
    }
)

_TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "threshold_version",
        "approval_status",
        "enabled",
        "approved_versions",
        "weights",
        "status_thresholds",
        "minimum_trend_qualification",
        "horizons",
    }
)
_WEIGHT_KEYS = frozenset(FACTOR_NAMES)
_STATUS_THRESHOLD_KEYS = frozenset({"pass", "caution"})
_HORIZON_PARAM_KEYS = frozenset(
    {
        "dominant_timeframe",
        "primary_timeframes",
        "pullback_timeframe",
        "trigger_timeframe",
        "ma_type",
        "fast_ma",
        "mid_ma",
        "slow_ma",
        "slope_lookback",
        "slope_flat_pct",
        "swing_left",
        "swing_right",
        "adx_period",
        "adx_pass",
        "adx_caution",
        "adx_di_min_spread",
        "rs_period",
        "rs_market_benchmark",
        "rs_pass_pct",
        "rs_caution_pct",
        "htf_ma_period",
        "htf_slope_lookback",
    }
)
_CALENDAR_TIMEFRAMES = frozenset({"daily", "weekly", "monthly"})
_INTRADAY_TIMEFRAMES = frozenset(_INTRADAY_COMPLETION_SECONDS.keys())
_ISO_DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_Q43_CAUTION_ALIGNMENTS = frozenset({"Conflicting", "Countertrend", "Opposite", "Emerging"})
_QUAL_DISQUALIFYING_ALIGNMENTS = frozenset(
    {"Conflicting", "Countertrend", "Opposite", "Indeterminate", "Unavailable"}
)


# ── Dataclasses (all frozen) ─────────────────────────────────────────────────

@dataclass(frozen=True)
class SwingPoint:
    index: int
    price: float
    kind: Literal["high", "low"]
    confirmed_at_index: int


@dataclass(frozen=True)
class TrendFactorResult:
    name: str
    raw_score: float | None
    weight: float
    contribution: float | None
    state: DataState
    reason: str
    detail: dict[str, Any]


@dataclass(frozen=True)
class MultiFactorTrendResult:
    method: Literal["multi_factor"]
    threshold_version: str
    approval_status: str
    enabled: bool
    horizon_preset: str
    direction_requested: Direction
    data_state: DataState
    measured: bool
    status: Status
    score: int | None
    unrounded_score: float | None
    contributions_reconcile: bool
    primary_direction: FrameMarketDir
    secondary_direction: FrameMarketDir
    short_term_momentum: FrameMarketDir
    directional_qualification: DirectionalQual
    strength: float | None
    alignment: AlignmentLabel
    alignment_ceiling: str
    structural_state: StructuralState
    confirmed_swings: tuple[SwingPoint, ...]
    factors: tuple[TrendFactorResult, ...]
    reasons: tuple[str, ...]

    def to_detail_dict(self) -> dict[str, Any]:
        """JSON-safe dictionary representation with defensive copies."""
        return {
            "method": self.method,
            "threshold_version": self.threshold_version,
            "approval_status": self.approval_status,
            "enabled": self.enabled,
            "horizon_preset": self.horizon_preset,
            "direction_requested": self.direction_requested,
            "data_state": self.data_state,
            "measured": self.measured,
            "status": self.status,
            "score": self.score,
            "unrounded_score": self.unrounded_score,
            "contributions_reconcile": self.contributions_reconcile,
            "primary_direction": self.primary_direction,
            "secondary_direction": self.secondary_direction,
            "short_term_momentum": self.short_term_momentum,
            "directional_qualification": self.directional_qualification,
            "strength": self.strength,
            "alignment": self.alignment,
            "alignment_ceiling": self.alignment_ceiling,
            "structural_state": self.structural_state,
            "confirmed_swings": [
                {
                    "index": s.index,
                    "price": s.price,
                    "kind": s.kind,
                    "confirmed_at_index": s.confirmed_at_index,
                }
                for s in self.confirmed_swings
            ],
            "factors": [
                {
                    "name": f.name,
                    "raw_score": f.raw_score,
                    "weight": f.weight,
                    "contribution": f.contribution,
                    "state": f.state,
                    "reason": f.reason,
                    "detail": copy.deepcopy(f.detail),
                }
                for f in self.factors
            ],
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class MethodComparisonRow:
    method: str
    measured: bool
    status: Status
    score: int | None
    unrounded_score: float | None
    data_state: DataState
    reason: str
    detail: dict[str, Any]
    weights_frozen: dict[str, Any]


@dataclass(frozen=True)
class CrossInstrumentComparison:
    symbol: str
    direction: Direction
    horizon: str
    horizon_preset: str
    stock_trend_detail: dict[str, Any]
    options_trend_detail: dict[str, Any]
    trends_identical: bool
    stock_score: int | None
    stock_status: Status
    options_score: int | None
    options_status: Status


# ── Strict config loading & validation ───────────────────────────────────────

def _require_finite_num(val: Any, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be a finite number, got {val!r}")
    f = float(val)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite, got {val!r}")
    return f


def _require_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{name} must be an int (not bool), got {val!r}")
    return val


def validate_trend_methods_config(doc: Any) -> dict[str, Any]:
    """Strictly validate a ``trend_methods.yaml`` document and return a deep copy."""
    if not isinstance(doc, Mapping):
        raise ValueError("trend_methods config must be a mapping")
    keys = set(doc.keys())
    if keys != _TOP_LEVEL_KEYS:
        raise ValueError(
            f"trend_methods config keys mismatch: expected {sorted(_TOP_LEVEL_KEYS)}, got {sorted(keys)}"
        )

    schema_version = _require_int(doc["schema_version"], "schema_version")
    if schema_version != 1:
        raise ValueError(f"Unsupported schema_version: {schema_version!r}")

    threshold_version = doc["threshold_version"]
    if not isinstance(threshold_version, str) or not threshold_version.strip():
        raise ValueError("threshold_version must be a non-empty string")

    approval_status = doc["approval_status"]
    if approval_status not in ("trial", "approved"):
        raise ValueError(f"Invalid approval_status: {approval_status!r}")

    enabled = doc["enabled"]
    if not isinstance(enabled, bool):
        raise ValueError(f"enabled must be a bool, got {enabled!r}")

    approved_versions = doc["approved_versions"]
    if not isinstance(approved_versions, list) or not all(
        isinstance(v, str) and v.strip() for v in approved_versions
    ):
        raise ValueError("approved_versions must be a list of non-empty strings")

    # Hard activation gate
    if enabled is True:
        if approval_status != "approved":
            raise ValueError(
                "enabled=true requires approval_status='approved'"
            )
        if threshold_version not in approved_versions:
            raise ValueError(
                f"enabled=true requires threshold_version {threshold_version!r} in approved_versions"
            )

    weights = doc["weights"]
    if not isinstance(weights, Mapping) or set(weights.keys()) != _WEIGHT_KEYS:
        raise ValueError(f"weights must have exact keys {sorted(_WEIGHT_KEYS)}")
    weight_sum = 0.0
    for wk, wv in weights.items():
        wf = _require_finite_num(wv, f"weights.{wk}")
        if wf < 0.0:
            raise ValueError(f"weights.{wk} must be nonnegative, got {wf!r}")
        weight_sum += wf
    if abs(weight_sum - 1.0) > 1e-9:
        raise ValueError(f"weights must sum to 1.0, got {weight_sum!r}")

    st = doc["status_thresholds"]
    if not isinstance(st, Mapping) or set(st.keys()) != _STATUS_THRESHOLD_KEYS:
        raise ValueError("status_thresholds must have exact keys ['caution', 'pass']")
    st_pass = _require_finite_num(st["pass"], "status_thresholds.pass")
    st_caution = _require_finite_num(st["caution"], "status_thresholds.caution")
    if not (0.0 <= st_caution < st_pass <= 100.0):
        raise ValueError("status_thresholds must satisfy 0 <= caution < pass <= 100")

    min_qual = _require_finite_num(
        doc["minimum_trend_qualification"], "minimum_trend_qualification"
    )
    if not (0.0 <= min_qual <= 100.0):
        raise ValueError("minimum_trend_qualification must be in [0, 100]")

    horizons = doc["horizons"]
    if not isinstance(horizons, Mapping) or set(horizons.keys()) != set(TIMEFRAME_SPECS.keys()):
        raise ValueError(
            f"horizons must match TIMEFRAME_SPECS keys {sorted(TIMEFRAME_SPECS.keys())}"
        )
    for preset, hcfg in horizons.items():
        if not isinstance(hcfg, Mapping) or set(hcfg.keys()) != _HORIZON_PARAM_KEYS:
            raise ValueError(f"horizons.{preset} keys mismatch")
        spec = TIMEFRAME_SPECS[preset]
        ptf = hcfg["primary_timeframes"]
        if not isinstance(ptf, list) or tuple(ptf) != spec.primary:
            raise ValueError(f"horizons.{preset}.primary_timeframes must match {list(spec.primary)}")
        if hcfg["dominant_timeframe"] != spec.primary[0]:
            raise ValueError(f"horizons.{preset}.dominant_timeframe must be {spec.primary[0]!r}")
        if hcfg["pullback_timeframe"] != spec.pullback:
            raise ValueError(f"horizons.{preset}.pullback_timeframe must be {spec.pullback!r}")
        if hcfg["trigger_timeframe"] != spec.trigger:
            raise ValueError(f"horizons.{preset}.trigger_timeframe must be {spec.trigger!r}")
        if hcfg["ma_type"] not in ("EMA", "SMA"):
            raise ValueError(f"horizons.{preset}.ma_type must be 'EMA' or 'SMA'")
        fast_ma = _require_int(hcfg["fast_ma"], f"horizons.{preset}.fast_ma")
        mid_ma = _require_int(hcfg["mid_ma"], f"horizons.{preset}.mid_ma")
        slow_ma = _require_int(hcfg["slow_ma"], f"horizons.{preset}.slow_ma")
        if not (fast_ma > 0 and fast_ma < mid_ma < slow_ma):
            raise ValueError(f"horizons.{preset} requires 0 < fast_ma < mid_ma < slow_ma")
        if _require_int(hcfg["slope_lookback"], f"horizons.{preset}.slope_lookback") < 2:
            raise ValueError(f"horizons.{preset}.slope_lookback must be >= 2")
        if _require_finite_num(hcfg["slope_flat_pct"], f"horizons.{preset}.slope_flat_pct") < 0.0:
            raise ValueError(f"horizons.{preset}.slope_flat_pct must be >= 0")
        if _require_int(hcfg["swing_left"], f"horizons.{preset}.swing_left") < 1:
            raise ValueError(f"horizons.{preset}.swing_left must be >= 1")
        if _require_int(hcfg["swing_right"], f"horizons.{preset}.swing_right") < 1:
            raise ValueError(f"horizons.{preset}.swing_right must be >= 1")
        if _require_int(hcfg["adx_period"], f"horizons.{preset}.adx_period") < 2:
            raise ValueError(f"horizons.{preset}.adx_period must be >= 2")
        adx_pass = _require_finite_num(hcfg["adx_pass"], f"horizons.{preset}.adx_pass")
        adx_caution = _require_finite_num(hcfg["adx_caution"], f"horizons.{preset}.adx_caution")
        if not (0.0 < adx_caution < adx_pass):
            raise ValueError(f"horizons.{preset} requires 0 < adx_caution < adx_pass")
        if _require_finite_num(hcfg["adx_di_min_spread"], f"horizons.{preset}.adx_di_min_spread") < 0.0:
            raise ValueError(f"horizons.{preset}.adx_di_min_spread must be >= 0")
        if _require_int(hcfg["rs_period"], f"horizons.{preset}.rs_period") < 1:
            raise ValueError(f"horizons.{preset}.rs_period must be >= 1")
        rs_pass = _require_finite_num(hcfg["rs_pass_pct"], f"horizons.{preset}.rs_pass_pct")
        rs_caution = _require_finite_num(hcfg["rs_caution_pct"], f"horizons.{preset}.rs_caution_pct")
        if not (rs_caution < rs_pass):
            raise ValueError(f"horizons.{preset} requires rs_caution_pct < rs_pass_pct")
        bench = hcfg["rs_market_benchmark"]
        if not isinstance(bench, str) or not bench.strip():
            raise ValueError(f"horizons.{preset}.rs_market_benchmark must be non-empty")
        if _require_int(hcfg["htf_ma_period"], f"horizons.{preset}.htf_ma_period") < 2:
            raise ValueError(f"horizons.{preset}.htf_ma_period must be >= 2")
        if _require_int(hcfg["htf_slope_lookback"], f"horizons.{preset}.htf_slope_lookback") < 2:
            raise ValueError(f"horizons.{preset}.htf_slope_lookback must be >= 2")

    return copy.deepcopy(dict(doc))


# Content-keyed cache for the default YAML so repeated calls skip YAML parsing
# and validation without risking stale state relative to disk (DOCC-4 / t16
# forbids unregistered @lru_cache functions in app/ while config_health.py is
# outside this ticket's file scope).
_DEFAULT_CONFIG_CACHE: tuple[bytes, dict[str, Any]] | None = None


def load_trend_methods_config(path: Path | str | None = None) -> dict[str, Any]:
    """Load and validate ``trend_methods.yaml``; always returns a defensive copy."""
    global _DEFAULT_CONFIG_CACHE
    if path is None:
        raw_bytes = CONFIG_PATH.read_bytes()
        cached = _DEFAULT_CONFIG_CACHE
        if cached is not None and cached[0] == raw_bytes:
            return copy.deepcopy(cached[1])
        validated = validate_trend_methods_config(yaml.safe_load(raw_bytes))
        _DEFAULT_CONFIG_CACHE = (raw_bytes, validated)
        return copy.deepcopy(validated)
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return validate_trend_methods_config(raw)


# ── OHLC validation, bar keys & as-of cutoff helpers ─────────────────────────

def _finite_pos_num(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    if not math.isfinite(f) or f <= 0.0:
        return None
    return f


def _finite_bar_ohlc(bar: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(bar, Mapping):
        return None
    o = _finite_pos_num(bar.get("open"))
    h = _finite_pos_num(bar.get("high"))
    low_ = _finite_pos_num(bar.get("low"))
    c = _finite_pos_num(bar.get("close"))
    if o is None or h is None or low_ is None or c is None:
        return None
    if h < max(o, c, low_) or low_ > min(o, c, h):
        return None
    return (o, h, low_, c)


def _all_bars_valid(bars: list[dict] | None) -> bool:
    if bars is None:
        return False
    return all(_finite_bar_ohlc(b) is not None for b in bars)


def _parse_bar_date(raw_time: Any) -> date | None:
    if isinstance(raw_time, bool) or raw_time is None:
        return None
    if isinstance(raw_time, datetime):
        if raw_time.tzinfo is not None and raw_time.utcoffset() is not None:
            return raw_time.astimezone(timezone.utc).date()
        return raw_time.date()
    if isinstance(raw_time, date):
        return raw_time
    if isinstance(raw_time, str):
        if len(raw_time) >= 10 and _ISO_DATE_PREFIX_RE.match(raw_time):
            try:
                return date.fromisoformat(raw_time[:10])
            except ValueError:
                return None
        return None
    if isinstance(raw_time, (int, float)):
        if not math.isfinite(raw_time):
            return None
        try:
            return datetime.fromtimestamp(raw_time, tz=timezone.utc).date()
        except (OSError, OverflowError, ValueError):
            return None
    return None


def _bar_key(bar: Mapping[str, Any], timeframe: str | None) -> str | int | None:
    """Normalized bar key: period-end ISO date for weekly/monthly, ISO date for daily,
    or integer UTC epoch seconds for intraday timeframes."""
    if not isinstance(bar, Mapping) or not isinstance(timeframe, str):
        return None
    raw_time = bar.get("time")
    if timeframe in _CALENDAR_TIMEFRAMES:
        d = _parse_bar_date(raw_time)
        if d is None:
            return None
        if timeframe == "daily":
            return d.isoformat()
        if timeframe == "weekly":
            return last_trading_day_of_week(d).isoformat()
        return last_trading_day_of_month(d.year, d.month).isoformat()
    if timeframe in _INTRADAY_TIMEFRAMES:
        if isinstance(raw_time, bool) or raw_time is None:
            return None
        if isinstance(raw_time, (int, float)):
            if not math.isfinite(raw_time):
                return None
            try:
                _ = datetime.fromtimestamp(raw_time, tz=timezone.utc)
            except (OSError, OverflowError, ValueError):
                return None
            return int(raw_time)
        if isinstance(raw_time, datetime):
            if raw_time.tzinfo is None or raw_time.utcoffset() is None:
                return None
            return int(raw_time.astimezone(timezone.utc).timestamp())
        if isinstance(raw_time, str):
            # Reject date-only strings so intraday hours on the same day never collide.
            if "T" not in raw_time and " " not in raw_time:
                return None
            try:
                dt = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
            except ValueError:
                return None
            if dt.tzinfo is None or dt.utcoffset() is None:
                return None
            return int(dt.astimezone(timezone.utc).timestamp())
    return None


def _has_duplicate_keys(bars: list[dict], timeframe: str | None) -> bool:
    if timeframe is None:
        return False
    seen: set[str | int] = set()
    for b in bars:
        k = _bar_key(b, timeframe)
        if k is not None:
            if k in seen:
                return True
            seen.add(k)
    return False


def _filter_external_series_as_of(
    ref_bars: list[dict],
    bars_timeframe: str | None,
    as_of_cutoff: str | int | None,
) -> tuple[list[dict] | None, str]:
    if as_of_cutoff is None or bars_timeframe is None:
        return None, "missing_as_of_timestamp"
    out: list[dict] = []
    seen: set[str | int] = set()
    for b in ref_bars:
        k = _bar_key(b, bars_timeframe)
        if k is None or type(k) is not type(as_of_cutoff):
            return None, "missing_as_of_timestamp"
        if k <= as_of_cutoff:
            if k in seen:
                return None, "duplicate_bar_key"
            seen.add(k)
            out.append(b)
    return out, "ok"


def _filter_primary_series_as_of(
    frame_bars: list[dict],
    *,
    tf: str,
    bars_timeframe: str | None,
    as_of_cutoff: str | int | None,
) -> tuple[list[dict] | None, str]:
    """Filter a primary HTF series to bars strictly completed by ``as_of_cutoff``.

    Cross-TF intraday uses ``_NOMINAL_SPAN_SECONDS[bars_timeframe]`` for ``as_of_end``
    and ``_INTRADAY_COMPLETION_SECONDS[tf]`` for candidate ``tf_end`` (FU-F1).
    """
    if as_of_cutoff is None or bars_timeframe is None:
        return None, "missing_as_of_timestamp"

    tf_is_intra = tf in _INTRADAY_TIMEFRAMES
    bt_is_intra = bars_timeframe in _INTRADAY_TIMEFRAMES
    tf_is_cal = tf in _CALENDAR_TIMEFRAMES
    bt_is_cal = bars_timeframe in _CALENDAR_TIMEFRAMES

    out: list[dict] = []
    seen: set[str | int] = set()

    if tf_is_intra and bt_is_intra:
        if not isinstance(as_of_cutoff, int):
            return None, "missing_as_of_timestamp"
        if tf == bars_timeframe:
            for b in frame_bars:
                k = _bar_key(b, tf)
                if not isinstance(k, int):
                    return None, "missing_as_of_timestamp"
                if k <= as_of_cutoff:
                    if k in seen:
                        return None, "duplicate_bar_key"
                    seen.add(k)
                    out.append(b)
            return out, "ok"
        from app.services.composite_trigger_evaluator import _NOMINAL_SPAN_SECONDS

        bt_span = _NOMINAL_SPAN_SECONDS.get(bars_timeframe)
        tf_span = _INTRADAY_COMPLETION_SECONDS.get(tf)
        if bt_span is None or tf_span is None:
            return None, "missing_as_of_timestamp"
        as_of_end = as_of_cutoff + bt_span
        for b in frame_bars:
            k = _bar_key(b, tf)
            if not isinstance(k, int):
                return None, "missing_as_of_timestamp"
            if k + tf_span <= as_of_end:
                if k in seen:
                    return None, "duplicate_bar_key"
                seen.add(k)
                out.append(b)
        return out, "ok"

    if tf_is_cal and bt_is_cal:
        if not isinstance(as_of_cutoff, str):
            return None, "missing_as_of_timestamp"
        for b in frame_bars:
            k = _bar_key(b, tf)
            if not isinstance(k, str):
                return None, "missing_as_of_timestamp"
            if k <= as_of_cutoff:
                if k in seen:
                    return None, "duplicate_bar_key"
                seen.add(k)
                out.append(b)
        return out, "ok"

    if tf_is_cal and bt_is_intra:
        if not isinstance(as_of_cutoff, int):
            return None, "missing_as_of_timestamp"
        as_of_et_date = datetime.fromtimestamp(as_of_cutoff, tz=MARKET_TZ).date().isoformat()
        for b in frame_bars:
            k = _bar_key(b, tf)
            if not isinstance(k, str):
                return None, "missing_as_of_timestamp"
            if k < as_of_et_date:
                if k in seen:
                    return None, "duplicate_bar_key"
                seen.add(k)
                out.append(b)
        return out, "ok"

    return None, "missing_as_of_timestamp"


# ── Factor helpers ───────────────────────────────────────────────────────────

def _aligned_roc_pair(
    stock_bars: list[dict],
    ref_bars: list[dict] | None,
    rs_period: int,
    *,
    timeframe: str | None = None,
) -> tuple[float, float] | None:
    """Return ``(stock_roc, ref_roc)`` aligned by BOTH start and end bar keys, or ``None``."""
    if not timeframe or not ref_bars or len(stock_bars) <= rs_period:
        return None
    if not _all_bars_valid(ref_bars):
        return None
    end_key = _bar_key(stock_bars[-1], timeframe)
    start_key = _bar_key(stock_bars[-(rs_period + 1)], timeframe)
    if end_key is None or start_key is None:
        return None

    ref_map: dict[str | int, dict] = {}
    for b in ref_bars:
        k = _bar_key(b, timeframe)
        if k is None or k in ref_map:
            return None
        ref_map[k] = b

    if end_key not in ref_map or start_key not in ref_map:
        return None

    stock_base = float(stock_bars[-(rs_period + 1)]["close"])
    stock_end = float(stock_bars[-1]["close"])
    ref_base = float(ref_map[start_key]["close"])
    ref_end = float(ref_map[end_key]["close"])
    if stock_base <= 0.0 or ref_base <= 0.0:
        return None

    stock_roc = (stock_end - stock_base) / stock_base * 100.0
    ref_roc = (ref_end - ref_base) / ref_base * 100.0
    if not (math.isfinite(stock_roc) and math.isfinite(ref_roc)):
        return None
    return stock_roc, ref_roc


def _directional_adx_di_with_reason(
    bars: list[dict] | None,
    period: int = 14,
) -> tuple[tuple[float, float, float] | None, str]:
    """Return ``((adx, plus_di, minus_di), 'ok')`` or ``(None, reason)``."""
    if bars is None or len(bars) < 2 * period + 1:
        return None, "insufficient_bars_for_adx"
    if not _all_bars_valid(bars):
        return None, "invalid_bar_data"

    from app.scoring.stock_scorer import _wilder_smooth

    tr_list: list[float] = []
    plus_dm: list[float] = []
    minus_dm: list[float] = []
    for i in range(1, len(bars)):
        h = float(bars[i]["high"])
        low_ = float(bars[i]["low"])
        pc = float(bars[i - 1]["close"])
        ph = float(bars[i - 1]["high"])
        pl = float(bars[i - 1]["low"])
        tr_list.append(max(h - low_, abs(h - pc), abs(low_ - pc)))
        up_move = h - ph
        down_move = pl - low_
        plus_dm.append(up_move if up_move > down_move and up_move > 0.0 else 0.0)
        minus_dm.append(down_move if down_move > up_move and down_move > 0.0 else 0.0)

    atr_s = _wilder_smooth(tr_list, period)
    pdm_s = _wilder_smooth(plus_dm, period)
    mdm_s = _wilder_smooth(minus_dm, period)
    n = min(len(atr_s), len(pdm_s), len(mdm_s))
    if n == 0 or not math.isfinite(atr_s[-1]) or atr_s[-1] <= 0.0:
        return None, "zero_atr_latest_bar"

    dx_vals: list[float] = []
    for i in range(n):
        atr_v = atr_s[i]
        if not math.isfinite(atr_v) or atr_v <= 0.0:
            continue
        dp = 100.0 * pdm_s[i] / atr_v
        dm = 100.0 * mdm_s[i] / atr_v
        di_sum = dp + dm
        dx_vals.append(100.0 * abs(dp - dm) / di_sum if di_sum > 0.0 else 0.0)

    if len(dx_vals) < period:
        return None, "insufficient_bars_for_adx"
    adx_s = _wilder_smooth(dx_vals, period)
    if not adx_s:
        return None, "insufficient_bars_for_adx"

    latest_atr = atr_s[-1]
    plus_di = 100.0 * pdm_s[-1] / latest_atr
    minus_di = 100.0 * mdm_s[-1] / latest_atr
    adx_val = adx_s[-1]
    if not (math.isfinite(adx_val) and math.isfinite(plus_di) and math.isfinite(minus_di)):
        return None, "invalid_bar_data"
    return (adx_val, plus_di, minus_di), "ok"


def directional_adx_di(
    bars: list[dict] | None,
    period: int = 14,
) -> tuple[float, float, float] | None:
    """Return ``(adx, plus_di, minus_di)`` using Wilder smoothing, or ``None``.

    Requires ``len(bars) >= 2 * period + 1`` and strictly positive finite
    ``atr_s[-1]`` (never carries forward stale DI from an earlier non-flat bar).
    """
    result, _ = _directional_adx_di_with_reason(bars, period)
    return result


def _detect_confirmed_swings(
    bars: list[dict],
    swing_left: int,
    swing_right: int,
) -> tuple[SwingPoint, ...]:
    n = len(bars)
    swings: list[SwingPoint] = []
    for i in range(swing_left, n - swing_right):
        hi = float(bars[i]["high"])
        lo = float(bars[i]["low"])
        is_high = all(
            hi > float(bars[j]["high"])
            for j in range(i - swing_left, i + swing_right + 1)
            if j != i
        )
        is_low = all(
            lo < float(bars[j]["low"])
            for j in range(i - swing_left, i + swing_right + 1)
            if j != i
        )
        if is_high:
            swings.append(SwingPoint(i, hi, "high", i + swing_right))
        if is_low:
            swings.append(SwingPoint(i, lo, "low", i + swing_right))
    return tuple(swings)


def _frame_direction(
    frame_bars: list[dict] | None,
    *,
    ma_type: str,
    ma_period: int,
    slope_lookback: int,
    slope_flat_pct: float,
    direction: Direction,
) -> tuple[str, FrameMarketDir, str]:
    """Classify one frame's direction relative to ``direction`` and in market terms."""
    if not frame_bars:
        return "unavailable", "unavailable", "missing_primary_evidence"
    if not _all_bars_valid(frame_bars):
        return "unavailable", "unavailable", "invalid_bar_data"
    if len(frame_bars) < max(ma_period + slope_lookback - 1, ma_period):
        return "unavailable", "unavailable", "insufficient_bars"

    from app.scoring.stock_scorer import _ema, _slope, _sma

    closes = [float(b["close"]) for b in frame_bars]
    ma_func = _ema if ma_type == "EMA" else _sma
    ma = ma_func(closes, ma_period)
    if len(ma) < slope_lookback or not math.isfinite(ma[-1]) or ma[-1] <= 0.0:
        return "unavailable", "unavailable", "insufficient_bars"

    slope_pct = (_slope(ma, slope_lookback) / ma[-1]) * 100.0
    if not math.isfinite(slope_pct):
        return "unavailable", "unavailable", "invalid_bar_data"

    price_above = closes[-1] > ma[-1]
    price_below = closes[-1] < ma[-1]
    slope_up = slope_pct > slope_flat_pct
    slope_down = slope_pct < -slope_flat_pct

    if price_above and slope_up:
        market_dir: FrameMarketDir = "bullish"
    elif price_below and slope_down:
        market_dir = "bearish"
    else:
        market_dir = "neutral"

    if direction == "Bullish":
        rel = "supports" if market_dir == "bullish" else ("opposes" if market_dir == "bearish" else "neutral")
    else:
        rel = "supports" if market_dir == "bearish" else ("opposes" if market_dir == "bullish" else "neutral")
    return rel, market_dir, "ok"


def _unavailable_result(
    *,
    cfg: dict[str, Any],
    horizon_preset: str,
    direction: Direction,
    reason: str,
) -> MultiFactorTrendResult:
    weights = cfg["weights"]
    factors = tuple(
        TrendFactorResult(
            name=name,
            raw_score=None,
            weight=float(weights[name]),
            contribution=None,
            state="Unavailable",
            reason=reason,
            detail={},
        )
        for name in FACTOR_NAMES
    )
    return MultiFactorTrendResult(
        method="multi_factor",
        threshold_version=cfg["threshold_version"],
        approval_status=cfg["approval_status"],
        enabled=cfg["enabled"],
        horizon_preset=horizon_preset,
        direction_requested=direction,
        data_state="Unavailable",
        measured=False,
        status="CAUTION",
        score=None,
        unrounded_score=None,
        contributions_reconcile=True,
        primary_direction="unavailable",
        secondary_direction="unavailable",
        short_term_momentum="unavailable",
        directional_qualification="unavailable",
        strength=None,
        alignment="Unavailable",
        alignment_ceiling="Missing primary evidence",
        structural_state="unavailable",
        confirmed_swings=(),
        factors=factors,
        reasons=(reason,),
    )


def _scale_rs_diff(diff: float, caution_pct: float, pass_pct: float) -> float:
    ratio = (diff - caution_pct) / (pass_pct - caution_pct)
    return max(0.0, min(100.0, ratio * 100.0))


# ── Main engine ──────────────────────────────────────────────────────────────

def evaluate_multi_factor_trend(
    bars: list[dict],
    *,
    direction: Direction,
    horizon_preset: str,
    config: dict[str, Any] | None = None,
    bars_timeframe: str | None = None,
    market_benchmark_bars: list[dict] | None = None,
    market_benchmark_closes: list[float] | None = None,
    sector_benchmark_bars: list[dict] | None = None,
    sector_benchmark_closes: list[float] | None = None,
    primary_series_bars: Mapping[str, list[dict]] | None = None,
    as_of_index: int | None = None,
) -> MultiFactorTrendResult:
    """Evaluate the 6-factor trend assessment for a single horizon preset."""
    if not isinstance(horizon_preset, str) or horizon_preset not in TIMEFRAME_SPECS:
        raise ValueError(f"Unknown horizon preset: {horizon_preset!r}")
    if direction not in ("Bullish", "Bearish"):
        raise ValueError(f"Unsupported direction: {direction!r}")

    cfg = (
        validate_trend_methods_config(config)
        if config is not None
        else load_trend_methods_config()
    )
    hcfg = cfg["horizons"][horizon_preset]
    weights = cfg["weights"]
    spec = TIMEFRAME_SPECS[horizon_preset]

    if as_of_index is not None:
        if isinstance(as_of_index, bool) or not isinstance(as_of_index, int):
            raise ValueError(f"as_of_index must be an int (not bool), got {as_of_index!r}")
        if as_of_index < 0 or as_of_index >= len(bars):
            raise ValueError(
                f"as_of_index {as_of_index!r} out of range for {len(bars)} bars"
            )
        eval_bars = list(bars[: as_of_index + 1])
        as_of_cutoff: str | int | None = (
            _bar_key(eval_bars[as_of_index], bars_timeframe)
            if bars_timeframe is not None
            else None
        )
    else:
        eval_bars = list(bars)
        as_of_cutoff = None

    if not eval_bars:
        return _unavailable_result(
            cfg=cfg, horizon_preset=horizon_preset, direction=direction, reason="insufficient_bars"
        )
    if not _all_bars_valid(eval_bars):
        return _unavailable_result(
            cfg=cfg, horizon_preset=horizon_preset, direction=direction, reason="invalid_bar_data"
        )
    if bars_timeframe is not None and _has_duplicate_keys(eval_bars, bars_timeframe):
        return _unavailable_result(
            cfg=cfg, horizon_preset=horizon_preset, direction=direction, reason="duplicate_bar_key"
        )

    from app.scoring.stock_scorer import _ema, _roc, _slope, _sma

    closes = [float(b["close"]) for b in eval_bars]
    ma_type = str(hcfg["ma_type"])
    ma_func = _ema if ma_type == "EMA" else _sma
    fast_ma_p = int(hcfg["fast_ma"])
    mid_ma_p = int(hcfg["mid_ma"])
    slow_ma_p = int(hcfg["slow_ma"])
    slope_lb = int(hcfg["slope_lookback"])
    slope_flat = float(hcfg["slope_flat_pct"])

    # ── Factor 1: ma_alignment ───────────────────────────────────────────────
    w_ma = float(weights["ma_alignment"])
    fast_series = ma_func(closes, fast_ma_p)
    mid_series = ma_func(closes, mid_ma_p)
    slow_series = ma_func(closes, slow_ma_p)
    if len(closes) < slow_ma_p or not fast_series or not mid_series or not slow_series:
        f_ma = TrendFactorResult("ma_alignment", None, w_ma, None, "Unavailable", "insufficient_bars", {})
    else:
        c_last = closes[-1]
        f_last, m_last, s_last = fast_series[-1], mid_series[-1], slow_series[-1]
        if direction == "Bullish":
            cnt = int(c_last > f_last) + int(f_last > m_last) + int(m_last > s_last)
        else:
            cnt = int(c_last < f_last) + int(f_last < m_last) + int(m_last < s_last)
        raw_ma = cnt * 100.0 / 3.0
        f_ma = TrendFactorResult(
            "ma_alignment",
            raw_ma,
            w_ma,
            raw_ma * w_ma,
            "Complete",
            "ok",
            {"checks_passed": cnt, "fast_ma": f_last, "mid_ma": m_last, "slow_ma": s_last, "ma_type": ma_type},
        )

    # ── Factor 2: slopes ─────────────────────────────────────────────────────
    w_sl = float(weights["slopes"])
    short_term_momentum: FrameMarketDir = "unavailable"
    if (
        len(fast_series) < slope_lb
        or len(slow_series) < slope_lb
        or fast_series[-1] <= 0.0
        or slow_series[-1] <= 0.0
    ):
        f_sl = TrendFactorResult("slopes", None, w_sl, None, "Unavailable", "insufficient_bars", {})
    else:
        fast_slope_pct = (_slope(fast_series, slope_lb) / fast_series[-1]) * 100.0
        slow_slope_pct = (_slope(slow_series, slope_lb) / slow_series[-1]) * 100.0
        if not (math.isfinite(fast_slope_pct) and math.isfinite(slow_slope_pct)):
            f_sl = TrendFactorResult("slopes", None, w_sl, None, "Unavailable", "invalid_bar_data", {})
        else:
            if fast_slope_pct > slope_flat:
                short_term_momentum = "bullish"
            elif fast_slope_pct < -slope_flat:
                short_term_momentum = "bearish"
            else:
                short_term_momentum = "neutral"

            def _slope_credit(pct: float) -> float:
                if direction == "Bullish":
                    if pct > slope_flat:
                        return 1.0
                    if abs(pct) <= slope_flat:
                        return 0.5
                    return 0.0
                if pct < -slope_flat:
                    return 1.0
                if abs(pct) <= slope_flat:
                    return 0.5
                return 0.0

            raw_sl = (0.4 * _slope_credit(fast_slope_pct) + 0.6 * _slope_credit(slow_slope_pct)) * 100.0
            f_sl = TrendFactorResult(
                "slopes",
                raw_sl,
                w_sl,
                raw_sl * w_sl,
                "Complete",
                "ok",
                {"fast_slope_pct": fast_slope_pct, "slow_slope_pct": slow_slope_pct, "slope_flat_pct": slope_flat},
            )

    # ── Factor 3: market_structure ───────────────────────────────────────────
    w_ms = float(weights["market_structure"])
    confirmed_swings = _detect_confirmed_swings(
        eval_bars, int(hcfg["swing_left"]), int(hcfg["swing_right"])
    )
    highs = [s for s in confirmed_swings if s.kind == "high"]
    lows = [s for s in confirmed_swings if s.kind == "low"]
    structural_state: StructuralState = "unavailable"
    if len(highs) < 2 or len(lows) < 2:
        f_ms = TrendFactorResult(
            "market_structure",
            None,
            w_ms,
            None,
            "Unavailable",
            "insufficient_confirmed_swings",
            {"confirmed_highs": len(highs), "confirmed_lows": len(lows)},
        )
    else:
        h1, h2 = highs[-2], highs[-1]
        l1, l2 = lows[-2], lows[-1]
        if h2.price > h1.price and l2.price > l1.price:
            label: StructuralState = "rising"
        elif h2.price < h1.price and l2.price < l1.price:
            label = "falling"
        elif h2.price > h1.price and l2.price < l1.price:
            label = "expanding"
        else:
            label = "consolidating"

        reversal_warning = (
            closes[-1] < l2.price if direction == "Bullish" else closes[-1] > h2.price
        )
        aligned_label = "rising" if direction == "Bullish" else "falling"
        opposite_label = "falling" if direction == "Bullish" else "rising"

        if label == aligned_label:
            raw_ms = 30.0 if reversal_warning else 100.0
        elif label == "consolidating":
            raw_ms = 25.0 if reversal_warning else 50.0
        elif label == "expanding":
            raw_ms = 20.0 if reversal_warning else 40.0
        elif label == opposite_label:
            raw_ms = 0.0
        else:
            raw_ms = 0.0

        structural_state = "reversal_risk" if reversal_warning else label
        f_ms = TrendFactorResult(
            "market_structure",
            raw_ms,
            w_ms,
            raw_ms * w_ms,
            "Complete",
            "ok",
            {
                "structure": label,
                "reversal_warning": reversal_warning,
                "h1": h1.price,
                "h2": h2.price,
                "l1": l1.price,
                "l2": l2.price,
            },
        )

    # ── Factor 4: directional_strength ───────────────────────────────────────
    w_ds = float(weights["directional_strength"])
    adx_period = int(hcfg["adx_period"])
    adx_pass = float(hcfg["adx_pass"])
    adx_caution = float(hcfg["adx_caution"])
    min_spread = float(hcfg["adx_di_min_spread"])
    strength: float | None = None
    di_supports: bool | None = None

    if len(eval_bars) < 2 * adx_period + 1:
        f_ds = TrendFactorResult(
            "directional_strength", None, w_ds, None, "Unavailable", "insufficient_bars_for_adx", {}
        )
    else:
        adx_di, adx_reason = _directional_adx_di_with_reason(eval_bars, adx_period)
        if adx_di is None:
            f_ds = TrendFactorResult(
                "directional_strength", None, w_ds, None, "Unavailable", adx_reason, {}
            )
        else:
            adx_val, plus_di, minus_di = adx_di
            strength = adx_val
            spread = (plus_di - minus_di) if direction == "Bullish" else (minus_di - plus_di)
            di_supports = spread > min_spread
            if not di_supports:
                raw_ds = 0.0
                if plus_di == minus_di:
                    ds_reason = "di_tie"
                elif spread > 0.0:
                    ds_reason = "di_spread_below_min"
                else:
                    ds_reason = "di_opposes_direction"
            elif adx_val >= adx_pass:
                raw_ds = 100.0
                ds_reason = "ok"
            elif adx_val >= adx_caution:
                raw_ds = 50.0 + 50.0 * (adx_val - adx_caution) / (adx_pass - adx_caution)
                ds_reason = "ok"
            else:
                raw_ds = 0.0
                ds_reason = "weak_adx"

            f_ds = TrendFactorResult(
                "directional_strength",
                raw_ds,
                w_ds,
                raw_ds * w_ds,
                "Complete",
                ds_reason,
                {
                    "adx": adx_val,
                    "plus_di": plus_di,
                    "minus_di": minus_di,
                    "spread": spread,
                    "di_supports": di_supports,
                },
            )

    # ── Factor 5: relative_strength ──────────────────────────────────────────
    w_rs = float(weights["relative_strength"])
    rs_period = int(hcfg["rs_period"])
    rs_pass_pct = float(hcfg["rs_pass_pct"])
    rs_caution_pct = float(hcfg["rs_caution_pct"])

    def _eval_ref(
        ref_bars: list[dict] | None,
        ref_closes: list[float] | None,
        missing_reason: str,
    ) -> tuple[bool, float | None, float | None, bool, str]:
        if ref_bars is not None:
            if as_of_index is not None:
                filtered, f_reason = _filter_external_series_as_of(ref_bars, bars_timeframe, as_of_cutoff)
                if filtered is None:
                    return False, None, None, False, f_reason
                pair = _aligned_roc_pair(eval_bars, filtered, rs_period, timeframe=bars_timeframe)
            else:
                if bars_timeframe is not None and _has_duplicate_keys(ref_bars, bars_timeframe):
                    return False, None, None, False, "duplicate_bar_key"
                pair = _aligned_roc_pair(eval_bars, ref_bars, rs_period, timeframe=bars_timeframe)
            if pair is None:
                return False, None, None, False, "benchmark_endpoint_mismatch"
            stock_roc, ref_roc = pair
            diff = (stock_roc - ref_roc) if direction == "Bullish" else -(stock_roc - ref_roc)
            return True, diff, _scale_rs_diff(diff, rs_caution_pct, rs_pass_pct), True, "ok"

        if ref_closes is not None:
            if as_of_index is not None:
                return False, None, None, False, "undated_benchmark_with_as_of"
            if len(ref_closes) <= rs_period or not all(
                not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(float(v)) and float(v) > 0.0
                for v in ref_closes
            ):
                return False, None, None, False, missing_reason
            stock_roc = _roc(closes, rs_period)
            ref_roc = _roc([float(v) for v in ref_closes], rs_period)
            diff = (stock_roc - ref_roc) if direction == "Bullish" else -(stock_roc - ref_roc)
            if not math.isfinite(diff):
                return False, None, None, False, "invalid_bar_data"
            return True, diff, _scale_rs_diff(diff, rs_caution_pct, rs_pass_pct), False, "ok"

        return False, None, None, False, missing_reason

    if len(closes) <= rs_period:
        f_rs = TrendFactorResult("relative_strength", None, w_rs, None, "Unavailable", "insufficient_bars", {})
    else:
        mkt_ok, mkt_diff, mkt_score, mkt_aligned, mkt_reason = _eval_ref(
            market_benchmark_bars, market_benchmark_closes, "market_benchmark_unavailable"
        )
        sec_ok, sec_diff, sec_score, sec_aligned, sec_reason = _eval_ref(
            sector_benchmark_bars, sector_benchmark_closes, "no_rs_references"
        )
        if len(closes) >= 2 * rs_period + 1:
            stock_roc = _roc(closes, rs_period)
            self_roc = _roc(closes[:-rs_period], rs_period)
            self_diff: float | None = (
                (stock_roc - self_roc) if direction == "Bullish" else -(stock_roc - self_roc)
            )
            self_score: float | None = _scale_rs_diff(self_diff, rs_caution_pct, rs_pass_pct)
            self_ok = True
            self_reason = "ok"
        else:
            self_ok = False
            self_diff = None
            self_score = None
            self_reason = "insufficient_bars"

        avail_scores = [s for s in (mkt_score, sec_score, self_score) if s is not None]
        rs_detail = {
            "market_available": mkt_ok,
            "sector_available": sec_ok,
            "self_available": self_ok,
            "market_diff": mkt_diff,
            "sector_diff": sec_diff,
            "self_diff": self_diff,
            "market_score": mkt_score,
            "sector_score": sec_score,
            "self_score": self_score,
            "market_date_aligned": mkt_aligned,
            "sector_date_aligned": sec_aligned,
            "market_reason": mkt_reason,
            "sector_reason": sec_reason,
            "self_reason": self_reason,
        }
        if not avail_scores:
            f_rs = TrendFactorResult(
                "relative_strength", None, w_rs, None, "Unavailable", "no_rs_references", rs_detail
            )
        elif len(avail_scores) < 3:
            raw_rs = sum(avail_scores) / len(avail_scores)
            f_rs = TrendFactorResult(
                "relative_strength", raw_rs, w_rs, raw_rs * w_rs, "Partial", "partial_rs_references", rs_detail
            )
        else:
            raw_rs = sum(avail_scores) / 3.0
            f_rs = TrendFactorResult(
                "relative_strength", raw_rs, w_rs, raw_rs * w_rs, "Complete", "ok", rs_detail
            )

    # ── Factor 6: higher_timeframe (Q8 / Q14 / Q43) ──────────────────────────
    w_htf = float(weights["higher_timeframe"])
    htf_ma_p = int(hcfg["htf_ma_period"])
    htf_sl_lb = int(hcfg["htf_slope_lookback"])

    def _resolve_primary_frame(tf: str) -> tuple[list[dict] | None, str | None, str]:
        provided = primary_series_bars.get(tf) if primary_series_bars is not None else None
        if provided is not None:
            if as_of_index is not None:
                filtered, f_reason = _filter_primary_series_as_of(
                    list(provided), tf=tf, bars_timeframe=bars_timeframe, as_of_cutoff=as_of_cutoff
                )
                return filtered, None, f_reason
            if _has_duplicate_keys(list(provided), tf):
                return None, None, "duplicate_bar_key"
            return list(provided), None, "ok"
        if len(spec.primary) == 1 and bars_timeframe is not None and bars_timeframe == spec.primary[0]:
            return eval_bars, "input_bars", "ok"
        return None, None, "missing_primary_evidence"

    frame_results: dict[str, tuple[str, FrameMarketDir, str]] = {}
    latest_frame_keys: dict[str, str | int] = {}
    htf_source: str | None = None
    for tf in spec.primary:
        fbars, src, r_reason = _resolve_primary_frame(tf)
        if src is not None:
            htf_source = src
        if fbars is None:
            frame_results[tf] = ("unavailable", "unavailable", r_reason)
        else:
            rel_d, mkt_d, fd_reason = _frame_direction(
                fbars,
                ma_type=ma_type,
                ma_period=htf_ma_p,
                slope_lookback=htf_sl_lb,
                slope_flat_pct=slope_flat,
                direction=direction,
            )
            frame_results[tf] = (rel_d, mkt_d, fd_reason)
            if fbars:
                lk = _bar_key(fbars[-1], tf)
                if lk is not None:
                    latest_frame_keys[tf] = lk

    dom_tf = spec.primary[0]
    dom_rel, primary_direction, _ = frame_results[dom_tf]
    if len(spec.primary) == 2:
        sup_tf = spec.primary[1]
        sup_rel, secondary_direction, _ = frame_results[sup_tf]
        pair = (dom_rel, sup_rel)
        if "unavailable" in pair:
            alignment: AlignmentLabel = "Unavailable"
            alignment_ceiling = "Missing primary evidence"
            raw_htf: float | None = None
            htf_state: DataState = "Unavailable"
            htf_reason = "missing_primary_evidence"
        elif pair == ("supports", "supports"):
            alignment, alignment_ceiling, raw_htf, htf_state, htf_reason = (
                "Fully aligned", "Usual checks", 100.0, "Complete", "ok"
            )
        elif pair == ("supports", "neutral"):
            alignment, alignment_ceiling, raw_htf, htf_state, htf_reason = (
                "Partially aligned", "Conditional on validated profile rules", 70.0, "Complete", "ok"
            )
        elif pair == ("supports", "opposes"):
            alignment, alignment_ceiling, raw_htf, htf_state, htf_reason = (
                "Conflicting", "No PASS for conflicting primary frames", 35.0, "Complete", "conflicting_primary_frames"
            )
        elif pair == ("neutral", "supports"):
            alignment, alignment_ceiling, raw_htf, htf_state, htf_reason = (
                "Emerging", "Review only", 55.0, "Complete", "ok"
            )
        elif pair == ("opposes", "supports"):
            alignment, alignment_ceiling, raw_htf, htf_state, htf_reason = (
                "Countertrend", "Diagnostics", 15.0, "Complete", "ok"
            )
        elif pair == ("opposes", "opposes"):
            alignment, alignment_ceiling, raw_htf, htf_state, htf_reason = (
                "Opposite", "Diagnostics", 0.0, "Complete", "ok"
            )
        else:
            alignment, alignment_ceiling, raw_htf, htf_state, htf_reason = (
                "Indeterminate", "Cannot establish direction", None, "Partial", "indeterminate_alignment"
            )
    else:
        secondary_direction = "unavailable"
        if dom_rel == "supports":
            alignment, alignment_ceiling, raw_htf, htf_state, htf_reason = (
                "Fully aligned", "Usual checks", 100.0, "Complete", "ok"
            )
        elif dom_rel == "neutral":
            alignment, alignment_ceiling, raw_htf, htf_state, htf_reason = (
                "Emerging", "Review only", 50.0, "Complete", "ok"
            )
        elif dom_rel == "opposes":
            alignment, alignment_ceiling, raw_htf, htf_state, htf_reason = (
                "Opposite", "Diagnostics", 0.0, "Complete", "ok"
            )
        else:
            alignment, alignment_ceiling, raw_htf, htf_state, htf_reason = (
                "Unavailable", "Missing primary evidence", None, "Unavailable", "missing_primary_evidence"
            )

    htf_detail: dict[str, Any] = {
        "dominant_timeframe": dom_tf,
        "alignment": alignment,
        "alignment_ceiling": alignment_ceiling,
        "latest_frame_keys": latest_frame_keys,
    }
    if htf_source is not None:
        htf_detail["source"] = htf_source
    f_htf = TrendFactorResult(
        "higher_timeframe",
        raw_htf,
        w_htf,
        (raw_htf * w_htf) if raw_htf is not None else None,
        htf_state,
        htf_reason,
        htf_detail,
    )

    # ── Composite aggregation & gates (no silent renormalization) ────────────
    factors = (f_ma, f_sl, f_ms, f_ds, f_rs, f_htf)
    reasons_list: list[str] = []
    for f in factors:
        if f.reason != "ok" and f.reason not in reasons_list:
            reasons_list.append(f.reason)

    if any(f.raw_score is None for f in factors):
        if all(f.raw_score is None for f in factors):
            data_state: DataState = "Unavailable"
        else:
            data_state = "Partial"
        if "incomplete_factors" not in reasons_list:
            reasons_list.append("incomplete_factors")
        return MultiFactorTrendResult(
            method="multi_factor",
            threshold_version=cfg["threshold_version"],
            approval_status=cfg["approval_status"],
            enabled=cfg["enabled"],
            horizon_preset=horizon_preset,
            direction_requested=direction,
            data_state=data_state,
            measured=False,
            status="CAUTION",
            score=None,
            unrounded_score=None,
            contributions_reconcile=True,
            primary_direction=primary_direction,
            secondary_direction=secondary_direction,
            short_term_momentum=short_term_momentum,
            directional_qualification="unavailable",
            strength=strength,
            alignment=alignment,
            alignment_ceiling=alignment_ceiling,
            structural_state=structural_state,
            confirmed_swings=confirmed_swings,
            factors=factors,
            reasons=tuple(reasons_list),
        )

    recomputed_sum = sum(
        f.raw_score * f.weight for f in factors if f.raw_score is not None
    )
    unrounded_score = sum(f.contribution for f in factors if f.contribution is not None)
    score = max(0, min(100, round(unrounded_score)))
    reconciles = (
        math.isfinite(unrounded_score)
        and math.isfinite(recomputed_sum)
        and math.isclose(recomputed_sum, unrounded_score, abs_tol=1e-9)
    )
    data_state = "Partial" if any(f.state == "Partial" for f in factors) else "Complete"

    pass_thresh = float(cfg["status_thresholds"]["pass"])
    caution_thresh = float(cfg["status_thresholds"]["caution"])
    if score >= pass_thresh:
        status: Status = "PASS"
    elif score >= caution_thresh:
        status = "CAUTION"
    else:
        status = "REJECT"

    # Q43 ceiling
    if alignment in _Q43_CAUTION_ALIGNMENTS and status == "PASS":
        status = "CAUTION"

    min_qual = float(cfg["minimum_trend_qualification"])
    if (
        score >= min_qual
        and di_supports is True
        and alignment not in _QUAL_DISQUALIFYING_ALIGNMENTS
    ):
        qual: DirectionalQual = "qualified"
    else:
        qual = "unqualified"

    if not reasons_list:
        reasons_list.append("ok")

    return MultiFactorTrendResult(
        method="multi_factor",
        threshold_version=cfg["threshold_version"],
        approval_status=cfg["approval_status"],
        enabled=cfg["enabled"],
        horizon_preset=horizon_preset,
        direction_requested=direction,
        data_state=data_state,
        measured=True,
        status=status,
        score=score,
        unrounded_score=unrounded_score,
        contributions_reconcile=reconciles,
        primary_direction=primary_direction,
        secondary_direction=secondary_direction,
        short_term_momentum=short_term_momentum,
        directional_qualification=qual,
        strength=strength,
        alignment=alignment,
        alignment_ceiling=alignment_ceiling,
        structural_state=structural_state,
        confirmed_swings=confirmed_swings,
        factors=factors,
        reasons=tuple(reasons_list),
    )


# ── Cross-method comparison ──────────────────────────────────────────────────

def compare_trend_methods(
    symbol: str,
    *,
    direction: Direction,
    horizon: str,
    horizon_preset: str,
    bars: list[dict],
    benchmark_candles: list[dict] | None = None,
    sector_benchmark_bars: list[dict] | None = None,
    primary_series_bars: Mapping[str, list[dict]] | None = None,
    bars_timeframe: str | None = None,
    overrides: dict[str, Any] | None = None,
    trend_methods_config: dict[str, Any] | None = None,
    allow_trial_multi_factor: bool = False,
    as_of_index: int | None = None,
) -> list[MethodComparisonRow]:
    """Compare all four trend methods on the same shared inputs."""
    from app.scoring.stock_scorer import _horizon_cfg, score_stock

    cfg_mf = (
        validate_trend_methods_config(trend_methods_config)
        if trend_methods_config is not None
        else load_trend_methods_config()
    )

    if as_of_index is not None:
        if isinstance(as_of_index, bool) or not isinstance(as_of_index, int):
            raise ValueError(f"as_of_index must be an int (not bool), got {as_of_index!r}")
        if as_of_index < 0 or as_of_index >= len(bars):
            raise ValueError(
                f"as_of_index {as_of_index!r} out of range for {len(bars)} bars"
            )
        classic_bars = list(bars[: as_of_index + 1])
        cutoff = _bar_key(classic_bars[as_of_index], bars_timeframe) if bars_timeframe is not None else None
        if benchmark_candles is not None:
            classic_bench, _ = _filter_external_series_as_of(benchmark_candles, bars_timeframe, cutoff)
        else:
            classic_bench = None
    else:
        classic_bars = list(bars)
        classic_bench = list(benchmark_candles) if benchmark_candles is not None else None

    rows: list[MethodComparisonRow] = []
    classic_trend_cfg = copy.deepcopy(_horizon_cfg(horizon)["trend"])  # type: ignore[arg-type]
    if classic_bench:
        ov_rs = (overrides or {}).get("rs_period")
        rs_p = int(ov_rs) if ov_rs is not None else int(classic_trend_cfg["relative_strength"]["rs_period"])
        # Without a timeframe the date alignment cannot be verified, so the
        # benchmark is dropped rather than fed to Classic's positional _roc.
        if (
            bars_timeframe is None
            or rs_p < 1
            or len(classic_bars) <= rs_p
            or len(classic_bench) <= rs_p
            or _aligned_roc_pair(classic_bars, classic_bench, rs_p, timeframe=bars_timeframe) is None
            or _bar_key(classic_bench[-1], bars_timeframe) != _bar_key(classic_bars[-1], bars_timeframe)
            or _bar_key(classic_bench[-(rs_p + 1)], bars_timeframe) != _bar_key(classic_bars[-(rs_p + 1)], bars_timeframe)
        ):
            classic_bench = None
    for method in ("additive", "crossover", "relative_strength"):
        ov = dict(overrides or {})
        ov["trend_method"] = method
        card = score_stock(
            symbol,
            direction,
            horizon,  # type: ignore[arg-type]
            classic_bars,
            overrides=ov,
            benchmark_candles=classic_bench,
            scoring_mode="stock",
        )
        trend_rule = next(r for r in card.rules if r.name == "trend")
        t_detail = copy.deepcopy(trend_rule.detail)
        t_reason = str(t_detail.get("reason", "ok"))
        rows.append(
            MethodComparisonRow(
                method=method,
                measured=trend_rule.measured,
                status=trend_rule.status,
                score=trend_rule.score if trend_rule.measured else None,
                unrounded_score=float(trend_rule.score) if trend_rule.measured and trend_rule.score is not None else None,
                data_state="Complete" if trend_rule.measured else "Unavailable",
                reason=t_reason,
                detail=t_detail,
                weights_frozen=copy.deepcopy(classic_trend_cfg),
            )
        )

    if not cfg_mf["enabled"] and not allow_trial_multi_factor:
        rows.append(
            MethodComparisonRow(
                method="multi_factor",
                measured=False,
                status="REJECT",
                score=None,
                unrounded_score=None,
                data_state="Unavailable",
                reason="formula_not_enabled",
                detail={
                    "method": "multi_factor",
                    "reason": "formula_not_enabled",
                    "threshold_version": cfg_mf["threshold_version"],
                    "approval_status": cfg_mf["approval_status"],
                    "approved": False,
                    "score": None,
                    "unrounded_score": None,
                },
                weights_frozen=copy.deepcopy(cfg_mf["weights"]),
            )
        )
    else:
        mf = evaluate_multi_factor_trend(
            bars,
            direction=direction,
            horizon_preset=horizon_preset,
            config=cfg_mf,
            bars_timeframe=bars_timeframe,
            market_benchmark_bars=benchmark_candles,
            sector_benchmark_bars=sector_benchmark_bars,
            primary_series_bars=primary_series_bars,
            as_of_index=as_of_index,
        )
        rows.append(
            MethodComparisonRow(
                method="multi_factor",
                measured=mf.measured,
                status=mf.status,
                score=mf.score,
                unrounded_score=mf.unrounded_score,
                data_state=mf.data_state,
                reason=mf.reasons[0] if mf.reasons else "ok",
                detail=mf.to_detail_dict(),
                weights_frozen=copy.deepcopy(cfg_mf["weights"]),
            )
        )

    return rows
