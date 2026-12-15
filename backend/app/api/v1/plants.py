"""Power plant list, leaderboard and detail endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_now, get_session
from app.api.v1.common import (
    PLANT_LABELS,
    PeriodLiteral,
    as_utc,
    mean,
    period_hours,
    round_or_none,
)
from app.core.constants import FUEL_TYPES
from app.models import (
    District,
    HourlyPlantGeneration,
    PlantOutagePMS,
    PowerPlant,
    Province,
    WeatherForecast,
)
from app.schemas.api import (
    LeaderboardResponse,
    PlantDetailResponse,
    PlantListResponse,
    PlantOutageItem,
    PlantSeriesPoint,
    PlantSummary,
    PlantWeatherSummary,
    WeatherBriefItem,
)
from app.services.snapshot import build_plants_leaderboard_snapshot

router = APIRouter(prefix="/plants", tags=["plants"])

SORT_OPTIONS = ("generation_desc", "cf_desc", "operational_mw_desc", "name_asc")


async def active_outage_map(session: AsyncSession) -> dict[int, float]:
    rows = (
        await session.execute(
            select(
                PlantOutagePMS.power_plant_id,
                func.coalesce(func.sum(PlantOutagePMS.unavailable_mw), 0.0),
            )
            .where(PlantOutagePMS.is_active.is_(True), PlantOutagePMS.power_plant_id.is_not(None))
            .group_by(PlantOutagePMS.power_plant_id)
        )
    ).all()
    return {int(plant_id): float(total_mw or 0.0) for plant_id, total_mw in rows}


@router.get(
    "",
    response_model=PlantListResponse,
    summary="Santral arama, filtreleme, sıralama ve KF metrikleri",
    description=(
        "Sayfalı santral listesi. `q` ile ad/şirket araması; `fuel_type`, `province_id`, `organization`, "
        "`is_yekdem`, `has_active_outage` filtreleri; `sort=generation_desc|cf_desc|operational_mw_desc|name_asc` "
        "sıralaması. Metrikler seçilen `period` (24h/7d/30d) penceresinde hesaplanır; Kapasite Faktörü'nün paydası "
        "EPDK İşletmedeki Güç (operational_mw) değeridir."
    ),
)
async def list_plants(
    q: str | None = Query(default=None, max_length=120, description="Santral veya şirket adında arama"),
    fuel_type: str | None = Query(default=None, description="wind|solar|hydro|natural_gas|coal|geothermal|biomass|oil|other"),
    province_id: int | None = Query(default=None, ge=1, le=81),
    organization: str | None = Query(default=None, max_length=120),
    is_yekdem: bool | None = Query(default=None),
    has_active_outage: bool | None = Query(default=None),
    sort: Literal["generation_desc", "cf_desc", "operational_mw_desc", "name_asc"] = Query(default="generation_desc"),
    period: PeriodLiteral = Query(default="24h"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> PlantListResponse:
    if fuel_type is not None and fuel_type not in FUEL_TYPES:
        raise HTTPException(status_code=422, detail=f"Geçersiz fuel_type: {fuel_type!r}. Geçerli değerler: {', '.join(FUEL_TYPES)}")

    hours = period_hours(period)
    window_start = now - timedelta(hours=hours)
    outage_map = await active_outage_map(session)
    active_ids = sorted(outage_map)

    agg = (
        select(
            HourlyPlantGeneration.power_plant_id.label("pid"),
            func.coalesce(func.sum(HourlyPlantGeneration.generation_mwh), 0.0).label("total_gen"),
            func.avg(HourlyPlantGeneration.capacity_factor_pct).label("avg_cf"),
            func.avg(HourlyPlantGeneration.aic_utilization_pct).label("avg_util"),
            func.count(HourlyPlantGeneration.timestamp_utc).label("hour_count"),
        )
        .where(
            HourlyPlantGeneration.timestamp_utc >= window_start,
            HourlyPlantGeneration.timestamp_utc <= now,
        )
        .group_by(HourlyPlantGeneration.power_plant_id)
        .subquery("agg")
    )

    filters: list[Any] = []
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        filters.append(
            or_(
                func.lower(PowerPlant.name).like(like),
                func.lower(func.coalesce(PowerPlant.short_name, "")).like(like),
                func.lower(func.coalesce(PowerPlant.organization_name, "")).like(like),
            )
        )
    if fuel_type:
        filters.append(PowerPlant.fuel_type == fuel_type)
    if province_id is not None:
        filters.append(PowerPlant.province_id == province_id)
    if organization and organization.strip():
        filters.append(func.lower(func.coalesce(PowerPlant.organization_name, "")).like(f"%{organization.strip().lower()}%"))
    if is_yekdem is not None:
        filters.append(PowerPlant.is_yekdem.is_(is_yekdem))
    if has_active_outage is True:
        filters.append(PowerPlant.id.in_(active_ids or [-1]))
    elif has_active_outage is False and active_ids:
        filters.append(PowerPlant.id.not_in(active_ids))

    total = (
        await session.execute(select(func.count()).select_from(PowerPlant).where(*filters))
    ).scalar_one()

    order_map = {
        "generation_desc": (func.coalesce(agg.c.total_gen, 0.0).desc(), PowerPlant.name.asc()),
        "cf_desc": (agg.c.avg_cf.desc().nulls_last(), PowerPlant.name.asc()),
        "operational_mw_desc": (PowerPlant.operational_mw.desc().nulls_last(), PowerPlant.name.asc()),
        "name_asc": (PowerPlant.name.asc(), PowerPlant.id.asc()),
    }
    stmt = (
        select(
            PowerPlant,
            Province.name.label("province_name"),
            District.name.label("district_name"),
            agg.c.total_gen,
            agg.c.avg_cf,
            agg.c.avg_util,
            agg.c.hour_count,
        )
        .outerjoin(Province, Province.id == PowerPlant.province_id)
        .outerjoin(District, District.id == PowerPlant.district_id)
        .outerjoin(agg, agg.c.pid == PowerPlant.id)
        .where(*filters)
        .order_by(*order_map[sort])
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await session.execute(stmt)).all()

    items: list[PlantSummary] = []
    for plant, province_name, district_name, total_gen, avg_cf, avg_util, hour_count in rows:
        items.append(
            PlantSummary(
                id=plant.id,
                epias_plant_id=plant.epias_plant_id,
                name=plant.name,
                short_name=plant.short_name,
                organization_name=plant.organization_name,
                fuel_type=plant.fuel_type,
                licensed_mw=plant.licensed_mw,
                operational_mw=plant.operational_mw,
                is_hybrid=plant.is_hybrid,
                is_yekdem=plant.is_yekdem,
                eic_code=plant.eic_code,
                province_id=plant.province_id,
                province_name=province_name,
                district_id=plant.district_id,
                district_name=district_name,
                is_active=plant.is_active,
                total_generation_mwh=round(float(total_gen or 0.0), 3),
                avg_capacity_factor_pct=round_or_none(avg_cf),
                avg_aic_utilization_pct=round_or_none(avg_util),
                hour_count=int(hour_count or 0),
                has_active_outage=plant.id in outage_map,
                active_outage_mw=round_or_none(outage_map.get(plant.id)),
            )
        )

    return PlantListResponse(
        total=int(total),
        page=page,
        page_size=page_size,
        period=period,
        sort=sort,
        items=items,
    )


@router.get(
    "/leaderboard",
    response_model=LeaderboardResponse,
    summary="Günlük / haftalık / aylık Kapasite Faktörü ve üretim liderlik tablosu",
)
async def plants_leaderboard(
    period: PeriodLiteral = Query(default="24h"),
    fuel_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> LeaderboardResponse:
    if fuel_type is not None and fuel_type not in FUEL_TYPES:
        raise HTTPException(status_code=422, detail=f"Geçersiz fuel_type: {fuel_type!r}")
    hours = period_hours(period)
    snapshot = await build_plants_leaderboard_snapshot(
        session, as_of_utc=now, window_hours=hours, limit=limit, fuel_type=fuel_type
    )
    return LeaderboardResponse(
        period=period,
        window_hours=hours,
        generated_at_utc=snapshot["generated_at_utc"],
        as_of_utc=snapshot["as_of_utc"],
        metric=snapshot["metric"],
        items=snapshot["items"],
        sources=snapshot["sources"],
    )


@router.get(
    "/{plant_id}",
    response_model=PlantDetailResponse,
    summary="Santral profili, saatlik Üretim/KGÜP/EAK serisi, PMS kayıtları ve 48 saatlik hava özeti",
    responses={404: {"description": "Santral bulunamadı"}},
)
async def plant_detail(
    plant_id: int,
    range: Literal["24h", "7d", "30d"] = Query(default="24h"),
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> PlantDetailResponse:
    plant = await session.get(PowerPlant, plant_id)
    if plant is None:
        raise HTTPException(status_code=404, detail=f"Santral bulunamadı: id={plant_id}")

    province = await session.get(Province, plant.province_id) if plant.province_id else None
    district = await session.get(District, plant.district_id) if plant.district_id else None

    hours = period_hours(range)
    window_start = now - timedelta(hours=hours)
    gen_rows = (
        await session.execute(
            select(HourlyPlantGeneration)
            .where(
                HourlyPlantGeneration.power_plant_id == plant.id,
                HourlyPlantGeneration.timestamp_utc >= window_start,
                HourlyPlantGeneration.timestamp_utc <= now,
            )
            .order_by(HourlyPlantGeneration.timestamp_utc.asc())
        )
    ).scalars().all()

    series = [
        PlantSeriesPoint(
            timestamp_utc=as_utc(row.timestamp_utc),
            generation_mwh=row.generation_mwh,
            kgup_mwh=row.kgup_mwh,
            aic_mw=row.aic_mw,
            capacity_factor_pct=row.capacity_factor_pct,
            aic_utilization_pct=row.aic_utilization_pct,
            kgup_deviation_mwh=row.kgup_deviation_mwh,
        )
        for row in gen_rows
    ]
    total_gen = sum(float(row.generation_mwh or 0.0) for row in gen_rows)
    summary = {
        "window_hours": hours,
        "hour_count": len(gen_rows),
        "total_generation_mwh": round(total_gen, 3),
        "avg_capacity_factor_pct": round_or_none(mean([row.capacity_factor_pct for row in gen_rows])),
        "avg_aic_utilization_pct": round_or_none(mean([row.aic_utilization_pct for row in gen_rows])),
        "avg_kgup_deviation_mwh": round_or_none(mean([row.kgup_deviation_mwh for row in gen_rows])),
        "total_kgup_deviation_mwh": round_or_none(
            sum(float(row.kgup_deviation_mwh) for row in gen_rows if row.kgup_deviation_mwh is not None), 3
        )
        if any(row.kgup_deviation_mwh is not None for row in gen_rows)
        else None,
        "max_capacity_factor_pct": round_or_none(max((row.capacity_factor_pct for row in gen_rows if row.capacity_factor_pct is not None), default=None)),
    }

    outages = (
        await session.execute(
            select(PlantOutagePMS)
            .where(PlantOutagePMS.power_plant_id == plant.id)
            .order_by(PlantOutagePMS.is_active.desc(), PlantOutagePMS.start_utc.desc(), PlantOutagePMS.id.desc())
            .limit(20)
        )
    ).scalars().all()
    outage_items = [
        PlantOutageItem(
            id=outage.id,
            epias_message_id=outage.epias_message_id,
            fault_type=outage.fault_type,
            unavailable_mw=outage.unavailable_mw,
            start_utc=as_utc(outage.start_utc),
            end_utc=as_utc(outage.end_utc),
            description=outage.description,
            is_active=outage.is_active,
            organization_name=outage.organization_name,
        )
        for outage in outages
    ]

    weather_summary: PlantWeatherSummary | None = None
    if district is not None or province is not None:
        if district is not None:
            loc_type, loc_id, loc_name = "district", district.id, district.name
        else:
            assert province is not None
            loc_type, loc_id, loc_name = "province", province.id, province.name
        latest_run = await session.scalar(
            select(func.max(WeatherForecast.model_run_utc)).where(
                WeatherForecast.location_type == loc_type, WeatherForecast.location_id == loc_id
            )
        )
        if latest_run is not None:
            w_rows = (
                await session.execute(
                    select(WeatherForecast)
                    .where(
                        WeatherForecast.location_type == loc_type,
                        WeatherForecast.location_id == loc_id,
                        WeatherForecast.model_run_utc == latest_run,
                        WeatherForecast.forecast_for_utc >= now,
                        WeatherForecast.forecast_for_utc <= now + timedelta(hours=48),
                    )
                    .order_by(WeatherForecast.forecast_for_utc.asc())
                )
            ).scalars().all()
            weather_summary = PlantWeatherSummary(
                location_type=loc_type,
                location_id=loc_id,
                name=loc_name,
                hours=48,
                items=[
                    WeatherBriefItem(
                        forecast_for_utc=as_utc(row.forecast_for_utc),
                        wind_100m_ms=row.wind_100m_ms,
                        wind_dir_100m_deg=row.wind_dir_100m_deg,
                        ghi_wm2=row.ghi_wm2,
                        temp_c=row.temp_c,
                        wind_regime=row.wind_regime,
                    )
                    for row in w_rows
                ],
                max_wind_100m_ms=round_or_none(max((row.wind_100m_ms for row in w_rows if row.wind_100m_ms is not None), default=None)),
                avg_ghi_wm2=round_or_none(mean([row.ghi_wm2 for row in w_rows])),
            )

    return PlantDetailResponse(
        id=plant.id,
        epias_plant_id=plant.epias_plant_id,
        eic_code=plant.eic_code,
        epdk_license_no=plant.epdk_license_no,
        name=plant.name,
        short_name=plant.short_name,
        organization_name=plant.organization_name,
        fuel_type=plant.fuel_type,
        licensed_mw=plant.licensed_mw,
        operational_mw=plant.operational_mw,
        is_hybrid=plant.is_hybrid,
        is_yekdem=plant.is_yekdem,
        province_id=plant.province_id,
        province_name=province.name if province else None,
        district_id=plant.district_id,
        district_name=district.name if district else None,
        lat=plant.lat,
        lon=plant.lon,
        is_active=plant.is_active,
        range=range,
        summary=summary,
        series=series,
        outages=outage_items,
        weather_48h=weather_summary,
        labels=PLANT_LABELS,
    )


__all__ = ["active_outage_map", "router"]
