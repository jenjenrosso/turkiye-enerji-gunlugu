"""Database synchronisation for hub-height weather forecasts (Phase 2)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.etl.db_utils import upsert_rows
from app.etl.time_utils import ensure_utc, utcnow
from app.etl.weather.base import BaseWeatherProvider, GeoPoint, record_to_row
from app.models import District, Province, WeatherForecast

logger = logging.getLogger(__name__)

_UPDATE_COLUMNS: tuple[str, ...] = (
    "wind_10m_ms",
    "wind_80m_ms",
    "wind_100m_ms",
    "wind_120m_ms",
    "wind_dir_100m_deg",
    "wind_gust_ms",
    "ghi_wm2",
    "temp_c",
    "wind_regime",
)
_INDEX_COLUMNS: tuple[str, ...] = (
    "forecast_for_utc",
    "location_type",
    "location_id",
    "provider",
    "model_run_utc",
)


@dataclass
class WeatherSyncResult:
    rows: int
    locations: int
    provider: str
    hours: int
    model_run_utc: str | None
    scope: str


async def load_weather_locations(
    session: AsyncSession,
    *,
    provider_name: str = "open_meteo_free",
    scope: str = "auto",
) -> list[GeoPoint]:
    """Load target locations: 81 provinces (+ districts depending on provider/scope).

    * GRIB provider: all 81 provinces + **all 973 districts** in one pass (free).
    * Other providers: 81 provinces + **priority energy districts** (``scope='auto'``).
    * ``scope='provinces'``: only the 81 provinces.
    """
    provinces = (await session.execute(select(Province).order_by(Province.id.asc()))).scalars().all()
    locations = [
        GeoPoint("province", province.id, province.name, float(province.lat), float(province.lon))
        for province in provinces
    ]
    if scope == "provinces":
        return locations

    districts_stmt = select(District).order_by(District.province_id.asc(), District.id.asc())
    if scope == "priority":
        districts_stmt = districts_stmt.where(District.is_priority_energy_zone.is_(True))
    elif scope == "districts" or provider_name == "open_data_grib":
        pass  # all districts
    else:  # auto + non-GRIB providers → priority districts only
        districts_stmt = districts_stmt.where(District.is_priority_energy_zone.is_(True))
    districts = (await session.execute(districts_stmt)).scalars().all()
    locations.extend(
        GeoPoint("district", district.id, district.name, float(district.lat), float(district.lon))
        for district in districts
    )
    return locations


async def sync_weather_forecasts(
    session: AsyncSession,
    provider: BaseWeatherProvider,
    *,
    locations: list[GeoPoint] | None = None,
    hours: int | None = None,
    scope: str = "auto",
    batch_size: int = 500,
) -> WeatherSyncResult:
    """Fetch forecasts from ``provider`` and upsert them into ``weather_forecasts``."""
    settings: Settings = getattr(provider, "_settings", None) or get_settings()
    target_hours = int(hours or settings.weather_max_hours)
    if locations is None:
        locations = await load_weather_locations(session, provider_name=provider.name, scope=scope)
    records = await provider.fetch_forecasts(locations, hours=target_hours)
    rows = [record_to_row(record) for record in records]
    written = await upsert_rows(
        session,
        WeatherForecast,
        rows,
        index_elements=list(_INDEX_COLUMNS),
        update_columns=list(_UPDATE_COLUMNS),
        batch_size=batch_size,
    )
    model_run = max((record.model_run_utc for record in records), default=None)
    return WeatherSyncResult(
        rows=written,
        locations=len(locations),
        provider=provider.name,
        hours=target_hours,
        model_run_utc=ensure_utc(model_run).isoformat() if model_run is not None else None,
        scope=scope,
    )


async def ensure_location_forecast(
    session: AsyncSession,
    provider: BaseWeatherProvider,
    location: GeoPoint,
    *,
    hours: int | None = None,
    ttl_hours: int | None = None,
    now: datetime | None = None,
) -> int:
    """On-demand cache for a single province/district (6-hour TTL by default).

    Returns the number of rows written (0 when a fresh cached forecast exists).
    """
    settings: Settings = getattr(provider, "_settings", None) or get_settings()
    target_hours = int(hours or settings.weather_max_hours)
    ttl = int(ttl_hours or settings.weather_cache_ttl_hours)
    now_utc = ensure_utc(now) if now is not None else utcnow()

    latest_run = await session.scalar(
        select(func.max(WeatherForecast.model_run_utc)).where(
            WeatherForecast.location_type == location.location_type,
            WeatherForecast.location_id == location.location_id,
        )
    )
    if latest_run is not None:
        latest_run_utc = ensure_utc(latest_run)
        max_forecast = await session.scalar(
            select(func.max(WeatherForecast.forecast_for_utc)).where(
                WeatherForecast.location_type == location.location_type,
                WeatherForecast.location_id == location.location_id,
                WeatherForecast.model_run_utc == latest_run,
            )
        )
        coverage_ok = max_forecast is not None and ensure_utc(max_forecast) >= now_utc + timedelta(hours=target_hours - 6)
        fresh = (now_utc - latest_run_utc) <= timedelta(hours=ttl) + timedelta(hours=7)
        if coverage_ok and fresh:
            return 0
    result = await sync_weather_forecasts(session, provider, locations=[location], hours=target_hours)
    return result.rows


__all__ = [
    "WeatherSyncResult",
    "ensure_location_forecast",
    "load_weather_locations",
    "sync_weather_forecasts",
]
