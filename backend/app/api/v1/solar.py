"""Solar yield (PVGIS) and portfolio simulator endpoints (Phase 7 / v2.0)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_now, get_session
from app.etl.pvgis_client import PvgisClient, PvgisError
from app.models import District, HourlyMarketPrice, Province, YekdemUnitCost
from app.schemas.api import (
    PortfolioSimulationRequest,
    PortfolioSimulationResponse,
    SolarYieldResponse,
)
from app.services.cache import cached_json
from app.services.portfolio import simulate_portfolio

logger = logging.getLogger(__name__)
router = APIRouter(tags=["solar-portfolio"])

SOLAR_NOTE = (
    "PVGIS varsayılan kayıpları (sistem kaybı %14, serbest montaj, optimum eğim/azimut) ile 1 kWp referans sistemin "
    "yıllık üretimidir; 1 MW GES = 1000 kWp için 1000 ile çarpılıp GWh'e çevrilmiştir. Gerçek saha verimi "
    "gölgeleme, kirlilik, bağlantı kısıtları ve panel teknolojisine göre değişir."
)


@router.get(
    "/solar/yield/{location_type}/{location_id}",
    response_model=SolarYieldResponse,
    summary="İl/İlçe için 1 MW GES yıllık verim hesaplayıcı (EU JRC PVGIS)",
    description="PVGIS v5.2 PVcalc uç noktasından yıllık ve aylık üretim (kWh/kWp) çekilir; sonuç 24 saat Redis'te önbelleklenir.",
    responses={404: {"description": "Konum bulunamadı"}, 503: {"description": "PVGIS servisine ulaşılamadı"}},
)
async def solar_yield(
    request: Request,
    location_type: str,
    location_id: int,
    session: AsyncSession = Depends(get_session),
) -> SolarYieldResponse:
    if location_type not in ("province", "district"):
        raise HTTPException(status_code=404, detail="Geçersiz konum türü (province veya district olmalı).")
    if location_type == "province":
        location = await session.get(Province, location_id)
        name = location.name if location else None
    else:
        location = await session.get(District, location_id)
        name = location.name if location else None
    if location is None or name is None:
        raise HTTPException(status_code=404, detail=f"Konum bulunamadı: {location_type} #{location_id}")
    lat, lon = float(location.lat), float(location.lon)

    async def produce() -> dict:
        injected = getattr(request.app.state, "pvgis_client", None)
        client = injected
        temporary = None
        try:
            if client is None:
                temporary = PvgisClient()
                client = temporary
            result = await client.estimate_yield(lat, lon, peak_power_kwp=1000.0, loss_pct=14.0)
        except PvgisError as exc:
            raise HTTPException(status_code=503, detail=f"PVGIS servisine ulaşılamadı: {exc}") from exc
        finally:
            if temporary is not None:
                await temporary.aclose()
        payload = SolarYieldResponse(
            location_type=location_type,
            location_id=location_id,
            name=name,
            lat=lat,
            lon=lon,
            peak_power_kwp=1000.0,
            annual_kwh_per_kwp=result.annual_kwh_per_kwp,
            annual_gwh_for_1mw=round(result.annual_kwh_per_kwp / 1000.0, 4),
            monthly_gwh_for_1mw=[round(value / 1000.0, 4) for value in result.monthly_kwh_per_kwp],
            optimal_angle_deg=result.optimal_angle_deg,
            optimal_azimuth_deg=result.optimal_azimuth_deg,
            system_loss_pct=result.system_loss_pct,
            source=result.source,
            note=SOLAR_NOTE,
        )
        return payload.model_dump(mode="json")

    data = await cached_json(request, f"api:solar:yield:{location_type}:{location_id}", 86400, produce)
    return data


@router.post(
    "/portfolio/simulate",
    response_model=PortfolioSimulationResponse,
    summary="Portföy için günlük tahmini PTF/YEKDEM geliri ve dengesizlik maliyeti simülatörü",
    description="Son 24 saatin ortalama PTF/SMF değerleri ve güncel YEKBED kullanılarak basitleştirilmiş gelir simülasyonu üretir.",
)
async def portfolio_simulate(
    body: PortfolioSimulationRequest,
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> PortfolioSimulationResponse:
    start = now - timedelta(hours=24)
    price_rows = (
        await session.execute(
            select(HourlyMarketPrice)
            .where(
                HourlyMarketPrice.timestamp_utc >= start,
                HourlyMarketPrice.timestamp_utc <= now,
                HourlyMarketPrice.ptf_try.is_not(None),
            )
            .order_by(HourlyMarketPrice.timestamp_utc.asc())
        )
    ).scalars().all()
    if not price_rows:
        raise HTTPException(status_code=404, detail="Son 24 saatte piyasa fiyatı verisi bulunamadı.")
    yekbed_row = (
        await session.execute(select(YekdemUnitCost).order_by(YekdemUnitCost.period_date.desc()).limit(1))
    ).scalar_one_or_none()
    prices = [{"ptf_try": row.ptf_try, "smf_try": row.smf_try} for row in price_rows]
    try:
        result = simulate_portfolio(
            [position.model_dump() for position in body.positions],
            prices,
            yekbed_try_mwh=yekbed_row.yekbed_try_mwh if yekbed_row is not None else None,
            imbalance_penalty_factor=body.imbalance_penalty_factor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return PortfolioSimulationResponse(**result)
