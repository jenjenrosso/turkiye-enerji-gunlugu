"""Phase-1 ETL jobs: EPİAŞ v2, TCMB EVDS, ENTSO-E, R2 snapshots, scheduler & CLI.

Task overview
-------------
* ``markets`` / ``dgp``     — PTF, GİP AOF, SMF, sistem yönü, YAL/YAT, pozitif/negatif dengesizlik
* ``generation``            — kaynak bazlı gerçek zamanlı üretim
* ``consumption``           — gerçek zamanlı tüketim, yük tahmin planı, UEÇM
* ``ritm``                  — 10 dk RİTM RES üretim + Q5/Q25/Q75/Q95 tahmin bantları
* ``plants``                — santral + organizasyon listesi (power_plants upsert)
* ``plant_generation``      — rt-gen-bulk + KGÜP (dpp-bulk) + EAK (aic) + KF/EAK/sapma metrikleri
* ``pms``                   — Piyasa Mesaj Sistemi arıza/bakım bildirimleri
* ``uevm``                  — aylık kesinleşmiş üretim (lisanssız dahil, kaynak bazlı)
* ``renewables``            — YEKDEM birim maliyeti (YEKBED)
* ``dams``                  — baraj doluluk, gelen su, enerji karşılığı
* ``gas``                   — doğal gaz GRF, hacim, giriş/çıkış, depolama stoku
* ``fx``                    — TCMB kurları + PTF USD/EUR dönüşümü
* ``entsoe``                — Yunanistan/Bulgaristan/Almanya spot fiyatları + sınır akışları
* ``snapshots``             — dashboard.json / plants_leaderboard.json / ritm_latest.json (+ R2)

CLI examples
------------
    python -m app.etl.jobs --mock                      # tüm mock ETL (dün + bugün)
    python -m app.etl.jobs --mock --date 2026-12-15    # tek gün
    python -m app.etl.jobs --task ritm --mock          # tek görev
    python -m app.etl.jobs                             # canlı (EPİAŞ/TCMB/ENTSO-E)
    python -m app.etl.jobs --schedule                  # APScheduler ile sürekli çalış
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Sequence

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.constants import FUEL_TYPES
from app.core.database import create_engine_from_url
from app.core.redis import close_redis_client, get_redis_client
from app.etl.db_utils import upsert_rows
from app.etl.entsoe_client import (
    DEFAULT_FLOW_COUNTRIES,
    DEFAULT_PRICE_COUNTRIES,
    build_entsoe_client,
)
from app.etl.epdk_importer import (
    DEFAULT_EPDK_SAMPLE_PATH,
    DEFAULT_TARIFF_SAMPLE_PATH,
    import_epdk_samples,
    import_sample_tariffs,
)
from app.etl.epias_client import build_epias_client
from app.etl.fuel_mapping import RT_GEN_COLUMN_MAP, map_fuel_type, map_system_direction, normalize_key
from app.etl.mock_data import MockEntsoeSource, MockEpiasSource, MockTcmbSource
from app.etl.tcmb_client import build_tcmb_client
from app.etl.time_utils import (
    TURKEY_TZ,
    UTC,
    chunked,
    ensure_utc,
    extract_timestamp,
    first_float,
    month_bounds,
    parse_date,
    parse_epias_datetime,
    pick,
    previous_month,
    to_bool,
    to_float,
    to_turkey_date,
    turkey_day_utc_bounds,
    utcnow,
)
from app.models import (
    DamHydroStat,
    District,
    EntsoeSpotPrice,
    ExchangeRateDaily,
    HourlyConsumption,
    HourlyGenerationBySource,
    HourlyMarketPrice,
    HourlyPlantGeneration,
    NaturalGasDaily,
    PlantOutagePMS,
    PowerPlant,
    Province,
    WindRitmForecast,
    YekdemUnitCost,
)
from app.etl.weather import build_weather_provider, resolve_weather_provider_name
from app.etl.weather.mock_provider import MockWeatherProvider
from app.etl.weather.sync import sync_weather_forecasts
from app.services.alert_engine import evaluate_alerts
from app.services.analytics import compute_hourly_metrics
from app.services.fcm import NoopFcmSender, build_fcm_sender
from app.services.r2_storage import R2Storage
from app.services.snapshot import SnapshotExporter

logger = logging.getLogger(__name__)

_RT_GEN_COLUMNS_LOWER: dict[str, str] = {key.lower(): value for key, value in RT_GEN_COLUMN_MAP.items()}
_PRICE_COLUMNS: tuple[str, ...] = (
    "timestamp_utc",
    "ptf_try",
    "ptf_usd",
    "ptf_eur",
    "smf_try",
    "system_direction",
    "pos_imbalance_try",
    "neg_imbalance_try",
    "gip_aof_try",
    "yal_mwh",
    "yat_mwh",
    "is_finalized",
)
_PRICE_UPDATE_COLUMNS: tuple[str, ...] = tuple(c for c in _PRICE_COLUMNS if c != "timestamp_utc")

ALL_TASKS: tuple[str, ...] = (
    "markets",
    "dgp",
    "generation",
    "consumption",
    "ritm",
    "plants",
    "plant_generation",
    "pms",
    "uevm",
    "renewables",
    "dams",
    "gas",
    "fx",
    "entsoe",
    "weather",
    "snapshots",
    "alerts",
)


@dataclass
class TaskResult:
    task: str
    rows: int = 0
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"task": self.task, "rows": self.rows, "details": self.details}


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------
def _row_values(obj: Any) -> dict[str, Any]:
    return {column.name: getattr(obj, column.name) for column in obj.__table__.columns}


async def _safe_fetch(errors: list[str], label: str, func: Any, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
    """Call an EPİAŞ/ENTSO-E fetch method, logging & collecting errors instead of raising."""
    try:
        rows = await func(*args, **kwargs)
        return list(rows or [])
    except Exception as exc:  # noqa: BLE001 - one failing endpoint must not abort the whole job
        message = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
        logger.warning("ETL kaynağı '%s' alınamadı: %s: %s", label, type(exc).__name__, message)
        errors.append(f"{label}: {type(exc).__name__}: {message}")
        return []


# ---------------------------------------------------------------------------
# 1) Market prices
# ---------------------------------------------------------------------------
async def sync_market_prices(
    session: AsyncSession,
    source: Any,
    day: date | datetime | str,
    *,
    include_dam: bool = True,
    include_idm: bool = True,
    include_dgp: bool = True,
    now: datetime | None = None,
) -> TaskResult:
    """Upsert PTF/SMF/system-direction/imbalance/YAL-YAT rows for a Turkey calendar day."""
    day = to_turkey_date(day)
    now_utc = ensure_utc(now) if now is not None else utcnow()
    start_ts, end_ts = turkey_day_utc_bounds(day)
    errors: list[str] = []

    existing_rows = (
        await session.execute(
            select(HourlyMarketPrice).where(
                HourlyMarketPrice.timestamp_utc >= start_ts, HourlyMarketPrice.timestamp_utc < end_ts
            )
        )
    ).scalars().all()
    merged: dict[datetime, dict[str, Any]] = {}
    existing_flags: dict[datetime, bool] = {}
    for obj in existing_rows:
        key = ensure_utc(obj.timestamp_utc)
        values = _row_values(obj)
        values["timestamp_utc"] = key
        merged[key] = values
        existing_flags[key] = bool(obj.is_finalized)

    def put(timestamp: datetime | None, **fields: Any) -> None:
        if timestamp is None:
            return
        target = merged.setdefault(timestamp, {"timestamp_utc": timestamp})
        for field_name, value in fields.items():
            if value is not None:
                target[field_name] = value

    if include_dam:
        for row in await _safe_fetch(errors, "dam/mcp", source.fetch_mcp, day, day):
            put(
                extract_timestamp(row),
                ptf_try=first_float(row, "price", "ptf", "mcp"),
                ptf_usd=first_float(row, "priceUsd", "ptfUsd", "usd"),
                ptf_eur=first_float(row, "priceEur", "ptfEur", "eur"),
            )
    if include_idm:
        for row in await _safe_fetch(errors, "idm/wap", source.fetch_wap, day, day):
            put(
                extract_timestamp(row),
                gip_aof_try=first_float(row, "wap", "weightedAveragePrice", "aof", "price"),
            )
    if include_dgp:
        for row in await _safe_fetch(errors, "bpm/smp", source.fetch_smp, day, day):
            put(extract_timestamp(row), smf_try=first_float(row, "systemMarginalPrice", "smf", "smp", "price"))
        for row in await _safe_fetch(errors, "bpm/system-direction", source.fetch_system_direction, day, day):
            put(
                extract_timestamp(row),
                system_direction=map_system_direction(
                    pick(row, "systemDirection", "systemStatus", "direction", "status", "value")
                ),
            )
        for row in await _safe_fetch(errors, "bpm/up-regulation", source.fetch_bpm_up, day, day):
            put(
                extract_timestamp(row),
                yal_mwh=first_float(
                    row,
                    "yal",
                    "upRegulation",
                    "upRegulationAmount",
                    "upRegulationQuantity",
                    "total",
                    "amount",
                    "quantity",
                    "toplam",
                    "value",
                ),
            )
        for row in await _safe_fetch(errors, "bpm/down-regulation", source.fetch_bpm_down, day, day):
            put(
                extract_timestamp(row),
                yat_mwh=first_float(
                    row,
                    "yat",
                    "downRegulation",
                    "downRegulationAmount",
                    "downRegulationQuantity",
                    "total",
                    "amount",
                    "quantity",
                    "toplam",
                    "value",
                ),
            )
        # Combined PTF/SMF/positive-negative imbalance price report (reporting-service).
        for row in await _safe_fetch(errors, "reporting/ptf-smf-sdf", source.fetch_ptf_smf_imbalance, day, day):
            put(
                extract_timestamp(row),
                # PTF (and its USD/EUR conversions) belongs to the DAM task; a DGP-only
                # refresh must not overwrite it without recomputing FX conversions.
                ptf_try=first_float(row, "ptf") if include_dam else None,
                smf_try=first_float(row, "smf"),
                pos_imbalance_try=first_float(
                    row, "positiveImbalance", "posImbalance", "positiveImbalancePrice", "posImbalancePrice"
                ),
                neg_imbalance_try=first_float(
                    row, "negativeImbalance", "negImbalance", "negativeImbalancePrice", "negImbalancePrice"
                ),
                system_direction=map_system_direction(pick(row, "systemStatus", "systemDirection", "direction")),
            )

    cutoff = now_utc - timedelta(hours=2)
    rows: list[dict[str, Any]] = []
    for timestamp in sorted(merged):
        row = merged[timestamp]
        row["timestamp_utc"] = timestamp
        row["is_finalized"] = existing_flags.get(timestamp, False) or timestamp <= cutoff
        for column in _PRICE_COLUMNS:
            row.setdefault(column, None)
        rows.append(row)

    written = await upsert_rows(
        session,
        HourlyMarketPrice,
        rows,
        index_elements=["timestamp_utc"],
        update_columns=list(_PRICE_UPDATE_COLUMNS),
    )
    return TaskResult(
        "market_prices",
        written,
        {"day": day.isoformat(), "hours": len(rows), "errors": errors},
    )


# ---------------------------------------------------------------------------
# 2) Real-time generation by source
# ---------------------------------------------------------------------------
async def sync_generation_by_source(session: AsyncSession, source: Any, day: date | datetime | str) -> TaskResult:
    day = to_turkey_date(day)
    errors: list[str] = []
    raw_rows = await _safe_fetch(errors, "generation/realtime-generation", source.fetch_generation_realtime, day, day)
    totals: dict[tuple[datetime, str], float] = {}
    for row in raw_rows:
        timestamp = extract_timestamp(row)
        if timestamp is None:
            continue
        for raw_column, value in row.items():
            canonical = _RT_GEN_COLUMNS_LOWER.get(str(raw_column).lower())
            if canonical is None:
                continue
            amount = to_float(value)
            if amount is None:
                continue
            key = (timestamp, canonical)
            totals[key] = totals.get(key, 0.0) + amount
    rows = [
        {
            "timestamp_utc": timestamp,
            "source_type": source_type,
            "data_type": "realtime",
            "generation_mwh": round(value, 4),
        }
        for (timestamp, source_type), value in sorted(totals.items())
    ]
    written = await upsert_rows(
        session,
        HourlyGenerationBySource,
        rows,
        index_elements=["timestamp_utc", "source_type", "data_type"],
        update_columns=["generation_mwh"],
    )
    return TaskResult("generation_by_source", written, {"day": day.isoformat(), "errors": errors})


# ---------------------------------------------------------------------------
# 3) Consumption / load forecast / UEÇM
# ---------------------------------------------------------------------------
async def sync_consumption(session: AsyncSession, source: Any, day: date | datetime | str) -> TaskResult:
    day = to_turkey_date(day)
    errors: list[str] = []
    start_ts, end_ts = turkey_day_utc_bounds(day)
    existing_rows = (
        await session.execute(
            select(HourlyConsumption).where(
                HourlyConsumption.timestamp_utc >= start_ts, HourlyConsumption.timestamp_utc < end_ts
            )
        )
    ).scalars().all()
    merged: dict[datetime, dict[str, Any]] = {}
    for obj in existing_rows:
        key = ensure_utc(obj.timestamp_utc)
        merged[key] = {
            "timestamp_utc": key,
            "realtime_mwh": obj.realtime_mwh,
            "load_forecast_mwh": obj.load_forecast_mwh,
            "uecm_mwh": obj.uecm_mwh,
        }

    def put(timestamp: datetime | None, **fields: Any) -> None:
        if timestamp is None:
            return
        target = merged.setdefault(
            timestamp,
            {"timestamp_utc": timestamp, "realtime_mwh": None, "load_forecast_mwh": None, "uecm_mwh": None},
        )
        for field_name, value in fields.items():
            if value is not None:
                target[field_name] = value

    for row in await _safe_fetch(errors, "consumption/realtime", source.fetch_realtime_consumption, day, day):
        put(
            extract_timestamp(row),
            realtime_mwh=first_float(row, "consumption", "realtimeConsumption", "value", "amount", "total"),
        )
    for row in await _safe_fetch(errors, "consumption/load-plan", source.fetch_load_plan, day, day):
        put(
            extract_timestamp(row),
            load_forecast_mwh=first_float(row, "lep", "loadForecast", "loadEstimationPlan", "forecast", "value", "amount"),
        )
    for row in await _safe_fetch(errors, "consumption/uecm", source.fetch_uecm, day, day):
        put(
            extract_timestamp(row),
            uecm_mwh=first_float(row, "swv", "uecm", "withdrawalQuantity", "value", "amount", "total"),
        )

    rows = [merged[key] for key in sorted(merged)]
    written = await upsert_rows(
        session,
        HourlyConsumption,
        rows,
        index_elements=["timestamp_utc"],
        update_columns=["realtime_mwh", "load_forecast_mwh", "uecm_mwh"],
    )
    return TaskResult("consumption", written, {"day": day.isoformat(), "hours": len(rows), "errors": errors})


# ---------------------------------------------------------------------------
# 4) RİTM wind generation + forecast bands
# ---------------------------------------------------------------------------
async def sync_ritm(
    session: AsyncSession,
    source: Any,
    *,
    end_utc: datetime | None = None,
    hours: int = 24,
) -> TaskResult:
    """Fetch the last ``hours`` (+ remaining today) of 10-minute RİTM data."""
    end = ensure_utc(end_utc) if end_utc is not None else utcnow()
    start = end - timedelta(hours=hours)
    start_day = to_turkey_date(start)
    end_day = to_turkey_date(end + timedelta(hours=12))
    errors: list[str] = []
    raw_rows = await _safe_fetch(
        errors, "renewables/res-generation-and-forecast", source.fetch_res_generation_forecast, start_day, end_day
    )
    rows: list[dict[str, Any]] = []
    for row in raw_rows:
        timestamp = extract_timestamp(row)
        if timestamp is None:
            continue
        rows.append(
            {
                "timestamp_utc": timestamp,
                "actual_mw": first_float(row, "actual", "actualGeneration", "actualMw", "windGeneration", "generation", "actualProduction"),
                "forecast_mw": first_float(row, "forecast", "forecastGeneration", "forecastMw", "windForecast", "forecastProduction", "tahmin"),
                "q5_mw": first_float(row, "q5", "q5Mw", "q05", "band5", "quantile5"),
                "q25_mw": first_float(row, "q25", "q25Mw", "band25", "quantile25"),
                "q75_mw": first_float(row, "q75", "q75Mw", "band75", "quantile75"),
                "q95_mw": first_float(row, "q95", "q95Mw", "band95", "quantile95"),
            }
        )
    written = await upsert_rows(
        session,
        WindRitmForecast,
        rows,
        index_elements=["timestamp_utc"],
        update_columns=["actual_mw", "forecast_mw", "q5_mw", "q25_mw", "q75_mw", "q95_mw"],
    )
    return TaskResult(
        "wind_ritm_forecast",
        written,
        {"start_utc": start.isoformat(), "end_utc": end.isoformat(), "errors": errors},
    )


# ---------------------------------------------------------------------------
# 5) Plant master (plants + organizations)
# ---------------------------------------------------------------------------
def _first_present(row: dict[str, Any], *keys: str) -> Any:
    return pick(row, *keys)


async def sync_plant_master(
    session: AsyncSession,
    source: Any,
    day: date | datetime | str,
    *,
    now: datetime | None = None,
) -> TaskResult:
    """Upsert power plants from EPİAŞ powerplant/organization listings."""
    day = to_turkey_date(day)
    now_utc = ensure_utc(now) if now is not None else utcnow()
    errors: list[str] = []

    org_rows = await _safe_fetch(errors, "generation/organization-list", source.fetch_organization_list, day, day)
    org_names: dict[str, str] = {}
    for row in org_rows:
        org_id = pick(row, "organizationId", "orgId", "id")
        org_name = pick(row, "organizationName", "organizationShortName", "name")
        if org_id is not None and org_name:
            org_names[str(org_id)] = str(org_name)

    raw_plants = await _safe_fetch(errors, "generation/powerplant-list-for-date-range", source.fetch_plant_list, day, day)
    if not raw_plants:
        return TaskResult("power_plants", 0, {"day": day.isoformat(), "errors": errors, "note": "no plant rows"})

    existing_rows = (await session.execute(select(PowerPlant))).scalars().all()
    existing_by_epias: dict[str, dict[str, Any]] = {}
    for plant in existing_rows:
        if plant.epias_plant_id:
            existing_by_epias[str(plant.epias_plant_id)] = _row_values(plant)

    provinces = (await session.execute(select(Province))).scalars().all()
    districts = (await session.execute(select(District))).scalars().all()
    province_by_norm = {normalize_key(p.name): p for p in provinces}
    district_by_province_name = {(d.province_id, normalize_key(d.name)): d for d in districts}
    district_by_name: dict[str, list[District]] = {}
    for district in districts:
        district_by_name.setdefault(normalize_key(district.name), []).append(district)

    rows: list[dict[str, Any]] = []
    skipped = 0
    seen: set[str] = set()
    for raw in raw_plants:
        epias_id_raw = pick(raw, "powerPlantId", "plantId", "ppId", "id")
        if epias_id_raw is None or str(epias_id_raw).strip() == "":
            skipped += 1
            continue
        epias_id = str(epias_id_raw).strip()
        if epias_id in seen:
            continue
        seen.add(epias_id)
        existing = existing_by_epias.get(epias_id)
        name = _first_present(raw, "powerPlantName", "plantName", "name", "uevcbName", "tesisAdi")
        if not name and existing is not None:
            name = existing.get("name")
        if not name:
            skipped += 1
            continue
        name = str(name).strip()[:255]

        fuel_raw = _first_present(raw, "fuelType", "primarySource", "source", "fuel", "primaryFuel", "resourceType", "mainSource")
        incoming_fuel = map_fuel_type(fuel_raw, default="__none__") if fuel_raw else "__none__"
        fuel_type = incoming_fuel if incoming_fuel != "__none__" else (existing.get("fuel_type") if existing else "other")
        if fuel_type not in FUEL_TYPES:
            fuel_type = "other"

        uevcb_raw = pick(raw, "uevcbId", "uevcb_id", "unitId")
        uevcb_id = str(uevcb_raw).strip() if uevcb_raw not in (None, "") else (existing.get("uevcb_id") if existing else None)
        eic_raw = pick(raw, "eic", "eicCode", "eic_code")
        eic_code = str(eic_raw).strip()[:32] if eic_raw not in (None, "") else (existing.get("eic_code") if existing else None)
        short_name_raw = pick(raw, "shortName", "short_name", "kisaAd")
        short_name = str(short_name_raw).strip()[:120] if short_name_raw not in (None, "") else (existing.get("short_name") if existing else None)
        org_name_raw = pick(raw, "organizationName", "organization", "orgName")
        org_id_raw = pick(raw, "organizationId", "orgId")
        org_name = str(org_name_raw).strip()[:255] if org_name_raw not in (None, "") else (
            org_names.get(str(org_id_raw)) if org_id_raw is not None else (existing.get("organization_name") if existing else None)
        )
        licensed_mw = first_float(raw, "licensedMw", "licensedPower", "licensedCapacity", "licensed_mwe", "kuruluGuc", "installedCapacity", "installedPower")
        operational_mw = first_float(raw, "operationalMw", "operationalPower", "operational_mwe", "isletmedekiGuc")
        if licensed_mw is None and existing is not None:
            licensed_mw = existing.get("licensed_mw")
        if operational_mw is None and existing is not None:
            operational_mw = existing.get("operational_mw")
        is_hybrid_raw = to_bool(pick(raw, "isHybrid", "hybrid", "hibrit"))
        is_hybrid = (
            is_hybrid_raw
            if is_hybrid_raw is not None
            else (existing.get("is_hybrid") if existing else ("hibrit" in name.casefold()))
        ) or ("hibrit" in name.casefold())
        is_yekdem_raw = to_bool(pick(raw, "isYekdem", "yekdem", "yekdemStatus"))
        is_yekdem = (
            is_yekdem_raw
            if is_yekdem_raw is not None
            else (existing.get("is_yekdem") if existing else False)
        )

        province_id = existing.get("province_id") if existing else None
        district_id = existing.get("district_id") if existing else None
        lat = existing.get("lat") if existing else None
        lon = existing.get("lon") if existing else None
        raw_province = pick(raw, "provinceName", "province", "city", "il")
        raw_district = pick(raw, "districtName", "district", "ilce")
        province_obj = province_by_norm.get(normalize_key(raw_province)) if raw_province else None
        district_obj: District | None = None
        if raw_district:
            district_norm = normalize_key(raw_district)
            if province_obj is not None:
                district_obj = district_by_province_name.get((province_obj.id, district_norm))
            if district_obj is None:
                candidates = district_by_name.get(district_norm, [])
                if len(candidates) == 1:
                    district_obj = candidates[0]
            if district_obj is not None and province_obj is None:
                province_obj = next((p for p in provinces if p.id == district_obj.province_id), None)
        if province_id is None and province_obj is not None:
            province_id = province_obj.id
        if district_id is None and district_obj is not None:
            district_id = district_obj.id
            if lat is None or lon is None:
                lat, lon = district_obj.lat, district_obj.lon
        raw_lat = first_float(raw, "lat", "latitude")
        raw_lon = first_float(raw, "lon", "lng", "longitude")
        if raw_lat is not None and raw_lon is not None and lat is None:
            lat, lon = raw_lat, raw_lon

        rows.append(
            {
                "epias_plant_id": epias_id,
                "uevcb_id": uevcb_id,
                "eic_code": eic_code,
                "epdk_license_no": existing.get("epdk_license_no") if existing else None,
                "name": name,
                "short_name": short_name,
                "organization_name": org_name,
                "fuel_type": fuel_type,
                "licensed_mw": licensed_mw,
                "operational_mw": operational_mw,
                "is_hybrid": bool(is_hybrid),
                "is_yekdem": bool(is_yekdem),
                "province_id": province_id,
                "district_id": district_id,
                "lat": lat,
                "lon": lon,
                "is_active": existing.get("is_active", True) if existing else True,
                "updated_at": now_utc,
            }
        )

    update_cols = [
        "uevcb_id",
        "eic_code",
        "name",
        "short_name",
        "organization_name",
        "fuel_type",
        "licensed_mw",
        "operational_mw",
        "is_hybrid",
        "is_yekdem",
        "province_id",
        "district_id",
        "lat",
        "lon",
        "is_active",
        "updated_at",
    ]
    written = await upsert_rows(
        session, PowerPlant, rows, index_elements=["epias_plant_id"], update_columns=update_cols
    )
    return TaskResult(
        "power_plants",
        written,
        {"day": day.isoformat(), "organizations": len(org_names), "skipped": skipped, "errors": errors},
    )


# ---------------------------------------------------------------------------
# 6) Plant generation + KGÜP + EAK + metrics
# ---------------------------------------------------------------------------
async def sync_plant_generation(
    session: AsyncSession,
    source: Any,
    day: date | datetime | str,
    *,
    region: str = "TR1",
) -> TaskResult:
    """Bulk real-time generation, KGÜP (dpp-bulk) and EAK (aic) → hourly_plant_generation."""
    day = to_turkey_date(day)
    errors: list[str] = []
    start_ts, end_ts = turkey_day_utc_bounds(day)

    plants = list((await session.execute(select(PowerPlant).where(PowerPlant.is_active.is_(True)))).scalars().all())
    by_pp = {str(p.epias_plant_id): p for p in plants if p.epias_plant_id}
    by_uevcb = {str(p.uevcb_id): p for p in plants if p.uevcb_id}
    plant_by_id = {p.id: p for p in plants}

    generation_map: dict[tuple[datetime, int], float] = {}
    for batch in chunked(sorted(by_pp), 500):
        raw_rows = await _safe_fetch(errors, "generation/realtime-generation-bulk", source.fetch_realtime_generation_bulk, day, batch)
        for row in raw_rows:
            timestamp = extract_timestamp(row)
            if timestamp is None:
                continue
            pp_id = pick(row, "powerPlantId", "ppId", "plantId", "powerPlantID")
            plant = by_pp.get(str(pp_id)) if pp_id is not None else None
            if plant is None:
                continue
            value = first_float(row, "generation", "total", "value", "generationMwh", "toplam", "amount", "mwh")
            if value is not None:
                generation_map[(timestamp, plant.id)] = value

    kgup_map: dict[tuple[datetime, int], float] = {}
    kgup_wind_values: list[float] = []
    for batch in chunked(sorted(by_uevcb), 500):
        raw_rows = await _safe_fetch(errors, "generation/dpp-bulk", source.fetch_kgup_bulk, day, batch, region)
        for row in raw_rows:
            timestamp = extract_timestamp(row)
            if timestamp is None:
                continue
            wind_plan = first_float(row, "ruzgar", "wind", "windPlan")
            if wind_plan is not None:
                kgup_wind_values.append(wind_plan)
            uevcb_id = pick(row, "uevcbId", "uevcb_id", "unitId")
            plant = by_uevcb.get(str(uevcb_id)) if uevcb_id is not None else None
            if plant is None:
                continue
            value = first_float(row, "toplam", "total", "kgup", "dpp", "plan", "value")
            if value is not None:
                kgup_map[(timestamp, plant.id)] = value

    aic_map: dict[tuple[datetime, int], float] = {}
    raw_aic = await _safe_fetch(errors, "generation/aic", source.fetch_aic, day, day, region)
    for row in raw_aic:
        timestamp = extract_timestamp(row)
        if timestamp is None:
            continue
        plant = None
        pp_id = pick(row, "powerPlantId", "ppId", "plantId")
        if pp_id is not None:
            plant = by_pp.get(str(pp_id))
        if plant is None:
            uevcb_id = pick(row, "uevcbId", "uevcb_id", "unitId")
            if uevcb_id is not None:
                plant = by_uevcb.get(str(uevcb_id))
        if plant is None:
            continue
        value = first_float(row, "aic", "eak", "availableCapacity", "availableInstalledCapacity", "capacity", "value")
        if value is not None:
            aic_map[(timestamp, plant.id)] = value

    existing_rows = (
        await session.execute(
            select(HourlyPlantGeneration).where(
                HourlyPlantGeneration.timestamp_utc >= start_ts, HourlyPlantGeneration.timestamp_utc < end_ts
            )
        )
    ).scalars().all()
    existing_map = {(ensure_utc(row.timestamp_utc), row.power_plant_id): row for row in existing_rows}

    keys = sorted(set(generation_map) | set(kgup_map) | set(aic_map))
    rows: list[dict[str, Any]] = []
    for timestamp, plant_id in keys:
        previous = existing_map.get((timestamp, plant_id))
        generation = generation_map.get((timestamp, plant_id), previous.generation_mwh if previous else None)
        kgup = kgup_map.get((timestamp, plant_id), previous.kgup_mwh if previous else None)
        aic = aic_map.get((timestamp, plant_id), previous.aic_mw if previous else None)
        plant = plant_by_id[plant_id]
        metrics = compute_hourly_metrics(
            generation_mwh=generation, kgup_mwh=kgup, aic_mw=aic, operational_mw=plant.operational_mw
        )
        rows.append(
            {
                "timestamp_utc": timestamp,
                "power_plant_id": plant_id,
                "generation_mwh": generation,
                "kgup_mwh": kgup,
                "aic_mw": aic,
                "capacity_factor_pct": metrics["capacity_factor_pct"],
                "aic_utilization_pct": metrics["aic_utilization_pct"],
                "kgup_deviation_mwh": metrics["kgup_deviation_mwh"],
            }
        )
    written = await upsert_rows(
        session,
        HourlyPlantGeneration,
        rows,
        index_elements=["timestamp_utc", "power_plant_id"],
        update_columns=[
            "generation_mwh",
            "kgup_mwh",
            "aic_mw",
            "capacity_factor_pct",
            "aic_utilization_pct",
            "kgup_deviation_mwh",
        ],
    )
    kgup_wind_avg = round(sum(kgup_wind_values) / len(kgup_wind_values), 2) if kgup_wind_values else None
    return TaskResult(
        "hourly_plant_generation",
        written,
        {
            "day": day.isoformat(),
            "plant_hours": len(rows),
            "plants_covered": len({plant_id for _ts, plant_id in keys}),
            "kgup_wind_avg_mw": kgup_wind_avg,
            "errors": errors,
        },
    )


# ---------------------------------------------------------------------------
# 7) PMS outages / maintenance notices
# ---------------------------------------------------------------------------
async def sync_pms_outages(
    session: AsyncSession,
    source: Any,
    day: date | datetime | str,
    *,
    now: datetime | None = None,
    region_id: str = "1",
) -> TaskResult:
    day = to_turkey_date(day)
    now_utc = ensure_utc(now) if now is not None else utcnow()
    errors: list[str] = []
    raw_rows = await _safe_fetch(errors, "markets/market-message-system", source.fetch_pms_messages, day, day, region_id)

    plants = list((await session.execute(select(PowerPlant))).scalars().all())
    by_pp = {str(p.epias_plant_id): p for p in plants if p.epias_plant_id}
    by_uevcb = {str(p.uevcb_id): p for p in plants if p.uevcb_id}
    by_name: dict[str, PowerPlant] = {}
    for plant in plants:
        for candidate in (plant.name, plant.short_name):
            if candidate:
                by_name.setdefault(normalize_key(candidate), plant)

    rows: list[dict[str, Any]] = []
    for item in raw_rows:
        message_id = pick(item, "messageId", "message_id", "id", "mmsId", "messageCode")
        organization_name = pick(item, "organizationName", "organization", "orgName")
        message_plant_name = pick(item, "powerPlantName", "uevcbName", "plantName", "unitName")
        message_pp = pick(item, "powerPlantId", "ppId")
        message_uevcb = pick(item, "uevcbId", "uevcb_id")
        message_ts = extract_timestamp(item)
        details = item.get("faultDetails")
        if not isinstance(details, list) or not details:
            details = [item]

        for index, detail in enumerate(details):
            if not isinstance(detail, dict):
                continue
            plant: PowerPlant | None = None
            for pp_candidate in (pick(detail, "powerPlantId", "ppId"), message_pp):
                if pp_candidate is not None and str(pp_candidate) in by_pp:
                    plant = by_pp[str(pp_candidate)]
                    break
            if plant is None:
                for uevcb_candidate in (pick(detail, "uevcbId", "uevcb_id"), message_uevcb):
                    if uevcb_candidate is not None and str(uevcb_candidate) in by_uevcb:
                        plant = by_uevcb[str(uevcb_candidate)]
                        break
            plant_name = pick(detail, "powerPlantName", "uevcbName", "plantName", "unitName") or message_plant_name
            if plant is None and plant_name:
                plant = by_name.get(normalize_key(plant_name))

            fault_type = pick(detail, "faultType", "fault_type", "type", "faultReason", "messageType") or pick(
                item, "faultType", "type", "messageType"
            )
            unavailable_mw = first_float(
                detail, "faultCausedPowerLoss", "unavailableMw", "unavailable_mw", "powerLoss", "lostPower", "capacityLoss", "faultPowerLoss"
            )
            if unavailable_mw is None:
                unavailable_mw = first_float(
                    item, "faultCausedPowerLoss", "unavailableMw", "unavailable_mw", "powerLoss", "lostPower"
                )
            start_utc = (
                parse_epias_datetime(pick(detail, "startDate", "start", "startTime", "beginDate"))
                or parse_epias_datetime(pick(item, "startDate", "start"))
                or message_ts
            )
            end_utc = parse_epias_datetime(pick(detail, "endDate", "end", "endTime", "finishDate")) or parse_epias_datetime(
                pick(item, "endDate", "end")
            )
            if start_utc is not None and end_utc is not None and end_utc < start_utc:
                end_utc = None
            description = pick(detail, "description", "faultDescription", "explanation", "detail") or pick(
                item, "description", "explanation"
            )
            explicit_active = to_bool(pick(detail, "isActive", "active"))
            if explicit_active is None:
                explicit_active = to_bool(pick(item, "isActive", "active"))
            is_active = explicit_active if explicit_active is not None else (end_utc is None or end_utc > now_utc)

            if message_id not in (None, ""):
                base_id = str(message_id)
                epias_message_id = base_id if len(details) == 1 else f"{base_id}-{index + 1}"
            else:
                fingerprint = f"{plant_name}|{start_utc}|{fault_type}|{index}"
                epias_message_id = "auto-" + hashlib.sha1(fingerprint.encode("utf-8")).hexdigest()[:24]

            rows.append(
                {
                    "epias_message_id": epias_message_id[:64],
                    "power_plant_id": plant.id if plant is not None else None,
                    "organization_name": str(organization_name or (plant.organization_name if plant else ""))[:255] or None,
                    "fault_type": str(fault_type)[:64] if fault_type else None,
                    "unavailable_mw": round(max(0.0, unavailable_mw), 4) if unavailable_mw is not None else None,
                    "start_utc": start_utc,
                    "end_utc": end_utc,
                    "description": str(description) if description else None,
                    "is_active": bool(is_active),
                }
            )

    written = await upsert_rows(
        session,
        PlantOutagePMS,
        rows,
        index_elements=["epias_message_id"],
        update_columns=[
            "power_plant_id",
            "organization_name",
            "fault_type",
            "unavailable_mw",
            "start_utc",
            "end_utc",
            "description",
            "is_active",
        ],
    )
    # Close notices whose end time has passed.
    await session.execute(
        update(PlantOutagePMS)
        .where(PlantOutagePMS.is_active.is_(True), PlantOutagePMS.end_utc.is_not(None), PlantOutagePMS.end_utc <= now_utc)
        .values(is_active=False)
    )
    active_loss = sum(float(r["unavailable_mw"] or 0.0) for r in rows if r["is_active"])
    return TaskResult(
        "plant_outages_pms",
        written,
        {"day": day.isoformat(), "active_loss_mw": round(active_loss, 2), "errors": errors},
    )


# ---------------------------------------------------------------------------
# 8) UEVM (finalized monthly generation incl. unlicensed)
# ---------------------------------------------------------------------------
async def sync_uevm(session: AsyncSession, source: Any, month_day: date | datetime | str) -> TaskResult:
    month_day = to_turkey_date(month_day)
    start_day, end_day = month_bounds(month_day)
    errors: list[str] = []
    raw_rows = await _safe_fetch(errors, "generation/injection-quantity", source.fetch_uevm, start_day, end_day)
    totals: dict[tuple[datetime, str], float] = {}
    skipped = 0
    for row in raw_rows:
        timestamp = extract_timestamp(row)
        if timestamp is None:
            skipped += 1
            continue
        raw_source = pick(row, "source", "primarySource", "fuelType", "resourceType", "sourceType", "kaynak", "mainSource")
        canonical = map_fuel_type(raw_source, default="__unknown__") if raw_source else "__unknown__"
        if canonical not in FUEL_TYPES:
            skipped += 1
            continue
        value = first_float(row, "injectionQuantity", "quantity", "swv", "generation", "total", "value", "toplam", "amount", "uevm")
        if value is None:
            skipped += 1
            continue
        key = (timestamp, canonical)
        totals[key] = totals.get(key, 0.0) + value
    rows = [
        {
            "timestamp_utc": timestamp,
            "source_type": source_type,
            "data_type": "uevm",
            "generation_mwh": round(value, 4),
        }
        for (timestamp, source_type), value in sorted(totals.items())
    ]
    written = await upsert_rows(
        session,
        HourlyGenerationBySource,
        rows,
        index_elements=["timestamp_utc", "source_type", "data_type"],
        update_columns=["generation_mwh"],
    )
    return TaskResult(
        "hourly_generation_uevm",
        written,
        {"month": start_day.strftime("%Y-%m"), "skipped": skipped, "errors": errors},
    )


# ---------------------------------------------------------------------------
# 9) YEKDEM unit cost (YEKBED)
# ---------------------------------------------------------------------------
async def sync_yekdem_unit_costs(
    session: AsyncSession, source: Any, start_day: date | datetime | str, end_day: date | datetime | str
) -> TaskResult:
    start_day = to_turkey_date(start_day)
    end_day = to_turkey_date(end_day)
    errors: list[str] = []
    raw_rows = await _safe_fetch(errors, "renewables/unit-cost", source.fetch_yekdem_unit_cost, start_day, end_day)
    by_period: dict[date, float] = {}
    for row in raw_rows:
        period = parse_date(pick(row, "date", "period", "startDate", "effectiveDate", "month", "donem"))
        if period is None:
            continue
        period = period.replace(day=1)
        value = first_float(row, "yekbed", "unitCost", "yekbedTryMwh", "totalCost", "cost", "value", "birimMaliyet", "yekdemUnitCost")
        if value is None:
            for key, raw_value in row.items():
                if str(key).lower() in ("date", "period", "startdate", "enddate", "effectivedate", "month"):
                    continue
                candidate = to_float(raw_value)
                if candidate is not None:
                    value = candidate
                    break
        if value is None or value < 0:
            continue
        by_period[period] = round(value, 4)
    now_utc = utcnow()
    rows = [
        {"period_date": period, "yekbed_try_mwh": value, "source": "epias", "updated_at": now_utc}
        for period, value in sorted(by_period.items())
    ]
    written = await upsert_rows(
        session,
        YekdemUnitCost,
        rows,
        index_elements=["period_date"],
        update_columns=["yekbed_try_mwh", "source", "updated_at"],
    )
    return TaskResult(
        "yekdem_unit_costs",
        written,
        {"start": start_day.isoformat(), "end": end_day.isoformat(), "errors": errors},
    )


# ---------------------------------------------------------------------------
# 10) Dams & hydrology
# ---------------------------------------------------------------------------
def _row_date_or(row: dict[str, Any], fallback: date) -> date:
    parsed = parse_date(pick(row, "date", "statDate", "period", "datetime"))
    return parsed or fallback


def _dam_name(row: dict[str, Any]) -> str | None:
    name = pick(row, "damName", "dam_name", "name", "basinName", "basin", "dam")
    return str(name).strip()[:160] if name not in (None, "") else None


async def sync_dams(session: AsyncSession, source: Any, *, stat_date: date | None = None) -> TaskResult:
    fallback_date = stat_date or to_turkey_date(utcnow())
    errors: list[str] = []
    merged: dict[tuple[date, str], dict[str, Any]] = {}

    def ensure(day: date, name: str) -> dict[str, Any]:
        key = (day, name[:160])
        if key not in merged:
            merged[key] = {
                "stat_date": key[0],
                "basin_or_dam_name": key[1],
                "active_fill_pct": None,
                "inflow_m3s": None,
                "energy_equivalent_gwh": None,
                "prev_year_fill_pct": None,
            }
        return merged[key]

    for row in await _safe_fetch(errors, "dams/active-fullness", source.fetch_dams_active_fullness):
        name = _dam_name(row)
        if not name:
            continue
        entry = ensure(_row_date_or(row, fallback_date), name)
        fill = first_float(row, "activeFullness", "activeFullnessPct", "fillRate", "fullness", "fillPercentage", "activeFillPct", "dolulukOrani", "activeFillRatio", "rate")
        prev_fill = first_float(row, "prevYearFullness", "prevYearFillRate", "prevYearFillPct", "previousYearFullness", "lastYearFullness", "prevYear")
        if fill is not None:
            entry["active_fill_pct"] = round(min(100.0, max(0.0, fill)), 2)
        if prev_fill is not None:
            entry["prev_year_fill_pct"] = round(min(100.0, max(0.0, prev_fill)), 2)

    for row in await _safe_fetch(errors, "dams/water-energy-provision", source.fetch_dams_water_energy_provision):
        name = _dam_name(row)
        if not name:
            continue
        entry = ensure(_row_date_or(row, fallback_date), name)
        energy = first_float(row, "energyEquivalent", "energyEquivalentGwh", "energyProvision", "waterEnergyProvision", "energyPotential", "energy", "value")
        if energy is not None:
            entry["energy_equivalent_gwh"] = round(max(0.0, energy), 4)

    for row in await _safe_fetch(errors, "dams/flow-rate-and-installed-power", source.fetch_dams_flow_rate):
        name = _dam_name(row)
        if not name:
            continue
        entry = ensure(_row_date_or(row, fallback_date), name)
        inflow = first_float(row, "inflow", "inflowM3s", "flowRate", "flow", "totalInflow", "waterInflow", "debi", "value")
        if inflow is not None:
            entry["inflow_m3s"] = round(max(0.0, inflow), 4)

    rows = [merged[key] for key in sorted(merged)]
    written = await upsert_rows(
        session,
        DamHydroStat,
        rows,
        index_elements=["stat_date", "basin_or_dam_name"],
        update_columns=["active_fill_pct", "inflow_m3s", "energy_equivalent_gwh", "prev_year_fill_pct"],
    )
    return TaskResult("dam_hydro_stats", written, {"stat_date": fallback_date.isoformat(), "errors": errors})


# ---------------------------------------------------------------------------
# 11) Natural gas
# ---------------------------------------------------------------------------
_GAS_COLUMNS: tuple[str, ...] = (
    "gas_date",
    "grf_try_1000sm3",
    "grf_usd_1000sm3",
    "trade_volume_sm3",
    "total_entry_sm3",
    "total_exit_sm3",
    "storage_stock_sm3",
)


async def sync_natural_gas(
    session: AsyncSession, source: Any, start_day: date | datetime | str, end_day: date | datetime | str
) -> TaskResult:
    start_day = to_turkey_date(start_day)
    end_day = to_turkey_date(end_day)
    errors: list[str] = []
    merged: dict[date, dict[str, Any]] = {}

    def ensure(day: date) -> dict[str, Any]:
        if day not in merged:
            merged[day] = {column: None for column in _GAS_COLUMNS}
            merged[day]["gas_date"] = day
        return merged[day]

    # Daily reference price (STP GRF)
    for row in await _safe_fetch(errors, "ng/daily-reference-price", source.fetch_ng_daily_reference_price, start_day, end_day):
        day = parse_date(pick(row, "date", "period", "gasDate", "statDate"))
        if day is None:
            continue
        entry = ensure(day)
        grf_try = first_float(row, "grf", "grfTry", "grfTry1000sm3", "price", "priceTry", "stpPrice", "drp", "value")
        grf_usd = first_float(row, "grfUsd", "grfUsd1000sm3", "priceUsd", "usdPrice", "priceDollar")
        if grf_try is not None:
            entry["grf_try_1000sm3"] = round(grf_try, 4)
        if grf_usd is not None:
            entry["grf_usd_1000sm3"] = round(grf_usd, 4)

    for row in await _safe_fetch(errors, "ng/sgp-price", source.fetch_ng_spot_prices, start_day, end_day):
        day = parse_date(pick(row, "date", "period", "gasDate", "statDate"))
        if day is None:
            continue
        entry = ensure(day)
        if entry["grf_try_1000sm3"] is None:
            price = first_float(row, "price", "sgpPrice", "spotPrice", "value", "grf")
            if price is not None:
                entry["grf_try_1000sm3"] = round(price, 4)
        if entry["grf_usd_1000sm3"] is None:
            price_usd = first_float(row, "priceUsd", "sgpPriceUsd", "spotPriceUsd", "grfUsd")
            if price_usd is not None:
                entry["grf_usd_1000sm3"] = round(price_usd, 4)

    async def sum_endpoint(label: str, method: Any, keys: Sequence[str], target: str) -> None:
        totals: dict[date, float] = {}
        for row in await _safe_fetch(errors, label, method, start_day, end_day):
            day = parse_date(pick(row, "date", "period", "gasDate", "statDate"))
            if day is None:
                continue
            value = first_float(row, *keys)
            if value is None:
                continue
            totals[day] = totals.get(day, 0.0) + value
        for day, total in totals.items():
            ensure(day)[target] = round(total, 4)

    await sum_endpoint(
        "ng/daily-trade-volume",
        source.fetch_ng_trade_volume,
        ("tradeVolume", "volume", "totalTradeVolume", "amount", "quantity", "value"),
        "trade_volume_sm3",
    )
    await sum_endpoint(
        "ng/realization-entry-amount",
        source.fetch_ng_entry_amount,
        ("total", "amount", "entryAmount", "totalEntry", "entry", "value", "quantity"),
        "total_entry_sm3",
    )
    await sum_endpoint(
        "ng/realization-exit-amount",
        source.fetch_ng_exit_amount,
        ("total", "amount", "exitAmount", "totalExit", "exit", "value", "quantity"),
        "total_exit_sm3",
    )
    await sum_endpoint(
        "ng/stock-amount",
        source.fetch_ng_stock_amount,
        ("stockAmount", "totalStock", "stock", "storageStock", "amount", "value", "quantity"),
        "storage_stock_sm3",
    )

    rows = [
        entry
        for entry in (merged[key] for key in sorted(merged))
        if any(entry[column] is not None for column in _GAS_COLUMNS if column != "gas_date")
    ]
    written = await upsert_rows(
        session,
        NaturalGasDaily,
        rows,
        index_elements=["gas_date"],
        update_columns=[column for column in _GAS_COLUMNS if column != "gas_date"],
    )
    return TaskResult(
        "natural_gas_daily",
        written,
        {"start": start_day.isoformat(), "end": end_day.isoformat(), "errors": errors},
    )


# ---------------------------------------------------------------------------
# 12) TCMB FX rates + PTF currency conversion
# ---------------------------------------------------------------------------
async def sync_fx_rates(
    session: AsyncSession, source: Any, start_day: date | datetime | str, end_day: date | datetime | str
) -> TaskResult:
    start_day = to_turkey_date(start_day)
    end_day = to_turkey_date(end_day)
    if getattr(source, "is_configured", True) is False:
        logger.info("TCMB EVDS yapılandırılmadı; kur güncellemesi atlanıyor.")
        return TaskResult("exchange_rates_daily", 0, {"skipped": True, "reason": "TCMB_EVDS_API_KEY yok", "errors": []})
    errors: list[str] = []
    try:
        points = await source.fetch_exchange_rates(start_day, end_day)
    except Exception as exc:  # noqa: BLE001
        message = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
        logger.warning("TCMB EVDS kurları alınamadı: %s: %s", type(exc).__name__, message)
        return TaskResult("exchange_rates_daily", 0, {"errors": [f"tcmb: {type(exc).__name__}: {message}"]})

    existing_rows = (
        await session.execute(
            select(ExchangeRateDaily).where(ExchangeRateDaily.rate_date >= start_day, ExchangeRateDaily.rate_date <= end_day)
        )
    ).scalars().all()
    existing = {row.rate_date: row for row in existing_rows}
    rows: list[dict[str, Any]] = []
    for point in points:
        if hasattr(point, "rate_date"):
            rate_date, usd, eur = point.rate_date, point.usd_try, point.eur_try
        else:  # dict fallback
            rate_date = parse_date(pick(point, "rate_date", "Tarih", "date"))
            usd = to_float(pick(point, "usd_try", "TP_DK_USD_A", "usd"))
            eur = to_float(pick(point, "eur_try", "TP_DK_EUR_A", "eur"))
        if rate_date is None or (usd is None and eur is None):
            continue
        previous = existing.get(rate_date)
        rows.append(
            {
                "rate_date": rate_date,
                "usd_try": usd if usd is not None else (previous.usd_try if previous else None),
                "eur_try": eur if eur is not None else (previous.eur_try if previous else None),
            }
        )
    written = await upsert_rows(
        session, ExchangeRateDaily, rows, index_elements=["rate_date"], update_columns=["usd_try", "eur_try"]
    )
    return TaskResult(
        "exchange_rates_daily",
        written,
        {"start": start_day.isoformat(), "end": end_day.isoformat(), "errors": errors},
    )


async def apply_fx_to_market_prices(
    session: AsyncSession, start_day: date | datetime | str, end_day: date | datetime | str
) -> TaskResult:
    """Set ``ptf_usd`` / ``ptf_eur`` = ``ptf_try / rate`` using the latest rate on/before each hour's TR date."""
    start_day = to_turkey_date(start_day)
    end_day = to_turkey_date(end_day)
    rates = list(
        (await session.execute(select(ExchangeRateDaily).where(ExchangeRateDaily.rate_date <= end_day).order_by(ExchangeRateDaily.rate_date.asc())))
        .scalars()
        .all()
    )
    if not rates:
        return TaskResult("fx_conversion", 0, {"note": "no exchange rates available"})
    rates.sort(key=lambda row: row.rate_date)

    def lookup(day: date) -> ExchangeRateDaily | None:
        chosen: ExchangeRateDaily | None = None
        for rate in rates:
            if rate.rate_date <= day:
                chosen = rate
            else:
                break
        return chosen

    start_ts, _ = turkey_day_utc_bounds(start_day)
    _, end_ts = turkey_day_utc_bounds(end_day)
    price_rows = (
        await session.execute(
            select(HourlyMarketPrice).where(
                HourlyMarketPrice.timestamp_utc >= start_ts,
                HourlyMarketPrice.timestamp_utc < end_ts,
                HourlyMarketPrice.ptf_try.is_not(None),
            )
        )
    ).scalars().all()
    updated = 0
    for row in price_rows:
        local_day = ensure_utc(row.timestamp_utc).astimezone(TURKEY_TZ).date()
        rate = lookup(local_day)
        if rate is None or row.ptf_try is None:
            continue
        if rate.usd_try and rate.usd_try > 0:
            row.ptf_usd = round(float(row.ptf_try) / float(rate.usd_try), 4)
        if rate.eur_try and rate.eur_try > 0:
            row.ptf_eur = round(float(row.ptf_try) / float(rate.eur_try), 4)
        updated += 1
    return TaskResult(
        "fx_conversion",
        updated,
        {"start": start_day.isoformat(), "end": end_day.isoformat(), "hours_updated": updated},
    )


