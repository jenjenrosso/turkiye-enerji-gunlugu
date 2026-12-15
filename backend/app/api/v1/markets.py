"""Market price and generation time-series endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_now, get_session
from app.api.v1.common import REALTIME_LABEL, UEVM_LABEL, as_utc, resolve_time_range
from app.models import HourlyConsumption, HourlyGenerationBySource, HourlyMarketPrice
from app.schemas.api import (
    ConsumptionItem,
    GenerationBySourceItem,
    GenerationResponse,
    MarketPriceItem,
    MarketPricesResponse,
)
from app.services.snapshot import SOURCE_ATTRIBUTIONS

router = APIRouter(prefix="/markets", tags=["markets"])


@router.get(
    "/prices",
    response_model=MarketPricesResponse,
    summary="Saatlik PTF (TL/USD/EUR), SMF, GİP AOF, Sistem Yönü, YAL/YAT ve dengesizlik serisi",
    description=(
        "`start`/`end` ISO 8601 tarih-saat veya `YYYY-MM-DD` (Europe/Istanbul günü) olabilir. "
        "Varsayılan: son 48 saat. Maksimum aralık 62 gündür."
    ),
)
async def market_prices(
    start: str | None = Query(default=None, description="Başlangıç (ISO 8601 veya YYYY-MM-DD)"),
    end: str | None = Query(default=None, description="Bitiş (ISO 8601 veya YYYY-MM-DD, gün sonu dahil)"),
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> MarketPricesResponse:
    start_utc, end_utc = resolve_time_range(start, end, default_hours=48, max_days=62, now=now)
    rows = (
        await session.execute(
            select(HourlyMarketPrice)
            .where(HourlyMarketPrice.timestamp_utc >= start_utc, HourlyMarketPrice.timestamp_utc < end_utc)
            .order_by(HourlyMarketPrice.timestamp_utc.asc())
        )
    ).scalars().all()
    items = [
        MarketPriceItem(
            timestamp_utc=as_utc(row.timestamp_utc),
            ptf_try=row.ptf_try,
            ptf_usd=row.ptf_usd,
            ptf_eur=row.ptf_eur,
            smf_try=row.smf_try,
            system_direction=row.system_direction,
            pos_imbalance_try=row.pos_imbalance_try,
            neg_imbalance_try=row.neg_imbalance_try,
            gip_aof_try=row.gip_aof_try,
            yal_mwh=row.yal_mwh,
            yat_mwh=row.yat_mwh,
            is_finalized=bool(row.is_finalized),
        )
        for row in rows
    ]
    return MarketPricesResponse(start_utc=start_utc, end_utc=end_utc, count=len(items), items=items, sources=SOURCE_ATTRIBUTIONS[:1])


@router.get(
    "/generation",
    response_model=GenerationResponse,
    summary="Kaynak bazlı üretim ve tüketim serisi (realtime | uevm)",
    description=(
        "`data_type=realtime`: Gerçek Zamanlı Üretim (Lisanslı SCADA, ~1–2 saat gecikmeli; lisanssız santraller görünmez). "
        "`data_type=uevm`: Kesinleşmiş Aylık Üretim (lisanssız dahil, kaynak bazlı). "
        "Tüketim serisi (gerçek zamanlı tüketim, yük tahmin planı, UEÇM) her iki modda da döner."
    ),
)
async def market_generation(
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
    data_type: Literal["realtime", "uevm"] = Query(default="realtime"),
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> GenerationResponse:
    default_hours = 48 if data_type == "realtime" else 24 * 45  # UEVM: previous month + buffer
    start_utc, end_utc = resolve_time_range(start, end, default_hours=default_hours, max_days=62, now=now)

    gen_rows = (
        await session.execute(
            select(HourlyGenerationBySource)
            .where(
                HourlyGenerationBySource.data_type == data_type,
                HourlyGenerationBySource.timestamp_utc >= start_utc,
                HourlyGenerationBySource.timestamp_utc < end_utc,
            )
            .order_by(HourlyGenerationBySource.timestamp_utc.asc(), HourlyGenerationBySource.source_type.asc())
        )
    ).scalars().all()
    items = [
        GenerationBySourceItem(
            timestamp_utc=as_utc(row.timestamp_utc),
            source_type=row.source_type,
            generation_mwh=row.generation_mwh,
        )
        for row in gen_rows
    ]

    cons_rows = (
        await session.execute(
            select(HourlyConsumption)
            .where(HourlyConsumption.timestamp_utc >= start_utc, HourlyConsumption.timestamp_utc < end_utc)
            .order_by(HourlyConsumption.timestamp_utc.asc())
        )
    ).scalars().all()
    consumption = [
        ConsumptionItem(
            timestamp_utc=as_utc(row.timestamp_utc),
            realtime_mwh=row.realtime_mwh,
            load_forecast_mwh=row.load_forecast_mwh,
            uecm_mwh=row.uecm_mwh,
        )
        for row in cons_rows
    ]
    return GenerationResponse(
        data_type=data_type,
        label=REALTIME_LABEL if data_type == "realtime" else UEVM_LABEL,
        start_utc=start_utc,
        end_utc=end_utc,
        count=len(items),
        items=items,
        consumption=consumption,
    )
