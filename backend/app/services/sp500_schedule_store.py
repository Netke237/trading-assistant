"""Persists daily S&P 500 liquidity update schedule to a local YAML file."""
from __future__ import annotations

import os
import threading
from pathlib import Path

import yaml

_DEFAULT_PATH = Path(__file__).parent.parent.parent / "config" / "sp500_schedule.yaml"

_ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]

_DEFAULTS: dict = {
    "enabled": False,
    "time": "04:00",
    "days_of_week": list(_ALL_DAYS),    # 0 = Monday
    "timezone": None,                   # "Europe/Berlin" | "America/New_York" | None = operator setting
    "membership_enabled": True,         # step 1 (list membership) of the pipeline
}

_UNSET = object()
ZONE_NAMES = ("Europe/Berlin", "America/New_York")


def clean_days(value) -> list[int] | None:
    """Sorted unique weekday numbers 0-6, or None when the value is not a non-empty list of them."""
    if not isinstance(value, (list, tuple)) or not value:
        return None
    if not all(isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6 for d in value):
        return None
    return sorted(set(value))


def _clean(key: str, value):
    """A stored value for ``key``, or the default when it is unusable (an old or hand-edited file)."""
    if key == "days_of_week":
        return clean_days(value) or list(_ALL_DAYS)
    if key == "timezone":
        return value if value in ZONE_NAMES else None
    if key == "membership_enabled":
        return value if isinstance(value, bool) else True
    return value


class Sp500ScheduleStore:
    def __init__(self, path: Path = _DEFAULT_PATH) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._data: dict = dict(_DEFAULTS)
        if self._path.exists():
            self._load()

    def _load(self) -> None:
        try:
            raw = yaml.safe_load(self._path.read_text()) or {}
            with self._lock:
                for k in _DEFAULTS:
                    if k in raw:
                        self._data[k] = _clean(k, raw[k])
        except Exception:
            pass

    def get(self) -> dict:
        with self._lock:
            return dict(self._data)

    def set(self, enabled: bool, time: str, days_of_week=_UNSET, timezone=_UNSET,
            membership_enabled=_UNSET) -> None:
        """Save the schedule. A field left out keeps its stored value; ``timezone=None`` means the
        operator setting."""
        with self._lock:
            candidate = dict(self._data)
            candidate["enabled"] = bool(enabled)
            candidate["time"] = time
            if days_of_week is not _UNSET:
                candidate["days_of_week"] = _clean("days_of_week", days_of_week)
            if timezone is not _UNSET:
                candidate["timezone"] = _clean("timezone", timezone)
            if membership_enabled is not _UNSET:
                candidate["membership_enabled"] = bool(membership_enabled)
            self._save_locked(candidate)
            self._data = candidate

    def _save_locked(self, candidate: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".yaml.tmp")
        try:
            tmp.write_text(yaml.dump(candidate, default_flow_style=False), encoding="utf-8")
            os.replace(tmp, self._path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    def _save(self) -> None:
        with self._lock:
            self._save_locked(self._data)


_store_path = Path(os.getenv("BAMENDJOU_SP500_SCHEDULE_PATH", str(_DEFAULT_PATH)))
sp500_schedule_store = Sp500ScheduleStore(path=_store_path)