# ---------------------------------------------------------------------------
# 13) ENTSO-E spot prices + flows
# ---------------------------------------------------------------------------
def _point_attr(point: Any, name: str) -> Any:
    return getattr(point, name) if hasattr(point, name) else point.get(name) if isinstance(point, dict) else None


async def sync_entsoe(
    session: AsyncSession, source: Any, start_day: date | datetime | str, end_day: date | datetime | str
) -> TaskResult:
    start_day = to_turkey_date(start_day)
    end_day = to_turkey_date(end_day)
    if getattr(source, "is_configured", False) is False:
        logger.info("ENTSOE_API_KEY tanımlı değil; Avrupa fiyat/akış senkronizasyonu atlanıyor.")
        return TaskResult("entsoe_spot_prices", 0, {"skipped": True, "reason": "ENTSOE_API_KEY yok", "errors": []})
    errors: list[str] = []
    prices: list[Any] = []
    flows: list[Any] = []
    try:
        prices = list(await source.fetch_day_ahead_prices(DEFAULT_PRICE_COUNTRIES, start_day, end_day) or [])
    except Exception as exc:  # noqa: BLE001
        errors.append(f"entsoe/prices: {type(exc).__name__}: {str(exc)[:160]}")
        logger.warning("ENTSO-E fiyatları alınamadı: %s", exc)
    try:
        flows = list(await source.fetch_cross_border_flows(DEFAULT_FLOW_COUNTRIES, start_day, end_day) or [])
    except Exception as exc:  # noqa: BLE001
        errors.append(f"entsoe/flows: {type(exc).__name__}: {str(exc)[:160]}")
        logger.warning("ENTSO-E akışları alınamadı: %s", exc)

    merged: dict[tuple[datetime, str], dict[str, Any]] = {}

    def entry(timestamp: datetime, country: str) -> dict[str, Any]:
        key = (ensure_utc(timestamp), str(country)[:8])
        if key not in merged:
            merged[key] = {
                "timestamp_utc": key[0],
                "country_code": key[1],
                "price_eur_mwh": None,
                "cross_border_flow_mw": None,
            }
        return merged[key]

    for point in prices:
        timestamp = _point_attr(point, "timestamp_utc")
        country = _point_attr(point, "country_code")
        price = to_float(_point_attr(point, "price_eur_mwh"))
        if timestamp is None or not country:
            continue
        if price is not None:
            entry(timestamp, country)["price_eur_mwh"] = round(price, 4)
    for point in flows:
        timestamp = _point_attr(point, "timestamp_utc")
        country = _point_attr(point, "country_code")
        flow = to_float(_point_attr(point, "flow_mw"))
        if timestamp is None or not country:
            continue
        if flow is not None:
            entry(timestamp, country)["cross_border_flow_mw"] = round(flow, 4)

    if merged:
        range_start = datetime(start_day.year, start_day.month, start_day.day, tzinfo=UTC) - timedelta(days=1)
        range_end = datetime(end_day.year, end_day.month, end_day.day, tzinfo=UTC) + timedelta(days=2)
        existing_rows = (
            await session.execute(
                select(EntsoeSpotPrice).where(
                    EntsoeSpotPrice.timestamp_utc >= range_start, EntsoeSpotPrice.timestamp_utc < range_end
                )
            )
        ).scalars().all()
        for row in existing_rows:
            key = (ensure_utc(row.timestamp_utc), row.country_code)
            if key in merged:
                if merged[key]["price_eur_mwh"] is None:
                    merged[key]["price_eur_mwh"] = row.price_eur_mwh
                if merged[key]["cross_border_flow_mw"] is None:
                    merged[key]["cross_border_flow_mw"] = row.cross_border_flow_mw

    rows = [merged[key] for key in sorted(merged)]
    written = await upsert_rows(
        session,
        EntsoeSpotPrice,
        rows,
        index_elements=["timestamp_utc", "country_code"],
        update_columns=["price_eur_mwh", "cross_border_flow_mw"],
    )
    return TaskResult(
        "entsoe_spot_prices",
        written,
        {
            "start": start_day.isoformat(),
            "end": end_day.isoformat(),
            "price_points": len(prices),
            "flow_points": len(flows),
            "errors": errors,
        },
    )


