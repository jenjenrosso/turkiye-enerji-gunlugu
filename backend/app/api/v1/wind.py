"""Wind (RİTM) and hub-height weather endpoints."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_now, get_session
from app.api.v1.common import as_utc, iso, mean, round_or_none
from app.core.config import Settings
from app.etl.time_utils import ensure_utc
from app.etl.weather import GeoPoint, build_weather_provider, weighted_wind_potential_index
from app.etl.weather.sync import ensure_location_forecast
from app.models import District, Province, WeatherForecast, WindRitmForecast
from app.schemas.api import (
    LocationInfo,
    LocationWeatherItem,
    LocationWeatherResponse,
    ProvinceWeatherItem,
    RitmItem,
    RitmResponse,
    StormWarningItem,
    WeatherProvincesResponse,
)
from app.services.cache import cached_json

logger = logging.getLogger(__name__)
router = APIRouter(tags=["wind-weather"])

REGIME_LEGEND: dict[str, str] = {
    "below_cut_in": "< 3 m/s — Üretim Yok / Çok Düşük (cut-in altı)",
    "low_moderate": "3.0–6.9 m/s — Düşük–Orta",
    "high_productive": "7.0–10.9 m/s — Yüksek Verimli",
    "rated_peak": "11.0–24.9 m/s — Nominal / Tam Güç Bandı",
    "storm_cut_out": "≥ 25 m/s — Fırtına / Cut-Out Duruş Riski",
}
RITM_SOURCE = "RİTM RES Üretim ve Tahmin (TEİAŞ / TÜBİTAK MAM) — EPİAŞ Şeffaflık Platformu"


async def _latest_weather_run(session: AsyncSession, location_type: str, location_id: int) -> datetime | None:
    value = await session.scalar(
        select(func.max(WeatherForecast.model_run_utc)).where(
            WeatherForecast.location_type == location_type, WeatherForecast.location_id == location_id
        )
    )
    return ensure_utc(value) if value is not None else None


def _weather_item(row: WeatherForecast) -> LocationWeatherItem:
    return LocationWeatherItem(
        forecast_for_utc=as_utc(row.forecast_for_utc),
        wind_10m_ms=row.wind_10m_ms,
        wind_80m_ms=row.wind_80m_ms,
        wind_100m_ms=row.wind_100m_ms,
        wind_120m_ms=row.wind_120m_ms,
        wind_dir_100m_deg=row.wind_dir_100m_deg,
        wind_gust_ms=row.wind_gust_ms,
        ghi_wm2=row.ghi_wm2,
        temp_c=row.temp_c,
        wind_regime=row.wind_regime,
    )


@router.get(
    "/wind/ritm",
    response_model=RitmResponse,
    summary="RİTM 10 dakikalık RES üretimi + Q5/Q25/Q75/Q95 olasılıksal tahmin bantları",
)
async def wind_ritm(
    range: Literal["24h", "72h"] = Query(default="24h"),
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> RitmResponse:
    hours = 24 if range == "24h" else 72
    start = now - timedelta(hours=hours)
    end = now + timedelta(hours=12)
    rows = (
        await session.execute(
            select(WindRitmForecast)
            .where(WindRitmForecast.timestamp_utc >= start, WindRitmForecast.timestamp_utc <= end)
            .order_by(WindRitmForecast.timestamp_utc.asc())
        )
    ).scalars().all()
    items = [
        RitmItem(
            timestamp_utc=as_utc(row.timestamp_utc),
            actual_mw=row.actual_mw,
            forecast_mw=row.forecast_mw,
            q5_mw=row.q5_mw,
            q25_mw=row.q25_mw,
            q75_mw=row.q75_mw,
            q95_mw=row.q95_mw,
        )
        for row in rows
    ]
    last_actual = next((item for item in reversed(items) if item.actual_mw is not None), None)
    return RitmResponse(
        range=range,
        count=len(items),
        last_actual=last_actual,
        latest=items[-1] if items else None,
        items=items,
        source=RITM_SOURCE,
    )


@router.get(
    "/weather/provinces",
    response_model=WeatherProvincesResponse,
    summary="81 il için anlık + 24 saatlik pik 100m rüzgar, yön, rejim, GHI ve harita ısı değeri",
    description="Yanıt 300 saniye Redis'te önbelleklenir. `heat_value` = önümüzdeki 24 saatlik 100m pik rüzgar hızıdır (m/s).",
)
async def weather_provinces(
    request: Request,
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> WeatherProvincesResponse:
    async def produce() -> dict[str, Any]:
        provinces = list((await session.execute(select(Province).order_by(Province.id.asc()))).scalars().all())
        latest_subq = (
            select(
                WeatherForecast.location_id.label("location_id"),
                func.max(WeatherForecast.model_run_utc).label("max_run"),
            )
            .where(WeatherForecast.location_type == "province")
            .group_by(WeatherForecast.location_id)
            .subquery()
        )
        rows = (
            await session.execute(
                select(WeatherForecast)
                .join(
                    latest_subq,
                    and_(
                        WeatherForecast.location_id == latest_subq.c.location_id,
                        WeatherForecast.model_run_utc == latest_subq.c.max_run,
                    ),
                )
                .where(WeatherForecast.location_type == "province")
                .order_by(WeatherForecast.location_id.asc(), WeatherForecast.forecast_for_utc.asc())
            )
        ).scalars().all()
        by_location: dict[int, list[WeatherForecast]] = {}
        for row in rows:
            by_location.setdefault(int(row.location_id), []).append(row)

        ref = ensure_utc(now).replace(minute=0, second=0, microsecond=0)
        items: list[ProvinceWeatherItem] = []
        for province in provinces:
            forecast_rows = by_location.get(province.id, [])
            if not forecast_rows:
                items.append(
                    ProvinceWeatherItem(
                        province_id=province.id,
                        plate_code=province.plate_code,
                        name=province.name,
                        region=province.region,
                        lat=float(province.lat),
                        lon=float(province.lon),
                        installed_wind_mw=float(province.installed_wind_mw or 0.0),
                        installed_solar_mw=float(province.installed_solar_mw or 0.0),
                    )
                )
                continue
            window = [
                row
                for row in forecast_rows
                if ref <= ensure_utc(row.forecast_for_utc) <= ref + timedelta(hours=24)
            ]
            if not window:
                window = forecast_rows[-24:]
            current_row = window[0]
            speeds = [row.wind_100m_ms for row in window if row.wind_100m_ms is not None]
            peak = max(speeds) if speeds else None
            avg_ghi = mean([row.ghi_wm2 for row in window])
            potential = weighted_wind_potential_index(speeds) if speeds else None
            current = {
                "forecast_for_utc": iso(current_row.forecast_for_utc),
                "wind_10m_ms": current_row.wind_10m_ms,
                "wind_80m_ms": current_row.wind_80m_ms,
                "wind_100m_ms": current_row.wind_100m_ms,
                "wind_120m_ms": current_row.wind_120m_ms,
                "wind_dir_100m_deg": current_row.wind_dir_100m_deg,
                "wind_gust_ms": current_row.wind_gust_ms,
                "ghi_wm2": current_row.ghi_wm2,
                "temp_c": current_row.temp_c,
                "wind_regime": current_row.wind_regime,
            }
            items.append(
                ProvinceWeatherItem(
                    province_id=province.id,
                    plate_code=province.plate_code,
                    name=province.name,
                    region=province.region,
                    lat=float(province.lat),
                    lon=float(province.lon),
                    installed_wind_mw=float(province.installed_wind_mw or 0.0),
                    installed_solar_mw=float(province.installed_solar_mw or 0.0),
                    current=current,
                    peak_24h_wind_100m_ms=round_or_none(peak),
                    avg_24h_ghi_wm2=round_or_none(avg_ghi),
                    wind_potential_index=potential,
                    heat_value=round_or_none(peak),
                    model_run_utc=as_utc(current_row.model_run_utc),
                    provider=current_row.provider,
                )
            )
        payload = WeatherProvincesResponse(
            generated_at_utc=iso(now),
            as_of_utc=iso(now),
            count=len(items),
            items=items,
            legend=REGIME_LEGEND,
        )
        return payload.model_dump(mode="json")

    data = await cached_json(request, "api:weather:provinces", 300, produce)
    return data


@router.get(
    "/weather/locations/{location_type}/{location_id}",
    response_model=LocationWeatherResponse,
    summary="Seçilen il veya ilçenin saatlik rüzgar (10/80/100/120m), yön, gust, GHI, sıcaklık ve fırtına uyarısı",
    description=(
        "Varsayılan 168 saat (7 gün). Veri yoksa veya 6 saatten eskiyse on-demand sağlayıcı çağrısıyla önbellek tazelenir "
        "(GRIB modunda 973 ilçe zaten merkezi ETL ile doldurulur). `storm_warning`, 100m rüzgarın ≥25 m/s olduğu saatleri bildirir."
    ),
    responses={404: {"description": "İl/ilçe bulunamadı"}},
)
async def weather_location(
    request: Request,
    location_type: str,
    location_id: int,
    hours: int = Query(default=168, ge=1, le=240),
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> LocationWeatherResponse:
    if location_type not in ("province", "district"):
        raise HTTPException(status_code=404, detail="Geçersiz konum türü (province veya district olmalı).")

    settings: Settings = request.app.state.settings
    hours = min(hours, settings.weather_max_hours)

    if location_type == "province":
        province = await session.get(Province, location_id)
        if province is None:
            raise HTTPException(status_code=404, detail=f"İl bulunamadı: id={location_id}")
        info = LocationInfo(
            location_type="province",
            location_id=province.id,
            name=province.name,
            province_id=province.id,
            province_name=province.name,
            lat=float(province.lat),
            lon=float(province.lon),
        )
    else:
        district = await session.get(District, location_id)
        if district is None:
            raise HTTPException(status_code=404, detail=f"İlçe bulunamadı: id={location_id}")
        parent = await session.get(Province, district.province_id)
        info = LocationInfo(
            location_type="district",
            location_id=district.id,
            name=district.name,
            province_id=district.province_id,
            province_name=parent.name if parent else None,
            lat=float(district.lat),
            lon=float(district.lon),
        )

    geo = GeoPoint(info.location_type, info.location_id, info.name, info.lat, info.lon)
    if settings.weather_ondemand_enabled:
        injected_provider = getattr(request.app.state, "weather_provider", None)
        temporary_provider = None
        try:
            provider = injected_provider
            if provider is None and settings.weather_provider in ("open_meteo_free", "met_norway"):
                # GRIB provider would re-download the whole model run for one location → rely on synced rows.
                temporary_provider = build_weather_provider(settings)
                provider = temporary_provider
            if provider is not None:
                written = await ensure_location_forecast(session, provider, geo, hours=hours, now=now)
                if written:
                    await session.commit()
        except Exception as exc:  # noqa: BLE001 - serve cached rows even if refresh fails
            await session.rollback()
            logger.warning("On-demand hava tahmini tazelenemedi (%s #%s): %s", location_type, location_id, exc)
        finally:
            if temporary_provider is not None:
                await temporary_provider.aclose()

    latest_run = await _latest_weather_run(session, location_type, location_id)
    rows: list[WeatherForecast] = []
    if latest_run is not None:
        ref = ensure_utc(now).replace(minute=0, second=0, microsecond=0)
        rows = list(
            (
                await session.execute(
                    select(WeatherForecast)
                    .where(
                        WeatherForecast.location_type == location_type,
                        WeatherForecast.location_id == location_id,
                        WeatherForecast.model_run_utc == latest_run,
                        WeatherForecast.forecast_for_utc >= ref,
                        WeatherForecast.forecast_for_utc < ref + timedelta(hours=hours),
                    )
                    .order_by(WeatherForecast.forecast_for_utc.asc())
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            rows = list(
                (
                    await session.execute(
                        select(WeatherForecast)
                        .where(
                            WeatherForecast.location_type == location_type,
                            WeatherForecast.location_id == location_id,
                            WeatherForecast.model_run_utc == latest_run,
                        )
                        .order_by(WeatherForecast.forecast_for_utc.asc())
                        .limit(hours)
                    )
                )
                .scalars()
                .all()
            )

    items = [_weather_item(row) for row in rows]
    speeds = [item.wind_100m_ms for item in items if item.wind_100m_ms is not None]
    storms = [
        StormWarningItem(
            forecast_for_utc=item.forecast_for_utc,
            wind_100m_ms=item.wind_100m_ms,
            wind_gust_ms=item.wind_gust_ms,
            wind_regime=item.wind_regime,
        )
        for item in items
        if (item.wind_100m_ms is not None and item.wind_100m_ms >= 25.0) or item.wind_regime == "storm_cut_out"
    ]
    return LocationWeatherResponse(
        location=info,
        hours=hours,
        provider=rows[0].provider if rows else None,
        model_run_utc=latest_run,
        count=len(items),
        max_wind_100m_ms=round_or_none(max(speeds) if speeds else None),
        avg_ghi_wm2=round_or_none(mean([item.ghi_wm2 for item in items])),
        wind_potential_index=weighted_wind_potential_index(speeds) if speeds else None,
        storm_warning=bool(storms),
        storm_hours=storms[:24],
        items=items,
    )


__all__ = ["REGIME_LEGEND", "router"]
