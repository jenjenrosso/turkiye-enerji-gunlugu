"""Deterministic mock weather provider for offline ``--mock`` ETL runs and tests."""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from datetime import datetime, timedelta

from app.core.config import Settings, get_settings
from app.etl.time_utils import UTC, ensure_utc
from app.etl.weather.base import (
    DEFAULT_SHEAR_EXPONENT,
    BaseWeatherProvider,
    GeoPoint,
    WeatherRecord,
    classify_wind_regime,
    extrapolate_wind_speed,
    normalize_direction,
)

# Coastal / high-wind provinces get a realistic boost (İzmir, Balıkesir, Çanakkale, Kırklareli, Tekirdağ, Hatay).
_WINDY_LAT_RANGE = (35.8, 41.8)
_WINDY_LON_RANGE = (25.8, 35.5)


class MockWeatherProvider(BaseWeatherProvider):
    """Synthetic but physically plausible hourly weather for any location list."""

    is_mock = True

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        now_fn: Callable[[], datetime] | None = None,
        seed: int = 20260701,
        provider_name: str | None = None,
        model_name: str = "mock_weather_hrrr_like",
    ) -> None:
        self._settings = settings or get_settings()
        self._now_fn = now_fn or (lambda: datetime.now(UTC))
        self.seed = seed
        self.name = provider_name or self._settings.weather_provider
        self.model_name = model_name

    def _wind_bonus(self, location: GeoPoint) -> float:
        bonus = 0.0
        if _WINDY_LON_RANGE[0] <= location.lon <= 29.5 and 38.0 <= location.lat <= 41.5:
            bonus += 2.2  # Aegean / Marmara wind corridors
        if location.lat >= 40.8:
            bonus += 0.8
        return bonus

    def _hour_record(self, location: GeoPoint, timestamp: datetime, model_run: datetime) -> WeatherRecord:
        local_hour = timestamp.hour  # UTC hour is fine for a synthetic diurnal cycle
        rng = random.Random(f"{self.seed}:{location.location_type}:{location.location_id}:{timestamp.isoformat()}")
        day_of_year = timestamp.timetuple().tm_yday
        seasonal = math.sin(2.0 * math.pi * (day_of_year - 30) / 365.0)

        diurnal = math.sin(2.0 * math.pi * (local_hour - 4) / 24.0)
        speed_100 = 5.8 + 1.9 * diurnal + 1.4 * seasonal + self._wind_bonus(location) + rng.uniform(-1.2, 1.6)
        if rng.random() < 0.035:  # occasional storm / cut-out hours
            speed_100 += rng.uniform(14.0, 21.0)
        speed_100 = round(max(0.4, speed_100), 2)

        speed_10 = round(extrapolate_wind_speed(speed_100, 100.0, 10.0, DEFAULT_SHEAR_EXPONENT) or 0.0, 2)
        speed_80 = round(extrapolate_wind_speed(speed_100, 100.0, 80.0, DEFAULT_SHEAR_EXPONENT) or 0.0, 2)
        speed_120 = round(extrapolate_wind_speed(speed_100, 100.0, 120.0, DEFAULT_SHEAR_EXPONENT) or 0.0, 2)
        direction = normalize_direction(self.seed * 7 + location.location_id * 13 + local_hour * 9 + rng.uniform(-25, 25))
        gust = round(speed_100 * rng.uniform(1.25, 1.45), 2)

        daylight = max(0.0, math.sin(math.pi * (local_hour - 5) / 14.0)) if 5 <= local_hour <= 19 else 0.0
        cloud = rng.uniform(0.72, 1.0)
        ghi = round(950.0 * daylight * cloud, 1)
        temp = round(11.0 + 10.0 * seasonal + 6.0 * diurnal * (1.0 if daylight > 0 else 0.4) + rng.uniform(-2.0, 2.0) - (location.lat - 39.0) * 0.4, 1)

        return WeatherRecord(
            forecast_for_utc=timestamp,
            location_type=location.location_type,
            location_id=location.location_id,
            provider=self.name,
            model_run_utc=model_run,
            wind_10m_ms=speed_10,
            wind_80m_ms=speed_80,
            wind_100m_ms=speed_100,
            wind_120m_ms=speed_120,
            wind_dir_100m_deg=direction,
            wind_gust_ms=gust,
            ghi_wm2=ghi,
            temp_c=temp,
            wind_regime=classify_wind_regime(speed_100),
            model_name=self.model_name,
        )

    async def fetch_forecasts(self, locations: list[GeoPoint], hours: int = 168) -> list[WeatherRecord]:
        if not locations:
            return []
        hours = max(1, min(int(hours), self._settings.weather_max_hours))
        now = ensure_utc(self._now_fn())
        start_hour = now.replace(minute=0, second=0, microsecond=0)
        model_run = start_hour.replace(hour=(start_hour.hour // 6) * 6)
        records: list[WeatherRecord] = []
        for location in locations:
            for offset in range(hours):
                records.append(self._hour_record(location, start_hour + timedelta(hours=offset), model_run))
        return records


__all__ = ["MockWeatherProvider"]