# ---------------------------------------------------------------------------
# Context, dispatch, orchestration
# ---------------------------------------------------------------------------
@dataclass
class EtlContext:
    settings: Settings
    mock: bool
    now_utc: datetime
    source: Any
    tcmb_source: Any
    entsoe_source: Any
    r2: R2Storage | None = None
    kgup_wind_avg_mw: float | None = None
    weather_provider: Any | None = None
    fcm_sender: Any | None = None


def build_context(
    *,
    mock: bool,
    now: datetime | None = None,
    reference_date: date | None = None,
    settings: Settings | None = None,
    source: Any = None,
    tcmb_source: Any = None,
    entsoe_source: Any = None,
    redis: Any = None,
    r2: R2Storage | None = None,
) -> EtlContext:
    """Create an ETL context wired to mock generators or live HTTP clients."""
    settings = settings or get_settings()
    if now is not None:
        now_utc = ensure_utc(now)
    elif reference_date is not None:
        now_utc = datetime(reference_date.year, reference_date.month, reference_date.day, 23, 59, tzinfo=TURKEY_TZ).astimezone(UTC)
    else:
        now_utc = utcnow()

    if mock:
        source = source or MockEpiasSource(now=now_utc)
        tcmb_source = tcmb_source or MockTcmbSource()
        entsoe_source = entsoe_source or MockEntsoeSource()
    else:
        if source is None:
            if redis is None:
                try:
                    redis = get_redis_client()
                except Exception:  # noqa: BLE001
                    redis = None
            source = build_epias_client(settings, redis=redis)
        tcmb_source = tcmb_source or build_tcmb_client(settings)
        entsoe_source = entsoe_source or build_entsoe_client(settings)
    if r2 is None and settings.r2_enabled:
        r2 = R2Storage(settings)
    weather_provider: Any | None = None
    if mock:
        effective_provider = resolve_weather_provider_name(settings)
        weather_provider = MockWeatherProvider(
            settings,
            now_fn=lambda: now_utc,
            provider_name=effective_provider,
        )
    return EtlContext(
        settings=settings,
        mock=mock,
        now_utc=now_utc,
        source=source,
        tcmb_source=tcmb_source,
        entsoe_source=entsoe_source,
        r2=r2,
        weather_provider=weather_provider,
        fcm_sender=NoopFcmSender() if mock else None,
    )


