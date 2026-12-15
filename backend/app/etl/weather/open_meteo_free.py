"""Open-Meteo free API provider — **non-commercial use only**.

The free ``api.open-meteo.com`` tier is licensed for non-commercial use. Once
AdMob ads are enabled the app is commercial, so this provider refuses to start
when ``ADS_ENABLED=true`` (:class:`WeatherLicenseError`). Use
``WEATHER_PROVIDER=open_data_grib`` (ECMWF Open Data, CC BY 4.0) or
``met_norway`` (CC BY 4.0) in production with ads.
"""

from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

import httpx

from app.core.config import Settings, get_settings
from app.etl.time_utils import UTC, chunked, ensure_utc, to_float
from app.etl.weather.base import (
    BaseWeatherProvider,
    GeoPoint,
    WeatherLicenseError,
    WeatherProviderError,
    WeatherRecord,
    classify_wind_regime,
    normalize_direction,
)

logger = logging.getLogger(__name__)

HOURLY_VARIABLES: tuple[str, ...] = (
    "temperature_2m",
    "wind_speed_10m",
    "wind_speed_80m",
    "wind_speed_100m",
    "wind_speed_120m",
    "wind_direction_100m",
    "wind_gusts_10m",
    "shortwave_radiation",
)
BATCH_SIZE = 40
MAX_FORECAST_DAYS = 16


def _parse_gmt_time(value: str) -> datetime | None:
    """Open-Meteo with ``timezone=GMT`` returns naive ISO timestamps in UTC."""
    try:
        parsed = datetime.fromisoformat(value.strip())
    except (ValueError, AttributeError):
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _array_value(hourly: dict[str, Any], key: str, index: int) -> Any:
    values = hourly.get(key)
    if not isinstance(values, list) or index >= len(values):
        return None
    return values[index]


class OpenMeteoFreeProvider(BaseWeatherProvider):
    """Batch coordinate client for the free Open-Meteo forecast API."""

    name = "open_meteo_free"
    model_name = "open_meteo_free"

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        now_fn: Callable[[], datetime] | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        max_retries: int = 2,
        backoff_base: float = 0.5,
        batch_size: int = BATCH_SIZE,
    ) -> None:
        self._settings = settings or get_settings()
        if self._settings.ads_enabled:
            raise WeatherLicenseError(
                "Open-Meteo ücretsiz API'si yalnızca ticari olmayan kullanım içindir; ADS_ENABLED=true iken "
                "kullanılamaz. WEATHER_PROVIDER=open_data_grib (ECMWF Open Data, CC BY 4.0) veya met_norway seçin."
            )
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(self._settings.weather_http_timeout_seconds, connect=10.0)
        )
        self._now_fn = now_fn or (lambda: datetime.now(UTC))
        self._sleep = sleep
        self._max_retries = max(0, max_retries)
        self._backoff_base = backoff_base
        self._batch_size = max(1, batch_size)

    def _build_params(self, locations: list[GeoPoint], days: int) -> dict[str, str]:
        return {
            "latitude": ",".join(f"{loc.lat:.5f}" for loc in locations),
            "longitude": ",".join(f"{loc.lon:.5f}" for loc in locations),
            "hourly": ",".join(HOURLY_VARIABLES),
            "windspeed_unit": "ms",
            "timezone": "GMT",
            "forecast_days": str(days),
        }

    async def _get_batch(self, locations: list[GeoPoint], days: int) -> Any:
        url = self._settings.open_meteo_base_url
        params = self._build_params(locations, days)
        last_error: WeatherProviderError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await self._http.get(url, params=params, headers={"Accept": "application/json"})
            except httpx.HTTPError as exc:
                last_error = WeatherProviderError(f"Open-Meteo isteği başarısız: {type(exc).__name__}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(self._backoff_base * (2**attempt))
                continue
            if response.status_code == 200:
                try:
                    return response.json()
                except ValueError as exc:
                    raise WeatherProviderError("Open-Meteo yanıtı geçerli JSON değil.") from exc
            if response.status_code == 429 or response.status_code >= 500:
                last_error = WeatherProviderError(f"Open-Meteo geçici hatası: HTTP {response.status_code}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(self._backoff_base * (2**attempt))
                continue
            excerpt = " ".join(response.text[:200].split())
            raise WeatherProviderError(f"Open-Meteo isteği HTTP {response.status_code}: {excerpt}")
        raise last_error or WeatherProviderError("Open-Meteo isteği başarısız oldu.")

    async def fetch_forecasts(self, locations: list[GeoPoint], hours: int = 168) -> list[WeatherRecord]:
        if not locations:
            return []
        hours = max(1, min(int(hours), self._settings.weather_max_hours))
        now = ensure_utc(self._now_fn())
        start_hour = now.replace(minute=0, second=0, microsecond=0)
        end_hour = start_hour + timedelta(hours=hours)
        days = min(MAX_FORECAST_DAYS, max(1, math.ceil((hours + start_hour.hour) / 24) + 1))
        model_run = start_hour.replace(hour=(start_hour.hour // 6) * 6)

        records: list[WeatherRecord] = []
        for batch in chunked(locations, self._batch_size):
            payload = await self._get_batch(batch, days)
            responses = payload if isinstance(payload, list) else [payload]
            if len(responses) != len(batch):
                raise WeatherProviderError(
                    f"Open-Meteo yanıt sayısı ({len(responses)}) istenen koordinat sayısı ({len(batch)}) ile uyuşmuyor."
                )
            for location, response in zip(batch, responses):
                hourly = response.get("hourly") if isinstance(response, dict) else None
                times = hourly.get("time") if isinstance(hourly, dict) else None
                if not isinstance(times, list):
                    continue
                for index, raw_time in enumerate(times):
                    timestamp = _parse_gmt_time(str(raw_time))
                    if timestamp is None or timestamp < start_hour or timestamp >= end_hour:
                        continue
                    speed_100 = to_float(_array_value(hourly, "wind_speed_100m", index))
                    speed_10 = to_float(_array_value(hourly, "wind_speed_10m", index))
                    speed_80 = to_float(_array_value(hourly, "wind_speed_80m", index))
                    speed_120 = to_float(_array_value(hourly, "wind_speed_120m", index))
                    direction = to_float(_array_value(hourly, "wind_direction_100m", index))
                    if direction is not None:
                        direction = normalize_direction(direction)
                    gust = to_float(_array_value(hourly, "wind_gusts_10m", index))
                    ghi = to_float(_array_value(hourly, "shortwave_radiation", index))
                    temp = to_float(_array_value(hourly, "temperature_2m", index))
                    records.append(
                        WeatherRecord(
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
                    )
        return records

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()


__all__ = ["OpenMeteoFreeProvider", "HOURLY_VARIABLES", "_parse_gmt_time"]
