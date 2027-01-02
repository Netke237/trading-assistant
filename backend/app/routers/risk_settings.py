"""GET/POST /settings/risk — read and persist premium_stop_pct from risk_rules.yaml."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from app.services import portfolio_risk, alert_generator, live_trading
from app.services.atomic_yaml import atomic_write_yaml
from app.routers import scan as scan_router

router = APIRouter(prefix='/settings', tags=['settings'])

_RISK_PATH = Path(__file__).parent.parent.parent / 'config' / 'risk_rules.yaml'
_SETTINGS_PATH = Path(__file__).parent.parent.parent / 'config' / 'settings.yaml'


def _load_settings() -> dict:
    if _SETTINGS_PATH.exists():
        return yaml.safe_load(_SETTINGS_PATH.read_text()) or {}
    return {}


def _save_settings(data: dict) -> None:
    atomic_write_yaml(
        _SETTINGS_PATH, data, default_flow_style=False, allow_unicode=True
    )


_CAP_FIELDS = {'phoneLiveMaxDailyOrders', 'phoneLiveMaxDailyNotionalPct'}

# DOCC-4 / decision DOCC-9.3B-D1-ACCEPT-COMMENT-LOSS-2026-09-28: every save
# rewrites the whole file with yaml.dump, which drops every comment. The header
# says so, and is re-written by every save so the save cannot erase it.
RISK_RULES_HEADER = (
    "# backend/config/risk_rules.yaml\n"
    "# Settings > Risk rewrites this whole file on save and DROPS EVERY COMMENT\n"
    "# except these header lines. Keep notes about these values elsewhere.\n"
)


def _load_risk(*, strict: bool = False) -> dict:
    if strict:
        with open(_RISK_PATH) as f:
            return yaml.safe_load(f)
    if _RISK_PATH.exists():
        with open(_RISK_PATH) as f:
            return yaml.safe_load(f) or {}
    return {}


def _save_risk(data: dict) -> None:
    atomic_write_yaml(
        _RISK_PATH, data, header=RISK_RULES_HEADER,
        default_flow_style=False, sort_keys=False,
    )


class RiskConfig(BaseModel):
    # P2-02 (decision Q7): capped at 0.99. 1.0 is not a stop but a total loss
    # (threshold entry x 0 = $0.00, which neither alert engine fires on), and
    # 0.99 is the same maximum the per-position editors accept
    # (frontend/lib/premiumStop.ts PREMIUM_STOP_MAX_PCT). GET below returns a
    # stored value UNCLAMPED, so a legacy 1.0 is visible to the Settings page,
    # which warns about it and saves 0.99.
    premiumStopPct: float = Field(
        default=0.60,
        ge=0.10,
        le=0.99,
        description='Stop out when option loses this fraction of premium (0.60 = 60% loss)',
    )
    portfolioValue: Optional[float] = Field(
        default=None,
        gt=0.0,
        allow_inf_nan=False,
        description='Total account value used as exposure denominator ($)',
    )
    maxSinglePositionPct: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description='Max single-trade exposure as a fraction of portfolio value',
    )
    maxLossPerTradePct: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description='Max acceptable loss at the exit-plan final stop, as a fraction of portfolio value. Also caps option premium per trade (min with maxSinglePositionPct)',
    )
    maxTotalExposurePct: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description='Max total exposure across all positions as a fraction of portfolio value',
    )
    # STOCK-SENDS (decision STOCK-SENDS-STOCK-CAPS-2026-09-27): the stock caps,
    # on dollar value (price x shares) as a fraction of portfolio value.
    maxSingleStockPositionPct: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description='Max single STOCK position (price x shares) as a fraction of portfolio value',
    )
    maxTotalStockExposurePct: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description='Max total STOCK exposure across stock positions as a fraction of portfolio value',
    )
    maxConcurrentPositions: Optional[int] = Field(
        default=None,
        ge=1,
        description='Maximum number of open positions at any time',
    )
    maxDailyRecommendations: Optional[int] = Field(
        default=None,
        ge=1,
        description='Maximum scan recommendations allowed per day',
    )
    targetT1Pct: float = Field(
        default=0.20,
        ge=0.01,
        le=5.0,
        description='First profit-target level, as a fraction of premium (0.20 = 20%)',
    )
    targetT2Pct: float = Field(
        default=0.35,
        ge=0.01,
        le=5.0,
        description='Second profit-target level, as a fraction of premium (0.35 = 35%)',
    )
    targetT3Pct: float = Field(
        default=0.50,
        ge=0.01,
        le=5.0,
        description='Third profit-target level, as a fraction of premium (0.50 = 50%)',
    )
    # MOBILE-P4: the caps on live orders sent from the phone (phone_live.yaml).
    phoneLiveMaxDailyOrders: Optional[int] = Field(
        default=None,
        ge=0,
        strict=True,
        description='Max live orders from the phone per day',
    )
    phoneLiveMaxDailyNotionalPct: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        strict=True,
        description='Max live premium from the phone per day, as a fraction of portfolio value',
    )

    @model_validator(mode='after')
    def check_target_order(self) -> 'RiskConfig':
        if not (self.targetT1Pct <= self.targetT2Pct <= self.targetT3Pct):
            raise ValueError(
                f"Profit targets must be non-decreasing: T1 ({self.targetT1Pct}) <= "
                f"T2 ({self.targetT2Pct}) <= T3 ({self.targetT3Pct})"
            )
        return self


@router.get('/risk')
async def get_risk_settings() -> dict:
    try:
        cfg = _load_risk(strict=True)
        if not isinstance(cfg, dict):
            raise portfolio_risk.AccountValueError("Invalid server account value: risk config must be a mapping")
        server_value = portfolio_risk.account_value(cfg)
    except (portfolio_risk.AccountValueError, OSError, yaml.YAMLError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    rr = cfg.get('reward_risk', {})
    portfolio = cfg.get('portfolio', {})
    # No defaults: a missing or unusable live cap refuses orders, so it is null.
    phone_live = live_trading.read_caps_file()
    live_orders = phone_live.get('max_daily_orders')
    live_pct = phone_live.get('max_daily_notional_pct')
    return {
        'premiumStopPct': float(rr.get('premium_stop_pct', 0.60)),
        'portfolioValue': server_value,
        'portfolioValueUpdatedAt': portfolio.get('portfolio_value_updated_at'),
        'maxSinglePositionPct': float(portfolio.get('max_single_position_pct', 0.05)),
        'maxLossPerTradePct': float(portfolio.get('max_loss_per_trade_pct', 0.0375)),
        'maxTotalExposurePct': float(portfolio.get('max_total_exposure_pct', 0.25)),
        'maxSingleStockPositionPct': float(portfolio.get(
            'max_single_stock_position_pct', portfolio_risk.STOCK_SINGLE_DEFAULT)),
        'maxTotalStockExposurePct': float(portfolio.get(
            'max_total_stock_exposure_pct', portfolio_risk.STOCK_TOTAL_DEFAULT)),
        'maxConcurrentPositions': int(portfolio.get('max_concurrent_positions', 10)),
        'maxDailyRecommendations': int(portfolio.get('max_daily_recommendations', 5)),
        'targetT1Pct': float(rr.get('target_t1_pct', 0.20)),
        'targetT2Pct': float(rr.get('target_t2_pct', 0.35)),
        'targetT3Pct': float(rr.get('target_t3_pct', 0.50)),
        'phoneLiveMaxDailyOrders': live_orders if live_trading.valid_daily_orders(live_orders) else None,
        'phoneLiveMaxDailyNotionalPct': float(live_pct) if live_trading.valid_notional_pct(live_pct) else None,
    }


@router.post('/risk')
async def save_risk_settings(body: RiskConfig) -> dict:
    caps = {
        key: value for key, value in (
            ('max_daily_orders', body.phoneLiveMaxDailyOrders),
            ('max_daily_notional_pct', body.phoneLiveMaxDailyNotionalPct),
        ) if value is not None
    }
    # risk_rules.yaml is hashed into the horizon evidence, comments included, so
    # a save that changes only the live caps must not rewrite it.
    caps_only = bool(caps) and body.model_fields_set <= _CAP_FIELDS
    cfg = _load_risk()
    if not caps_only:
        stored = copy.deepcopy(cfg)
        _apply_risk(cfg, body)
        if not caps or cfg != stored:
            _save_risk(cfg)
    if caps:
        atomic_write_yaml(
            live_trading.CAPS_PATH, {**live_trading.read_caps_file(), **caps},
            default_flow_style=False, sort_keys=False,
        )
    # Clear in-memory caches so the new value takes effect without a restart
    portfolio_risk._load_config.cache_clear()
    alert_generator._load_risk_config.cache_clear()
    scan_router._rr_cfg.cache_clear()
    rr = cfg.get('reward_risk', {})
    return {
        'premiumStopPct': rr.get('premium_stop_pct', body.premiumStopPct),
        'portfolioValue': body.portfolioValue,
        'portfolioValueUpdatedAt': cfg.get('portfolio', {}).get('portfolio_value_updated_at'),
        'maxSinglePositionPct': body.maxSinglePositionPct,
        'maxLossPerTradePct': body.maxLossPerTradePct,
        'maxTotalExposurePct': body.maxTotalExposurePct,
        'maxSingleStockPositionPct': body.maxSingleStockPositionPct,
        'maxTotalStockExposurePct': body.maxTotalStockExposurePct,
        'maxConcurrentPositions': body.maxConcurrentPositions,
        'maxDailyRecommendations': body.maxDailyRecommendations,
        'targetT1Pct': rr.get('target_t1_pct', body.targetT1Pct),
        'targetT2Pct': rr.get('target_t2_pct', body.targetT2Pct),
        'targetT3Pct': rr.get('target_t3_pct', body.targetT3Pct),
        'phoneLiveMaxDailyOrders': body.phoneLiveMaxDailyOrders,
        'phoneLiveMaxDailyNotionalPct': body.phoneLiveMaxDailyNotionalPct,
    }


def _apply_risk(cfg: dict, body: RiskConfig) -> None:
    """Put the request's risk_rules.yaml values into `cfg`."""
    if 'reward_risk' not in cfg:
        cfg['reward_risk'] = {}
    cfg['reward_risk']['premium_stop_pct'] = body.premiumStopPct
    cfg['reward_risk']['target_t1_pct'] = body.targetT1Pct
    cfg['reward_risk']['target_t2_pct'] = body.targetT2Pct
    cfg['reward_risk']['target_t3_pct'] = body.targetT3Pct
    if 'portfolio' not in cfg:
        cfg['portfolio'] = {}
    if body.portfolioValue is not None:
        # Server-side stamp, set only when the value actually changes. The
        # request model has no field for it, so a client-sent value is ignored.
        if cfg['portfolio'].get('portfolio_value') != body.portfolioValue:
            cfg['portfolio']['portfolio_value_updated_at'] = (
                datetime.now(timezone.utc).isoformat())
        cfg['portfolio']['portfolio_value'] = body.portfolioValue
    if body.maxSinglePositionPct is not None:
        cfg['portfolio']['max_single_position_pct'] = body.maxSinglePositionPct
    if body.maxLossPerTradePct is not None:
        cfg['portfolio']['max_loss_per_trade_pct'] = body.maxLossPerTradePct
    if body.maxTotalExposurePct is not None:
        cfg['portfolio']['max_total_exposure_pct'] = body.maxTotalExposurePct
    if body.maxSingleStockPositionPct is not None:
        cfg['portfolio']['max_single_stock_position_pct'] = body.maxSingleStockPositionPct
    if body.maxTotalStockExposurePct is not None:
        cfg['portfolio']['max_total_stock_exposure_pct'] = body.maxTotalStockExposurePct
    if body.maxConcurrentPositions is not None:
        cfg['portfolio']['max_concurrent_positions'] = body.maxConcurrentPositions
    if body.maxDailyRecommendations is not None:
        cfg['portfolio']['max_daily_recommendations'] = body.maxDailyRecommendations