async def close_context(context: EtlContext) -> None:
    """Close HTTP clients owned by the context sources (best effort)."""
    for obj in (context.source, context.tcmb_source, context.entsoe_source, context.weather_provider, context.r2, context.fcm_sender):
        closer = getattr(obj, "aclose", None)
        if callable(closer):
            try:
                await closer()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Kaynak kapatılırken hata (%s): %s", type(obj).__name__, exc)


async def execute_named_task(
    session: AsyncSession, context: EtlContext, task: str, day: date
) -> list[TaskResult]:
    """Run one named ETL task for the Turkey calendar day ``day`` (no commit)."""
    src = context.source
    now = context.now_utc
    if task == "markets":
        return [await sync_market_prices(session, src, day, now=now)]
    if task == "dgp":
        return [await sync_market_prices(session, src, day, include_dam=False, include_idm=False, now=now)]
    if task == "generation":
        return [await sync_generation_by_source(session, src, day)]
    if task == "consumption":
        return [await sync_consumption(session, src, day)]
    if task == "plants":
        return [await sync_plant_master(session, src, day, now=now)]
    if task == "plant_generation":
        result = await sync_plant_generation(session, src, day)
        if result.details.get("kgup_wind_avg_mw") is not None:
            context.kgup_wind_avg_mw = float(result.details["kgup_wind_avg_mw"])
        return [result]
    if task == "pms":
        return [await sync_pms_outages(session, src, day, now=now)]
    if task == "uevm":
        return [await sync_uevm(session, src, previous_month(day))]
    if task == "renewables":
        return [await sync_yekdem_unit_costs(session, src, previous_month(day), day)]
    if task == "dams":
        return [await sync_dams(session, src, stat_date=day)]
    if task == "gas":
        return [await sync_natural_gas(session, src, day - timedelta(days=29), day)]
    if task == "fx":
        start = day - timedelta(days=29)
        return [
            await sync_fx_rates(session, context.tcmb_source, start, day),
            await apply_fx_to_market_prices(session, start, day),
        ]
    if task == "entsoe":
        return [await sync_entsoe(session, context.entsoe_source, day - timedelta(days=6), day)]
    if task == "ritm":
        return [await sync_ritm(session, src, end_utc=now)]
    if task == "weather":
        provider = context.weather_provider
        if provider is None:
            provider = build_weather_provider(context.settings)
            context.weather_provider = provider
        weather_result = await sync_weather_forecasts(session, provider)
        return [
            TaskResult(
                "weather_forecasts",
                weather_result.rows,
                {
                    "provider": weather_result.provider,
                    "scope": weather_result.scope,
                    "locations": weather_result.locations,
                    "hours": weather_result.hours,
                    "model_run_utc": weather_result.model_run_utc,
                },
            )
        ]
    if task == "snapshots":
        exporter = SnapshotExporter(context.r2)
        export_result = await exporter.export(session, as_of_utc=now, kgup_wind_mw=context.kgup_wind_avg_mw)
        return [TaskResult("snapshots", len(export_result.files), export_result.summary())]
    if task == "alerts":
        sender = context.fcm_sender
        if sender is None:
            sender = build_fcm_sender(context.settings)
            context.fcm_sender = sender
        alert_result = await evaluate_alerts(session, fcm_sender=sender, now=now, settings=context.settings)
        return [TaskResult("alerts", alert_result.triggered, alert_result.to_dict())]
    if task == "epdk_sample":
        if not (context.mock or DEFAULT_EPDK_SAMPLE_PATH.is_file()):
            return []
        report = await import_epdk_samples(session)
        return [TaskResult("epdk_sample_plants", report.matched, report.summary())]
    if task == "tariffs_sample":
        if not (context.mock or DEFAULT_TARIFF_SAMPLE_PATH.is_file()):
            return []
        loaded, written = await import_sample_tariffs(session)
        return [TaskResult("epdk_sample_tariffs", written, {"records": loaded, "written": written})]
    raise ValueError(f"Bilinmeyen ETL görevi: {task}")


