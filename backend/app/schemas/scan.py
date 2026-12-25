from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.horizon_profiles import TunedHorizon


class ContinuousScanConfig(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    enabled: bool = False
    cadence_minutes: int = Field(default=60, ge=5, le=1440)


class ContinuousScanStatus(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    running: bool
    last_run_at: str | None = None
    next_run_at: str | None = None
    cadence_minutes: int


class ScanDelta(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    symbol: str
    rank_delta: int
    score_delta: int


class ScanHistoryEntry(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    scan_id: str
    timestamp: str
    candidate_count: int
    rejected_count: int
    state: str


class EngineSettings(BaseModel):
    """Which engine a run uses. Enhanced and Comparison are part of the version 1
    vocabulary but are pending: a request naming one is refused, never run as
    Classic."""
    model_config = ConfigDict(extra='forbid', frozen=True)
    version: Literal[1]
    engine: Literal['Classic', 'Enhanced', 'Comparison']

    @field_validator('engine')
    @classmethod
    def _only_classic_runs(cls, v: str) -> str:
        if v != 'Classic':
            raise ValueError(f"engine '{v}' is pending: only Classic can run")
        return v


class HorizonSettings(BaseModel):
    """The ``horizon_settings`` request block (#938), resolved by the client
    (``frontend/lib/horizonPresets.ts`` ``horizonSettingsWire``). Optional on a
    request; when present its legacy fields must repeat it."""
    model_config = ConfigDict(extra='forbid', frozen=True)
    contract_version: Literal[1]
    horizon_preset: Literal['Intraday', 'Swing', 'Position', 'Quarterly', 'SemiAnnual', 'Annual', 'Custom']
    hold_min_days: int = Field(ge=0)
    hold_max_days: int = Field(ge=0, le=3650)
    horizon: Literal['Intraday', 'Swing', 'Position']
    params_horizon: TunedHorizon | None
    engine_settings: EngineSettings

    @model_validator(mode='after')
    def _check_derived_fields(self) -> 'HorizonSettings':
        # Imported here, as schemas/scan_schedule.py does for its own check.
        from app.services.horizon_profiles import check_horizon_settings
        check_horizon_settings(self.horizon_preset, self.hold_min_days, self.hold_max_days,
                               self.horizon, self.params_horizon)
        return self