class SchedulingConfig(BaseModel):
    """Operator timezone (Part 1) — governs jobs that only need some quiet,
    convenient local hour (nightly ingestion/EDGAR/S&P 500/tuning, audit-log
    rotation). Does NOT govern anything tracking real NYSE hours (e.g. the
    strategy-watch EOD trigger) — those stay pinned to America/New_York
    regardless of this setting; see app/services/scheduling_tz.py."""
    timezone: str = Field(default="Europe/Berlin", description="IANA timezone name, e.g. 'Europe/Berlin'")
    history_years: int | None = Field(default=None, ge=1, le=20)


@router.get('/scheduling', response_model=SchedulingConfig)
def get_scheduling() -> SchedulingConfig:
    from app.services.scheduling_tz import operator_timezone_name
    from app.services.history_retention import history_years
    return SchedulingConfig(timezone=operator_timezone_name(), history_years=history_years())


@router.put('/scheduling', response_model=SchedulingConfig)
async def put_scheduling(cfg: SchedulingConfig) -> SchedulingConfig:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        ZoneInfo(cfg.timezone)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail=f"unknown timezone {cfg.timezone!r}")
    data = _load_settings()
    data.setdefault('scheduling', {})['timezone'] = cfg.timezone
    if cfg.history_years is not None:
        data['scheduling']['history_years'] = cfg.history_years
    _save_settings(data)
    # A changed operator zone makes get_or_rebuild_scheduler return a new, EMPTY
    # scheduler, so the nightly confidence job is scheduled again here.
    try:
        from app.services import confidence_schedule_store as _conf_store_mod
        from app.services import confidence_scheduler as _conf_sched
        _conf_cfg = _conf_store_mod.confidence_schedule_store.get()
        _conf_sched.configure(_conf_cfg["enabled"], _conf_cfg["time"])
    except Exception as exc:
        __import__("logging").getLogger(__name__).warning("confidence schedule re-apply failed: %s", exc)
    from app.services.history_retention import history_years
    return SchedulingConfig(timezone=cfg.timezone, history_years=history_years(data))