async def run_full_etl(
    engine: AsyncEngine,
    context: EtlContext,
    *,
    target_dates: Sequence[date] | None = None,
) -> dict[str, Any]:
    """Run the complete Phase-1 ETL pipeline for the given Turkey calendar days."""
    today = to_turkey_date(context.now_utc)
    dates = sorted(set(target_dates)) if target_dates else [today]
    factory = async_sessionmaker(engine, expire_on_commit=False)
    results: list[dict[str, Any]] = []

    async with factory() as session:

        async def run(task: str, day: date, label: str | None = None) -> None:
            name = label or task
            try:
                task_results = await execute_named_task(session, context, task, day)
                await session.commit()
                for task_result in task_results:
                    item = task_result.to_dict()
                    item["day"] = day.isoformat()
                    item["status"] = "ok"
                    results.append(item)
            except Exception as exc:  # noqa: BLE001 - continue remaining tasks, report errors
                await session.rollback()
                logger.exception("ETL görevi başarısız: %s (%s)", task, day.isoformat())
                results.append(
                    {
                        "task": name,
                        "day": day.isoformat(),
                        "status": "error",
                        "error": f"{type(exc).__name__}: {str(exc).splitlines()[0][:240]}",
                    }
                )

        # 1) Daily series & plant master for each day
        for day in dates:
            await run("markets", day)
            await run("generation", day)
            await run("consumption", day)
            await run("plants", day)

        # 1b) Tomorrow's day-ahead PTF is published around 14:00 Istanbul time — fetch it too
        #     (DAM only; SMF/imbalance for tomorrow do not exist yet).
        tomorrow = today + timedelta(days=1)
        try:
            tomorrow_result = await sync_market_prices(
                session, context.source, tomorrow, include_idm=False, include_dgp=False, now=context.now_utc
            )
            await session.commit()
            item = tomorrow_result.to_dict()
            item["day"] = tomorrow.isoformat()
            item["status"] = "ok"
            item["task"] = "markets_tomorrow"
            results.append(item)
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            logger.exception("Ertesi gün PTF görevi başarısız (%s)", tomorrow.isoformat())
            results.append(
                {
                    "task": "markets_tomorrow",
                    "day": tomorrow.isoformat(),
                    "status": "error",
                    "error": f"{type(exc).__name__}: {str(exc).splitlines()[0][:240]}",
                }
            )

        # 2) EPDK master enrichment + tariffs (needed for operational MW → capacity factor)
        await run("epdk_sample", today, label="epdk_sample_plants")
        await run("tariffs_sample", today, label="epdk_sample_tariffs")

        # 3) Per-plant generation / KGÜP / EAK / PMS for each day
        for day in dates:
            await run("plant_generation", day)
            await run("pms", day)

        # 4) Renewable support, UEVM, hydrology, natural gas, FX, ENTSO-E, RİTM
        await run("uevm", today)
        await run("renewables", today)
        await run("dams", today)
        await run("gas", today)
        await run("fx", today)
        await run("entsoe", today)
        await run("ritm", today)
        await run("weather", today)

        # 5) Public JSON snapshots (R2 upload if enabled) + push alert evaluation
        await run("snapshots", today)
        await run("alerts", today)

    errors = [item for item in results if item.get("status") == "error"]
    return {
        "status": "ok" if not errors else "partial_failure",
        "mock": context.mock,
        "now_utc": context.now_utc.isoformat(),
        "target_dates": [day.isoformat() for day in dates],
        "task_count": len(results),
        "error_count": len(errors),
        "kgup_wind_avg_mw": context.kgup_wind_avg_mw,
        "results": results,
        "errors": errors,
    }


