"""Weather provider abstraction and shared wind-energy math (Phase 2).

All providers return :class:`WeatherRecord` objects carrying hub-height wind
speeds (10/80/100/120 m), meteorological wind direction at 100 m, gusts, GHI,
temperature and the wind-energy regime classification.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

LocationType = Literal["province", "district"]


class WeatherError(RuntimeError):
    """Base error for the weather layer."""


class WeatherLicenseError(WeatherError):
    """Raised when a provider would be used in breach of its data licence."""


class WeatherProviderError(WeatherError):
    """Raised when a provider request/parse fails."""


@dataclass(frozen=True)
class GeoPoint:
    location_type: LocationType
    location_id: int
    name: str
    lat: float
    lon: float


@dataclass(frozen=True)
class WeatherRecord:
    forecast_for_utc: datetime
    location_type: LocationType
    location_id: int
    provider: str
    model_run_utc: datetime
    wind_10m_ms: float | None
    wind_80m_ms: float | None
    wind_100m_ms: float | None
    wind_120m_ms: float | None
    wind_dir_100m_deg: float | None
    wind_gust_ms: float | None
    ghi_wm2: float | None
    temp_c: float | None
    wind_regime: str | None
    model_name: str | None = None


# ---------------------------------------------------------------------------
# Wind-energy engineering helpers
# ---------------------------------------------------------------------------
DEFAULT_SHEAR_EXPONENT = 0.143  # 1/7 power law for open terrain

# Wind regime thresholds on 100 m wind speed (m/s):
#   < 3.0  below_cut_in | 3.0–6.99 low_moderate | 7.0–10.99 high_productive
#   11.0–24.99 rated_peak | >= 25.0 storm_cut_out
REGIME_THRESHOLDS: tuple[tuple[float, str], ...] = (
    (3.0, "below_cut_in"),
    (7.0, "low_moderate"),
    (11.0, "high_productive"),
    (25.0, "rated_peak"),
)
CUT_IN_SPEED_MS = 3.0
RATED_SPEED_MS = 11.0
CUT_OUT_SPEED_MS = 25.0


def wind_speed_from_uv(u: float, v: float) -> float:
    """Wind speed (m/s) from the eastward (u) and northward (v) components."""
    return math.hypot(u, v)


def wind_direction_from_uv(u: float, v: float) -> float:
    """Meteorological wind direction in degrees [0, 360): ``(270 - atan2(v, u)·180/π) % 360``."""
    return (270.0 - math.degrees(math.atan2(v, u))) % 360.0


def normalize_direction(degrees: float) -> float:
    """Round a wind direction to 2 decimals while keeping it strictly in [0, 360)."""
    return round(degrees % 360.0, 2) % 360.0


def extrapolate_wind_speed(speed_ms: float | None, z_from: float, z_to: float, alpha: float = DEFAULT_SHEAR_EXPONENT) -> float | None:
    """Power-law wind profile extrapolation: ``v(z_to) = v(z_from) · (z_to / z_from)^α``."""
    if speed_ms is None or speed_ms < 0 or z_from <= 0 or z_to <= 0:
        return None
    return speed_ms * (z_to / z_from) ** alpha


def classify_wind_regime(speed_ms: float | None) -> str | None:
    """Classify 100 m wind speed into the five energy-sector regimes."""
    if speed_ms is None:
        return None
    for upper, regime in REGIME_THRESHOLDS:
        if speed_ms < upper:
            return regime
    return "storm_cut_out"


def wind_potential_factor(speed_ms: float | None) -> float:
    """Normalised energy potential factor in [0, 1] for a single hourly 100 m wind speed.

    * Below cut-in (3 m/s) → 0.
    * Cubic ramp from cut-in to rated speed (11 m/s): ``(v³ − 3³) / (11³ − 3³)``.
    * Rated plateau 11–25 m/s → 1.
    * At/above cut-out (25 m/s) → 0 (turbine stops for storm protection).
    """
    if speed_ms is None or speed_ms < CUT_IN_SPEED_MS:
        return 0.0
    if speed_ms >= CUT_OUT_SPEED_MS:
        return 0.0
    if speed_ms >= RATED_SPEED_MS:
        return 1.0
    numerator = speed_ms**3 - CUT_IN_SPEED_MS**3
    denominator = RATED_SPEED_MS**3 - CUT_IN_SPEED_MS**3
    return max(0.0, min(1.0, numerator / denominator))


def weighted_wind_potential_index(speeds_100m_ms: list[float | None]) -> float:
    """Province-level weighted wind potential index (0–100) from hourly 100 m speeds."""
    values = [wind_potential_factor(speed) for speed in speeds_100m_ms if speed is not None]
    if not values:
        return 0.0
    return round(100.0 * sum(values) / len(values), 1)


class BaseWeatherProvider(ABC):
    """Abstract weather provider; implementations must be safe to reuse across locations."""

    name: str = "base"
    model_name: str = "base"
    is_mock: bool = False

    @abstractmethod
    async def fetch_forecasts(self, locations: list[GeoPoint], hours: int = 168) -> list[WeatherRecord]:
        """Return hourly forecasts for every location (at least ``hours`` when available)."""

    async def aclose(self) -> None:  # pragma: no cover - default no-op
        return None

    def __repr__(self) -> str:  # pragma: no cover
        return f"{type(self).__name__}(name={self.name!r}, model={self.model_name!r})"


def record_to_row(record: WeatherRecord) -> dict[str, Any]:
    """Convert a :class:`WeatherRecord` into a ``weather_forecasts`` upsert dict."""
    return {
        "forecast_for_utc": record.forecast_for_utc,
        "location_type": record.location_type,
        "location_id": record.location_id,
        "provider": record.provider,
        "model_run_utc": record.model_run_utc,
        "wind_10m_ms": record.wind_10m_ms,
        "wind_80m_ms": record.wind_80m_ms,
        "wind_100m_ms": record.wind_100m_ms,
        "wind_120m_ms": record.wind_120m_ms,
        "wind_dir_100m_deg": record.wind_dir_100m_deg,
        "wind_gust_ms": record.wind_gust_ms,
        "ghi_wm2": record.ghi_wm2,
        "temp_c": record.temp_c,
        "wind_regime": record.wind_regime,
    }


def round_or_none(value: float | None, digits: int = 2) -> float | None:
    return round(value, digits) if value is not None else None
