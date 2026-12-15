"""Macro endpoints: natural gas, dams, EPDK tariffs + YEKDEM, ENTSO-E Europe comparison."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_now, get_session
from app.api.v1.common import as_utc, mean, round_or_none
from app.core.constants import TARIFF_CONSUMER_GROUPS
from app.models import (
    DamHydroStat,
    EntsoeSpotPrice,
    EpdkTariff,
    HourlyMarketPrice,
    NaturalGasDaily,
    YekdemUnitCost,
)
from app.schemas.api import (
    DamStatItem,
    DamsSummaryResponse,
    EuropeComparisonPoint,
    EuropeComparisonResponse,
    GasDailyItem,
    GasSummaryResponse,
    TariffItem,
    TariffsResponse,
    YekdemCostItem,
)

router = APIRouter(tags=["macro"])

TARIFF_DISCLAIMER = (
    "Tarife değerleri EPDK karar tablolarından periyodik içe aktarılır; bağlayıcı olan resmi EPDK tarifesidir. "
    "YEKBED, EPİAŞ tarafından aylık yayımlanan YEKDEM birim maliyetidir (TL/MWh)."
)


@router.get("/gas/summary", response_model=GasSummaryResponse, summary="Doğal gaz: STP GRF, hacim, giriş/çıkış, depolama stoku")
async def gas_summary(
    days: int = Query(default=30, ge=1, le=180),
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> GasSummaryResponse:
    start_day = now.astimezone().date() - timedelta(days=days - 1)
    # Use Turkey-local calendar date for the window start.
    from app.etl.time_utils import to_turkey_date

    start_day = to_turkey_date(now) - timedelta(days=days - 1)
    rows = (
        await session.execute(
            select(NaturalGasDaily)
            .where(NaturalGasDaily.gas_date >= start_day)
            .order_by(NaturalGasDaily.gas_date.asc())
        )
    ).scalars().all()
    items = [
        GasDailyItem(
            gas_date=row.gas_date,
            grf_try_1000sm3=row.grf_try_1000sm3,
            grf_usd_1000sm3=row.grf_usd_1000sm3,
            trade_volume_sm3=row.trade_volume_sm3,
            total_entry_sm3=row.total_entry_sm3,
            total_exit_sm3=row.total_exit_sm3,
            storage_stock_sm3=row.storage_stock_sm3,
        )
        for row in rows
    ]
    latest = items[-1] if items else None
    net_flow = None
    if latest is not None and latest.total_entry_sm3 is not None and latest.total_exit_sm3 is not None:
        net_flow = round(latest.total_entry_sm3 - latest.total_exit_sm3, 2)
    return GasSummaryResponse(days=days, count=len(items), latest=latest, net_flow_sm3=net_flow, items=items)


@router.get("/dams/summary", response_model=DamsSummaryResponse, summary="Baraj doluluk oranları, geçen yıl kıyası, gelen su ve enerji karşılığı")
async def dams_summary(session: AsyncSession = Depends(get_session)) -> DamsSummaryResponse:
    latest_date = await session.scalar(select(func.max(DamHydroStat.stat_date)))
    if latest_date is None:
        return DamsSummaryResponse(stat_date=None, count=0, items=[])
    rows = (
        await session.execute(
            select(DamHydroStat).where(DamHydroStat.stat_date == latest_date)
        )
    ).scalars().all()
    items: list[DamStatItem] = []
    for row in rows:
        change = None
        if row.active_fill_pct is not None and row.prev_year_fill_pct is not None:
            change = round(float(row.active_fill_pct) - float(row.prev_year_fill_pct), 2)
        items.append(
            DamStatItem(
                stat_date=row.stat_date,
                basin_or_dam_name=row.basin_or_dam_name,
                active_fill_pct=row.active_fill_pct,
                prev_year_fill_pct=row.prev_year_fill_pct,
                change_yoy_pp=change,
                inflow_m3s=row.inflow_m3s,
                energy_equivalent_gwh=row.energy_equivalent_gwh,
            )
        )
    items.sort(key=lambda item: (item.active_fill_pct is None, -(item.active_fill_pct or 0.0), item.basin_or_dam_name))
    inflows = [item.inflow_m3s for item in items if item.inflow_m3s is not None]
    energies = [item.energy_equivalent_gwh for item in items if item.energy_equivalent_gwh is not None]
    return DamsSummaryResponse(
        stat_date=latest_date,
        count=len(items),
        avg_active_fill_pct=round_or_none(mean([item.active_fill_pct for item in items])),
        avg_prev_year_fill_pct=round_or_none(mean([item.prev_year_fill_pct for item in items])),
        total_inflow_m3s=round_or_none(sum(inflows)) if inflows else None,
        total_energy_equivalent_gwh=round_or_none(sum(energies)) if energies else None,
        items=items,
    )


@router.get("/tariffs", response_model=TariffsResponse, summary="Güncel EPDK elektrik tarifeleri (abone grubu filtreli) + YEKDEM YEKBED özeti")
async def tariffs(
    consumer_group: str | None = Query(default=None, description="residential|commercial|industrial|agricultural|street_lighting|other"),
    session: AsyncSession = Depends(get_session),
) -> TariffsResponse:
    if consumer_group is not None and consumer_group not in TARIFF_CONSUMER_GROUPS:
        raise HTTPException(status_code=422, detail=f"Geçersiz consumer_group: {consumer_group!r}")
    effective_from = await session.scalar(select(func.max(EpdkTariff.effective_from)))
    items: list[TariffItem] = []
    if effective_from is not None:
        stmt = select(EpdkTariff).where(EpdkTariff.effective_from == effective_from)
        if consumer_group:
            stmt = stmt.where(EpdkTariff.consumer_group == consumer_group)
        stmt = stmt.order_by(EpdkTariff.consumer_group.asc(), EpdkTariff.voltage_level.asc(), EpdkTariff.time_type.asc())
        rows = (await session.execute(stmt)).scalars().all()
        items = [
            TariffItem(
                id=row.id,
                effective_from=row.effective_from,
                consumer_group=row.consumer_group,
                voltage_level=row.voltage_level,
                time_type=row.time_type,
                energy_kr_kwh=row.energy_kr_kwh,
                distribution_kr_kwh=row.distribution_kr_kwh,
                total_kr_kwh=row.total_kr_kwh,
                source_url=row.source_url,
            )
            for row in rows
        ]
    yekdem_rows = (
        await session.execute(select(YekdemUnitCost).order_by(YekdemUnitCost.period_date.desc()).limit(12))
    ).scalars().all()
    yekdem_history = [YekdemCostItem(period_date=row.period_date, yekbed_try_mwh=row.yekbed_try_mwh) for row in yekdem_rows]
    return TariffsResponse(
        effective_from=effective_from,
        count=len(items),
        items=items,
        yekdem_latest=yekdem_history[0] if yekdem_history else None,
        yekdem_history=yekdem_history,
        disclaimer=TARIFF_DISCLAIMER,
    )


@router.get(
    "/europe/comparison",
    response_model=EuropeComparisonResponse,
    summary="Türkiye PTF (€/MWh) ile Yunanistan, Bulgaristan ve Almanya (DE-LU) spot fiyatları + sınır akışları",
)
async def europe_comparison(
    days: int = Query(default=7, ge=1, le=30),
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> EuropeComparisonResponse:
    now_utc = as_utc(now)
    assert now_utc is not None
    start_utc = now_utc - timedelta(days=days)

    tr_rows = (
        await session.execute(
            select(HourlyMarketPrice)
            .where(
                HourlyMarketPrice.timestamp_utc >= start_utc,
                HourlyMarketPrice.timestamp_utc <= now_utc,
                HourlyMarketPrice.ptf_eur.is_not(None),
            )
            .order_by(HourlyMarketPrice.timestamp_utc.asc())
        )
    ).scalars().all()
    eu_rows = (
        await session.execute(
            select(EntsoeSpotPrice)
            .where(EntsoeSpotPrice.timestamp_utc >= start_utc, EntsoeSpotPrice.timestamp_utc <= now_utc)
            .order_by(EntsoeSpotPrice.timestamp_utc.asc())
        )
    ).scalars().all()

    merged: dict[datetime, dict[str, float | None]] = {}

    def bucket(timestamp: datetime) -> dict[str, float | None]:
        key = as_utc(timestamp).replace(minute=0, second=0, microsecond=0)
        if key not in merged:
            merged[key] = {
                "tr_eur_mwh": None,
                "gr_eur_mwh": None,
                "bg_eur_mwh": None,
                "de_lu_eur_mwh": None,
                "flow_gr_mw": None,
                "flow_bg_mw": None,
            }
        return merged[key]

    for row in tr_rows:
        bucket(row.timestamp_utc)["tr_eur_mwh"] = row.ptf_eur
    for row in eu_rows:
        entry = bucket(row.timestamp_utc)
        if row.country_code == "GR":
            entry["gr_eur_mwh"] = row.price_eur_mwh
            entry["flow_gr_mw"] = row.cross_border_flow_mw
        elif row.country_code == "BG":
            entry["bg_eur_mwh"] = row.price_eur_mwh
            entry["flow_bg_mw"] = row.cross_border_flow_mw
        elif row.country_code == "DE-LU":
            entry["de_lu_eur_mwh"] = row.price_eur_mwh
        elif row.country_code == "TR":
            entry["tr_eur_mwh"] = row.price_eur_mwh

    items = [
        EuropeComparisonPoint(timestamp_utc=timestamp, **values)
        for timestamp, values in sorted(merged.items())
    ]
    averages = {
        key: round_or_none(mean([getattr(item, key) for item in items]))
        for key in ("tr_eur_mwh", "gr_eur_mwh", "bg_eur_mwh", "de_lu_eur_mwh", "flow_gr_mw", "flow_bg_mw")
    }
    latest = items[-1] if items else None
    spreads: dict[str, float | None] = {"tr_minus_gr": None, "tr_minus_bg": None, "tr_minus_de_lu": None}
    if latest is not None and latest.tr_eur_mwh is not None:
        if latest.gr_eur_mwh is not None:
            spreads["tr_minus_gr"] = round(latest.tr_eur_mwh - latest.gr_eur_mwh, 2)
        if latest.bg_eur_mwh is not None:
            spreads["tr_minus_bg"] = round(latest.tr_eur_mwh - latest.bg_eur_mwh, 2)
        if latest.de_lu_eur_mwh is not None:
            spreads["tr_minus_de_lu"] = round(latest.tr_eur_mwh - latest.de_lu_eur_mwh, 2)

    return EuropeComparisonResponse(
        days=days,
        start_utc=start_utc,
        end_utc=now_utc,
        count=len(items),
        averages_eur_mwh=averages,
        latest_spreads_eur_mwh=spreads,
        latest=latest,
        items=items,
        note=(
            "Türkiye PTF değeri TCMB USD/TRY kuru ile €/MWh'ye çevrilir (ptf_eur). "
            "cross_border_flow_mw pozitifse Türkiye'den ilgili ülkeye net fiziksel ihracatı gösterir (ENTSO-E A11)."
        ),
    )