async def run_single_task(
    engine: AsyncEngine,
    context: EtlContext,
    task: str,
    *,
    day: date | None = None,
) -> dict[str, Any]:
    """Execute a single named task (commits on success)."""
    target_day = day or to_turkey_date(context.now_utc)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        results = await execute_named_task(session, context, task, target_day)
        await session.commit()
    return {
        "status": "ok",
        "mock": context.mock,
        "now_utc": context.now_utc.isoformat(),
        "day": target_day.isoformat(),
        "results": [item.to_dict() for item in results],
    }


# ---------------------------------------------------------------------------
# Scheduler (APScheduler, UTC+3 fixed market time)
# ---------------------------------------------------------------------------
def build_schedule_plan() -> list[dict[str, Any]]:
    """Declarative scheduler plan (also used by docs/tests)."""
    return [
        {"id": "ritm_10min", "trigger": "interval", "minutes": 10, "tasks": ["ritm"]},
        {"id": "pms_dgp_15min", "trigger": "interval", "minutes": 15, "tasks": ["pms", "dgp"]},
        {
            "id": "hourly_pipeline",
            "trigger": "cron",
            "minute": 5,
            "tasks": ["markets", "generation", "consumption", "plant_generation", "snapshots", "alerts"],
        },
        {
            "id": "weather_6h",
            "trigger": "cron",
            "hour": "0,6,12,18",
            "minute": 10,
            "tasks": ["weather"],
        },
        {
            "id": "daily_1415",
            "trigger": "cron",
            "hour": 14,
            "minute": 15,
            "tasks": ["markets", "markets_tomorrow", "gas", "dams", "fx", "entsoe", "uevm", "renewables", "snapshots", "alerts"],
        },
    ]


