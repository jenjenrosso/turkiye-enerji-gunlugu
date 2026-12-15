"""MET Norway Locationforecast 2.0 provider (CC BY 4.0, commercial-friendly fallback).

* Requires a descriptive ``User-Agent`` (see ``settings.met_norway_user_agent``).
* Caching: ``If-Modified-Since`` is sent on subsequent requests for the same
  rounded coordinates; ``304 Not Modified`` reuses the cached forecast.
* MET Norway provides 10 m wind; higher hub heights (80/100/120 m) are derived
  with the power-law wind profile (α = 0.143). Global horizontal irradiance is
  not part of the compact forecast (``ghi_wm2=None``).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.etl.time_utils import UTC, ensure_utc, parse_epias_datetime, to_float
from app.etl.weather.base import (
    DEFAULT_SHEAR_EXPONENT,
    BaseWeatherProvider,
    GeoPoint,
    WeatherProviderError,
    WeatherRecord,
    classify_wind_regime,
    extrapolate_wind_speed,
    normalize_direction,
)

logger = logging.getLogger(__name__)


class MetNorwayProvider(BaseWeatherProvider):
    name = "met_norway"
    model_name = "met_norway_locationforecast_2_0_compact"

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        now_fn: Callable[[], datetime] | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        max_retries: int = 2,
        backoff_base: float = 0.5,
        max_concurrency: int = 4,
        shear_exponent: float = DEFAULT_SHEAR_EXPONENT,
    ) -> None:
        self._settings = settings or get_settings()
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(self._settings.weather_http_timeout_seconds, connect=10.0)
        )
        self._now_fn = now_fn or (lambda: datetime.now(UTC))
        self._sleep = sleep
        self._max_retries = max(0, max_retries)
        self._backoff_base = backoff_base
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self._alpha = shear_exponent
        # key -> {"last_modified": str | None, "records": list[WeatherRecord]}
        self._cache: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _cache_key(location: GeoPoint) -> str:
        return f"{location.lat:.4f},{location.lon:.4f}"

    def _parse_timeseries(
        self, location: GeoPoint, payload: dict[str, Any], start_hour: datetime, end_hour: datetime
    ) -> list[WeatherRecord]:
        properties = payload.get("properties") if isinstance(payload, dict) else None
        timeseries = properties.get("timeseries") if isinstance(properties, dict) else None
        if not isinstance(timeseries, list):
            return []
        meta = properties.get("meta") if isinstance(properties, dict) else {}
        updated_at = parse_epias_datetime(meta.get("updated_at")) if isinstance(meta, dict) else None
        model_run = updated_at or start_hour.replace(hour=(start_hour.hour // 6) * 6)

        records: list[WeatherRecord] = []
        for entry in timeseries:
            if not isinstance(entry, dict):
                continue
            timestamp = parse_epias_datetime(entry.get("time"))
            if timestamp is None or timestamp < start_hour or timestamp >= end_hour:
                continue
            data = entry.get("data") if isinstance(entry.get("data"), dict) else {}
            instant = data.get("instant") if isinstance(data.get("instant"), dict) else {}
            details = instant.get("details") if isinstance(instant.get("details"), dict) else {}
            speed_10 = to_float(details.get("wind_speed"))
            direction = to_float(details.get("wind_from_direction"))
            if direction is not None:
                direction = normalize_direction(direction)
            gust = to_float(details.get("wind_speed_of_gust"))
            temp = to_float(details.get("air_temperature"))
            speed_80 = extrapolate_wind_speed(speed_10, 10.0, 80.0, self._alpha)
            speed_100 = extrapolate_wind_speed(speed_10, 10.0, 100.0, self._alpha)
            speed_120 = extrapolate_wind_speed(speed_10, 10.0, 120.0, self._alpha)
            records.append(
                WeatherRecord(
                    forecast_for_utc=timestamp,
                    location_type=location.location_type,
                    location_id=location.location_id,
                    provider=self.name,
                    model_run_utc=model_run,
                    wind_10m_ms=round(speed_10, 3) if speed_10 is not None else None,
                    wind_80m_ms=round(speed_80, 3) if speed_80 is not None else None,
                    wind_100m_ms=round(speed_100, 3) if speed_100 is not None else None,
                    wind_120m_ms=round(speed_120, 3) if speed_120 is not None else None,
                    wind_dir_100m_deg=direction,
                    wind_gust_ms=gust,
                    ghi_wm2=None,
                    temp_c=temp,
                    wind_regime=classify_wind_regime(speed_100),
                    model_name=self.model_name,
                )
            )
        return records

    async def _fetch_location(self, location: GeoPoint, start_hour: datetime, end_hour: datetime) -> list[WeatherRecord]:
        key = self._cache_key(location)
        cached = self._cache.get(key)
        headers = {
            "User-Agent": self._settings.met_norway_user_agent,
            "Accept": "application/json",
        }
        if cached and cached.get("last_modified"):
            headers["If-Modified-Since"] = str(cached["last_modified"])
        params = {"lat": f"{location.lat:.4f}", "lon": f"{location.lon:.4f}"}
        url = self._settings.met_norway_base_url

        async with self._semaphore:
            last_error: WeatherProviderError | None = None
            for attempt in range(self._max_retries + 1):
                try:
                    response = await self._http.get(url, params=params, headers=headers)
                except httpx.HTTPError as exc:
                    last_error = WeatherProviderError(f"MET Norway isteği başarısız: {type(exc).__name__}")
                    if attempt >= self._max_retries:
                        break
                    await self._sleep(self._backoff_base * (2**attempt))
                    continue
                if response.status_code == 304:
                    if cached:
                        return [
                            record
                            for record in cached["records"]
                            if start_hour <= record.forecast_for_utc < end_hour
                        ]
                    return []
                if response.status_code == 200:
                    try:
                        payload = response.json()
                    except ValueError as exc:
                        raise WeatherProviderError("MET Norway yanıtı geçerli JSON değil.") from exc
                    records = self._parse_timeseries(location, payload, start_hour, end_hour)
                    self._cache[key] = {
                        "last_modified": response.headers.get("Last-Modified"),
                        "records": records,
                    }
                    return records
                if response.status_code == 429 or response.status_code >= 500:
                    last_error = WeatherProviderError(f"MET Norway geçici hatası: HTTP {response.status_code}")
                    if attempt >= self._max_retries:
                        break
                    await self._sleep(self._backoff_base * (2**attempt))
                    continue
                excerpt = " ".join(response.text[:200].split())
                raise WeatherProviderError(f"MET Norway isteği HTTP {response.status_code}: {excerpt}")
        raise last_error or WeatherProviderError("MET Norway isteği başarısız oldu.")

    async def fetch_forecasts(self, locations: list[GeoPoint], hours: int = 168) -> list[WeatherRecord]:
        if not locations:
            return []
        hours = max(1, min(int(hours), self._settings.weather_max_hours))
        now = ensure_utc(self._now_fn())
        start_hour = now.replace(minute=0, second=0, microsecond=0)
        end_hour = start_hour + timedelta(hours=hours)

        results = await asyncio.gather(
            *(self._fetch_location(location, start_hour, end_hour) for location in locations),
            return_exceptions=True,
        )
        records: list[WeatherRecord] = []
        failures = 0
        for location, result in zip(locations, results):
            if isinstance(result, BaseException):
                failures += 1
                logger.warning("MET Norway %s alınamadı: %s", location.name, result)
                continue
            records.extend(result)
        if locations and failures == len(locations):
            raise WeatherProviderError("MET Norway: tüm konum istekleri başarısız oldu.")
        return records

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()


__all__ = ["MetNorwayProvider"]
