"""Organization (company) leaderboard endpoint."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_now, get_session
from app.api.v1.common import PeriodLiteral, iso, period_hours, round_or_none
from app.models import HourlyPlantGeneration, PowerPlant
from app.schemas.api import OrganizationLeaderboardItem, OrganizationLeaderboardResponse

router = APIRouter(prefix="/organizations", tags=["plants"])


@router.get(
    "/leaderboard",
    response_model=OrganizationLeaderboardResponse,
    summary="Şirket bazlı toplam üretim, kurulu güç ve ortalama Kapasite Faktörü sıralaması",
)
async def organizations_leaderboard(
    range: PeriodLiteral = Query(default="24h"),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> OrganizationLeaderboardResponse:
    hours = period_hours(range)
    window_start = now - timedelta(hours=hours)

    plants = (
        await session.execute(
            select(PowerPlant.id, PowerPlant.organization_name, PowerPlant.operational_mw).where(
                PowerPlant.is_active.is_(True), PowerPlant.organization_name.is_not(None)
            )
        )
    ).all()
    org_plants: dict[str, set[int]] = {}
    org_capacity: dict[str, float] = {}
    for plant_id, org_name, operational_mw in plants:
        name = str(org_name).strip()
        if not name:
            continue
        org_plants.setdefault(name, set()).add(int(plant_id))
        org_capacity[name] = org_capacity.get(name, 0.0) + float(operational_mw or 0.0)

    rows = (
        await session.execute(
            select(
                PowerPlant.organization_name,
                func.coalesce(func.sum(HourlyPlantGeneration.generation_mwh), 0.0).label("total_gen"),
                func.coalesce(
                    func.sum(HourlyPlantGeneration.generation_mwh)
                    / func.nullif(func.sum(HourlyPlantGeneration.aic_mw), 0.0)
                    * 100.0,
                    0.0,
                ).label("weighted_util"),
            )
            .join(HourlyPlantGeneration, HourlyPlantGeneration.power_plant_id == PowerPlant.id)
            .where(
                PowerPlant.organization_name.is_not(None),
                HourlyPlantGeneration.timestamp_utc >= window_start,
                HourlyPlantGeneration.timestamp_utc <= now,
            )
            .group_by(PowerPlant.organization_name)
        )
    ).all()

    # Weighted average capacity factor = Σ üretim / Σ (işletmedeki güç × saat) × 100.
    cf_rows = (
        await session.execute(
            select(
                PowerPlant.organization_name,
                func.coalesce(func.sum(HourlyPlantGeneration.generation_mwh), 0.0).label("total_gen"),
                func.coalesce(func.sum(PowerPlant.operational_mw), 0.0).label("capacity_hours"),
            )
            .join(HourlyPlantGeneration, HourlyPlantGeneration.power_plant_id == PowerPlant.id)
            .where(
                PowerPlant.organization_name.is_not(None),
                PowerPlant.operational_mw.is_not(None),
                PowerPlant.operational_mw > 0,
                HourlyPlantGeneration.timestamp_utc >= window_start,
                HourlyPlantGeneration.timestamp_utc <= now,
            )
            .group_by(PowerPlant.organization_name)
        )
    ).all()
    weighted_cf: dict[str, float] = {}
    for org_name, total_gen, capacity_hours in cf_rows:
        if capacity_hours and float(capacity_hours) > 0:
            weighted_cf[str(org_name)] = min(105.0, float(total_gen or 0.0) / float(capacity_hours) * 100.0)

    totals_by_org: dict[str, float] = {}
    for org_name, total_gen, _weighted_util in rows:
        if org_name is not None:
            totals_by_org[str(org_name)] = float(total_gen or 0.0)

    items_raw = []
    for org_name, total_gen in totals_by_org.items():
        items_raw.append(
            {
                "organization_name": org_name,
                "plant_count": len(org_plants.get(org_name, set())),
                "capacity_mw": round(org_capacity.get(org_name, 0.0), 2),
                "total_generation_mwh": round(total_gen, 3),
                "avg_capacity_factor_pct": round_or_none(weighted_cf.get(org_name)),
            }
        )
    items_raw.sort(key=lambda item: (-item["total_generation_mwh"], item["organization_name"]))
    items = [OrganizationLeaderboardItem(rank=index, **item) for index, item in enumerate(items_raw[:limit], start=1)]

    return OrganizationLeaderboardResponse(
        period=range,
        window_hours=hours,
        generated_at_utc=iso(now),
        count=len(items),
        items=items,
    )