def create_scheduler(engine: AsyncEngine, *, mock: bool = False, settings: Settings | None = None) -> Any:
    """Create an ``AsyncIOScheduler`` wired to the Phase-1 schedule plan (not started)."""
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    scheduler = AsyncIOScheduler(timezone=TURKEY_TZ)
    runtime_settings = settings or get_settings()

    def job_runner(tasks: Sequence[str]) -> Any:
        async def _job() -> None:
            context = build_context(mock=mock, settings=runtime_settings)
            try:
                today = to_turkey_date(context.now_utc)
                for task in tasks:
                    target = today + timedelta(days=1) if task == "markets_tomorrow" else today
                    task_name = "markets" if task == "markets_tomorrow" else task
                    try:
                        summary = await run_single_task(engine, context, task_name, day=target)
                        logger.info("Zamanlanmış görev tamam: %s -> %s", task, summary["results"])
                    except Exception:  # noqa: BLE001
                        logger.exception("Zamanlanmış görev başarısız: %s", task)
            finally:
                await close_context(context)

        return _job

    plan_tasks = {
        "ritm_10min": ["ritm"],
        "pms_dgp_15min": ["pms", "dgp"],
        "hourly_pipeline": ["markets", "generation", "consumption", "plant_generation", "snapshots", "alerts"],
        "weather_6h": ["weather"],
        "daily_1415": ["markets", "markets_tomorrow", "gas", "dams", "fx", "entsoe", "uevm", "renewables", "snapshots", "alerts"],
    }
    for item in build_schedule_plan():
        kwargs: dict[str, Any] = {
            "func": job_runner(plan_tasks[item["id"]]),
            "id": item["id"],
            "replace_existing": True,
            "max_instances": 1,
            "coalesce": True,
            "misfire_grace_time": 300,
        }
        if item["trigger"] == "interval":
            scheduler.add_job(trigger="interval", minutes=item["minutes"], **kwargs)
        else:
            scheduler.add_job(trigger="cron", **({"hour": item["hour"]} if "hour" in item else {}), minute=item["minute"], **kwargs)
    return scheduler


