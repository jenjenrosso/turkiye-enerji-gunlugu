"""Weather provider factory with licence guard (Phase 2)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

import httpx

from app.core.config import Settings, get_settings
from app.etl.weather.base import (
    BaseWeatherProvider,
    GeoPoint,
    WeatherError,
    WeatherLicenseError,
    WeatherProviderError,
    WeatherRecord,
    classify_wind_regime,
    record_to_row,
    weighted_wind_potential_index,
    wind_direction_from_uv,
    wind_potential_factor,
    wind_speed_from_uv,
)
from app.etl.weather.ecmwf_icon_gfs import OpenDataGribProvider
from app.etl.weather.met_norway import MetNorwayProvider
from app.etl.weather.mock_provider import MockWeatherProvider
from app.etl.weather.open_meteo_free import OpenMeteoFreeProvider

logger = logging.getLogger(__name__)


def resolve_weather_provider_name(settings: Settings | None = None) -> str:
    """Return the effective provider name, enforcing the Open-Meteo licence rule.

    ``open_meteo_free`` is only allowed while ``ADS_ENABLED=false``. If ads are
    enabled the app would be commercial, so the combination is refused with an
    explicit licence error log and the safe CC BY 4.0 fallback (``met_norway``)
    is used instead.
    """
    settings = settings or get_settings()
    requested = settings.weather_provider
    if requested == "open_meteo_free" and settings.ads_enabled:
        logger.error(
            "LİSANS KORUMASI: ADS_ENABLED=true iken WEATHER_PROVIDER=open_meteo_free kullanılamaz "
            "(Open-Meteo ücretsiz API ticari kullanıma kapalıdır). Güvenli mod: WEATHER_PROVIDER=met_norway "
            "(CC BY 4.0) ile devam ediliyor. Reklamlı canlı sürüm için WEATHER_PROVIDER=open_data_grib önerilir."
        )
        return "met_norway"
    return requested


def build_weather_provider(
    settings: Settings | None = None,
    *,
    http_client: httpx.AsyncClient | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> BaseWeatherProvider:
    """Create the configured provider, applying the licence safety fallback."""
    settings = settings or get_settings()
    effective = resolve_weather_provider_name(settings)
    if effective == "open_meteo_free":
        return OpenMeteoFreeProvider(settings, http_client=http_client, now_fn=now_fn)
    if effective == "open_data_grib":
        return OpenDataGribProvider(settings, http_client=http_client, now_fn=now_fn)
    return MetNorwayProvider(settings, http_client=http_client, now_fn=now_fn)


__all__ = [
    "BaseWeatherProvider",
    "GeoPoint",
    "MetNorwayProvider",
    "MockWeatherProvider",
    "OpenDataGribProvider",
    "OpenMeteoFreeProvider",
    "WeatherError",
    "WeatherLicenseError",
    "WeatherProviderError",
    "WeatherRecord",
    "build_weather_provider",
    "classify_wind_regime",
    "record_to_row",
    "resolve_weather_provider_name",
    "weighted_wind_potential_index",
    "wind_direction_from_uv",
    "wind_potential_factor",
    "wind_speed_from_uv",
]