async def _serve_scheduler(engine: AsyncEngine, *, mock: bool) -> None:
    scheduler = create_scheduler(engine, mock=mock)
    scheduler.start()
    logger.info(
        "ETL zamanlayıcı başladı (%s modu): %s",
        "mock" if mock else "canlı",
        ", ".join(job.id for job in scheduler.get_jobs()),
    )
    try:
        await asyncio.Event().wait()
    finally:
        scheduler.shutdown(wait=False)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_cli_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Tarih YYYY-MM-DD biçiminde olmalı (ör. 2026-12-15).") from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.etl.jobs",
        description="Enerji Radar TR — Faz 1 ETL işleri (EPİAŞ v2, TCMB EVDS, ENTSO-E, R2 snapshot).",
    )
    parser.add_argument("--mock", action="store_true", help="Gerçek API'ler yerine deterministik mock veri kaynaklarını kullan")
    parser.add_argument("--date", type=str, default=None, help="Referans gün (YYYY-MM-DD); varsayılan: bugün (Europe/Istanbul)")
    parser.add_argument("--task", choices=("all", *ALL_TASKS), default="all", help="Çalıştırılacak görev (varsayılan: all)")
    parser.add_argument("--days", type=int, default=None, help="all görevinde işlenecek gün sayısı (varsayılan: mock=2, canlı=1)")
    parser.add_argument("--database-url", default=None, help="DATABASE_URL geçersiz kılma")
    parser.add_argument("--schedule", action="store_true", help="APScheduler ile sürekli zamanlanmış çalışma")
    parser.add_argument("--quiet", action="store_true", help="Bilgi düzeyi logları gizle")
    return parser


def _today_in_turkey() -> date:
    return to_turkey_date(utcnow())


async def _run_cli(args: argparse.Namespace, database_url: str) -> dict[str, Any]:
    settings = get_settings()
    engine = create_engine_from_url(database_url)
    redis_client = None
    try:
        if args.schedule:
            await _serve_scheduler(engine, mock=args.mock)
            return {"status": "stopped"}

        reference = _parse_cli_date(args.date)
        if reference is not None:
            now = datetime(reference.year, reference.month, reference.day, 23, 59, tzinfo=TURKEY_TZ)
        else:
            now = None

        if not args.mock and redis_client is None:
            try:
                redis_client = get_redis_client()
            except Exception:  # noqa: BLE001
                redis_client = None

        context = build_context(mock=args.mock, now=now, settings=settings, redis=redis_client)
        try:
            if args.task == "all":
                today = to_turkey_date(context.now_utc)
                if reference is not None:
                    count = max(1, args.days or 1)
                elif args.days is not None:
                    count = max(1, args.days)
                else:
                    count = 2 if args.mock else 1
                target_dates = [today - timedelta(days=offset) for offset in range(count - 1, -1, -1)]
                return await run_full_etl(engine, context, target_dates=target_dates)
            day = reference or to_turkey_date(context.now_utc)
            return await run_single_task(engine, context, args.task, day=day)
        finally:
            await close_context(context)
    finally:
        await engine.dispose()
        if redis_client is not None:
            await close_redis_client(redis_client)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.days is not None and args.days < 1:
        parser.error("--days en az 1 olmalı")
    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    settings = get_settings()
    database_url = args.database_url or settings.database_url
    try:
        summary = asyncio.run(_run_cli(args, database_url))
    except KeyboardInterrupt:
        print("\nDurduruldu.", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001
        print(f"ETL başarısız: {type(exc).__name__}: {str(exc).splitlines()[0][:300]}", file=sys.stderr)
        return 1
    printable = {key: value for key, value in summary.items() if key != "results"}
    if "results" in summary:
        # Keep CLI output readable: task summaries only.
        printable["tasks"] = [
            {k: v for k, v in item.items() if k != "details"} | ({"errors": item["details"].get("errors")} if item.get("details", {}).get("errors") else {})
            for item in summary["results"]
        ]
    print(json.dumps(printable, ensure_ascii=False, indent=2, default=str))
    if summary.get("status") == "partial_failure" or summary.get("status") == "ok":
        return 0 if summary.get("status") == "ok" and not summary.get("error_count") else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
