"""Public JSON snapshot builders + optional Cloudflare R2 upload.

The mobile app and third-party consumers can read these static snapshots from
the R2 CDN (``dashboard.json``, ``plants_leaderboard.json``,
``ritm_latest.json``) without hitting the API. Every snapshot carries source
attributions and the independence disclaimer.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    HourlyConsumption,
    HourlyGenerationBySource,
    HourlyMarketPrice,
    HourlyPlantGeneration,
    PlantOutagePMS,
    PowerPlant,
    Province,
    WeatherForecast,
    WindRitmForecast,
)
from app.services.analytics import MarketDirectionSignal, collect_market_signal, signal_to_dict
from app.services.r2_storage import R2Storage
from app.etl.time_utils import TURKEY_TZ, ensure_utc, to_turkey_date, turkey_day_utc_bounds, utcnow

logger = logging.getLogger(__name__)

SNAPSHOT_KEYS: tuple[str, ...] = ("dashboard.json", "plants_leaderboard.json", "ritm_latest.json")

DISCLAIMER = (
    "Bu uygulama EPDK, EPİAŞ, TEİAŞ veya hiçbir kamu kurumuyla resmi bağlantılı değildir; "
    "kamuya açık kaynaklardan derlenen verileri sunan bağımsız bir analiz platformudur."
)

SOURCE_ATTRIBUTIONS: list[dict[str, str]] = [
    {
        "name": "EPİAŞ Şeffaflık Platformu",
        "url": "https://seffaflik.epias.com.tr",
        "usage": "PTF/SMF/Sistem Yönü, üretim, tüketim, RİTM, doğal gaz ve baraj verileri (EPİAŞ kaynak gösterimi).",
    },
    {
        "name": "EPDK",
        "url": "https://www.epdk.gov.tr",
        "usage": "Lisans, işletmedeki güç (MWe) ve elektrik tarife tabloları (periyodik içe aktarma).",
    },
    {
        "name": "TCMB EVDS",
        "url": "https://evds2.tcmb.gov.tr",
        "usage": "Günlük USD/TRY ve EUR/TRY kurları (PTF USD/EUR dönüşümü).",
    },
    {
        "name": "ENTSO-E Transparency Platform",
        "url": "https://transparency.entsoe.eu",
        "usage": "Yunanistan, Bulgaristan ve Almanya gün öncesi spot fiyatları ve sınır ötesi fiziksel akışlar.",
    },
    {
        "name": "TurkiyeAPI",
        "url": "https://turkiyeapi.dev",
        "usage": "81 il / 973 ilçe referans adları, plaka kodları, bölgeler ve il koordinatları.",
    },
    {
        "name": "open-admin-data/turkey-administrative-divisions (CC BY 4.0)",
        "url": "https://github.com/open-admin-data/turkey-administrative-divisions",
        "usage": "İlçe koordinatları — © 2026 jakkrapongt, CC BY 4.0; Merkez eşleştirmesi ve öncelikli bölge alanı eklenmiştir.",
    },
]


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return ensure_utc(value).isoformat()


def _price_dict(row: HourlyMarketPrice | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "timestamp_utc": _iso(row.timestamp_utc),
        "ptf_try": row.ptf_try,
        "ptf_usd": row.ptf_usd,
        "ptf_eur": row.ptf_eur,
        "smf_try": row.smf_try,
        "gip_aof_try": row.gip_aof_try,
        "system_direction": row.system_direction,
        "pos_imbalance_try": row.pos_imbalance_try,
        "neg_imbalance_try": row.neg_imbalance_try,
        "yal_mwh": row.yal_mwh,
        "yat_mwh": row.yat_mwh,
        "is_finalized": row.is_finalized,
    }


async def build_dashboard_snapshot(
    session: AsyncSession,
    *,
    as_of_utc: datetime | None = None,
    signal: MarketDirectionSignal | None = None,
    kgup_wind_mw: float | None = None,
) -> dict[str, Any]:
    """Build ``dashboard.json`` from the latest available database rows."""
    now = utcnow()
    as_of = ensure_utc(as_of_utc) if as_of_utc is not None else now

    # Only rows at or before as_of count as "current"; tomorrow's published PTF rows are future data.
    latest_price = (
        await session.execute(
            select(HourlyMarketPrice)
            .where(HourlyMarketPrice.timestamp_utc <= as_of)
            .order_by(HourlyMarketPrice.timestamp_utc.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    last_finalized = (
        await session.execute(
            select(HourlyMarketPrice)
            .where(HourlyMarketPrice.is_finalized.is_(True), HourlyMarketPrice.timestamp_utc <= as_of)
            .order_by(HourlyMarketPrice.timestamp_utc.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    last_smf_row = (
        await session.execute(
            select(HourlyMarketPrice)
            .where(HourlyMarketPrice.smf_try.is_not(None), HourlyMarketPrice.timestamp_utc <= as_of)
            .order_by(HourlyMarketPrice.timestamp_utc.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    last_direction_row = (
        await session.execute(
            select(HourlyMarketPrice)
            .where(HourlyMarketPrice.system_direction.is_not(None), HourlyMarketPrice.timestamp_utc <= as_of)
            .order_by(HourlyMarketPrice.timestamp_utc.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    today_tr = to_turkey_date(as_of)
    tomorrow = today_tr + timedelta(days=1)
    tomorrow_start, tomorrow_end = turkey_day_utc_bounds(tomorrow)
    tomorrow_row = (
        await session.execute(
            select(
                func.avg(HourlyMarketPrice.ptf_try),
                func.count(HourlyMarketPrice.ptf_try),
                func.min(HourlyMarketPrice.ptf_try),
                func.max(HourlyMarketPrice.ptf_try),
            ).where(
                HourlyMarketPrice.timestamp_utc >= tomorrow_start,
                HourlyMarketPrice.timestamp_utc < tomorrow_end,
                HourlyMarketPrice.ptf_try.is_not(None),
            )
        )
    ).one()
    tomorrow_avg, tomorrow_count, tomorrow_min, tomorrow_max = tomorrow_row
    tomorrow_ptf = {
        "date": tomorrow.isoformat(),
        "average_try": round(float(tomorrow_avg), 2) if tomorrow_avg is not None else None,
        "min_try": tomorrow_min,
        "max_try": tomorrow_max,
        "hour_count": int(tomorrow_count or 0),
    }

    # Latest real-time generation mix
    latest_mix_ts = await session.scalar(
        select(func.max(HourlyGenerationBySource.timestamp_utc)).where(
            HourlyGenerationBySource.data_type == "realtime"
        )
    )
    mix_items: list[dict[str, Any]] = []
    mix_total = 0.0
    if latest_mix_ts is not None:
        mix_rows = (
            await session.execute(
                select(HourlyGenerationBySource)
                .where(
                    HourlyGenerationBySource.timestamp_utc == latest_mix_ts,
                    HourlyGenerationBySource.data_type == "realtime",
                )
                .order_by(HourlyGenerationBySource.source_type.asc())
            )
        ).scalars().all()
        mix_total = sum(float(row.generation_mwh or 0.0) for row in mix_rows)
        for row in mix_rows:
            value = float(row.generation_mwh or 0.0)
            mix_items.append(
                {
                    "source_type": row.source_type,
                    "generation_mw": round(value, 2),
                    "share_pct": round(value / mix_total * 100.0, 2) if mix_total > 0 else None,
                }
            )
    mix_items.sort(key=lambda item: item["generation_mw"], reverse=True)

    latest_consumption = (
        await session.execute(select(HourlyConsumption).order_by(HourlyConsumption.timestamp_utc.desc()).limit(1))
    ).scalar_one_or_none()
    latest_ritm_ts = await session.scalar(select(func.max(WindRitmForecast.timestamp_utc)))
    latest_weather_run = await session.scalar(select(func.max(WeatherForecast.model_run_utc)))

    direction_signal = signal or await collect_market_signal(
        session, as_of_utc=as_of, kgup_wind_mw=kgup_wind_mw
    )

    return {
        "generated_at_utc": _iso(now),
        "as_of_utc": _iso(as_of),
        "disclaimer": DISCLAIMER,
        "currency": "TRY",
        "current_prices": _price_dict(latest_price),
        "last_finalized_prices": _price_dict(last_finalized),
        "last_smf": (
            {"timestamp_utc": _iso(last_smf_row.timestamp_utc), "smf_try": last_smf_row.smf_try}
            if last_smf_row is not None
            else None
        ),
        "system_direction": (
            {"timestamp_utc": _iso(last_direction_row.timestamp_utc), "direction": last_direction_row.system_direction}
            if last_direction_row is not None
            else None
        ),
        "tomorrow_ptf": tomorrow_ptf,
        "market_direction_signal": signal_to_dict(direction_signal),
        "generation_mix_realtime": {
            "timestamp_utc": _iso(latest_mix_ts),
            "total_mw": round(mix_total, 2),
            "data_type": "realtime",
            "label": "Gerçek Zamanlı Üretim (Lisanslı SCADA, ~1–2 saat gecikmeli)",
            "items": mix_items,
        },
        "consumption": (
            {
                "timestamp_utc": _iso(latest_consumption.timestamp_utc),
                "realtime_mwh": latest_consumption.realtime_mwh,
                "load_forecast_mwh": latest_consumption.load_forecast_mwh,
                "uecm_mwh": latest_consumption.uecm_mwh,
            }
            if latest_consumption is not None
            else None
        ),
        "freshness": {
            "prices_utc": _iso(latest_price.timestamp_utc) if latest_price else None,
            "generation_mix_utc": _iso(latest_mix_ts),
            "consumption_utc": _iso(latest_consumption.timestamp_utc) if latest_consumption else None,
            "ritm_utc": _iso(latest_ritm_ts),
            "weather_model_run_utc": _iso(latest_weather_run),
        },
        "sources": SOURCE_ATTRIBUTIONS,
    }


async def build_plants_leaderboard_snapshot(
    session: AsyncSession,
    *,
    as_of_utc: datetime | None = None,
    window_hours: int = 24,
    limit: int = 50,
    fuel_type: str | None = None,
) -> dict[str, Any]:
    """Build ``plants_leaderboard.json`` (top plants by generation in the last N hours)."""
    now = utcnow()
    as_of = ensure_utc(as_of_utc) if as_of_utc is not None else now
    window_start = as_of - timedelta(hours=window_hours)

    outage_plant_ids = set(
        (
            await session.execute(
                select(PlantOutagePMS.power_plant_id)
                .where(PlantOutagePMS.is_active.is_(True), PlantOutagePMS.power_plant_id.is_not(None))
                .distinct()
            )
        )
        .scalars()
        .all()
    )

    generation_sum = func.coalesce(func.sum(HourlyPlantGeneration.generation_mwh), 0.0)
    stmt = (
        select(
            PowerPlant.id,
            PowerPlant.name,
            PowerPlant.organization_name,
            PowerPlant.fuel_type,
            PowerPlant.operational_mw,
            Province.name.label("province_name"),
            generation_sum.label("generation_mwh"),
            func.count(HourlyPlantGeneration.timestamp_utc).label("hour_count"),
            func.avg(HourlyPlantGeneration.capacity_factor_pct).label("avg_cf"),
            func.avg(HourlyPlantGeneration.aic_utilization_pct).label("avg_util"),
        )
        .join(HourlyPlantGeneration, HourlyPlantGeneration.power_plant_id == PowerPlant.id)
        .outerjoin(Province, Province.id == PowerPlant.province_id)
        .where(
            HourlyPlantGeneration.timestamp_utc >= window_start,
            HourlyPlantGeneration.timestamp_utc <= as_of,
        )
        .group_by(
            PowerPlant.id,
            PowerPlant.name,
            PowerPlant.organization_name,
            PowerPlant.fuel_type,
            PowerPlant.operational_mw,
            Province.name,
        )
        .order_by(generation_sum.desc(), PowerPlant.id.asc())
        .limit(limit)
    )
    if fuel_type:
        stmt = stmt.where(PowerPlant.fuel_type == fuel_type)
    rows = (await session.execute(stmt)).all()

    items: list[dict[str, Any]] = []
    for rank, row in enumerate(rows, start=1):
        items.append(
            {
                "rank": rank,
                "plant_id": row.id,
                "name": row.name,
                "organization_name": row.organization_name,
                "fuel_type": row.fuel_type,
                "province": row.province_name,
                "operational_mw": row.operational_mw,
                "generation_mwh": round(float(row.generation_mwh or 0.0), 2),
                "hour_count": int(row.hour_count or 0),
                "avg_capacity_factor_pct": round(float(row.avg_cf), 2) if row.avg_cf is not None else None,
                "avg_aic_utilization_pct": round(float(row.avg_util), 2) if row.avg_util is not None else None,
                "has_active_outage": row.id in outage_plant_ids,
            }
        )

    return {
        "generated_at_utc": _iso(now),
        "as_of_utc": _iso(as_of),
        "window_hours": window_hours,
        "disclaimer": DISCLAIMER,
        "metric": "Top plants by real-time (licensed SCADA) generation; KF uses EPDK operational MW.",
        "labels": {
            "realtime": "Gerçek Zamanlı Üretim (Lisanslı SCADA, ~1–2 saat gecikmeli)",
            "uevm": "Kesinleşmiş Aylık Üretim (UEVM — lisanssız dahil)",
        },
        "items": items,
        "sources": SOURCE_ATTRIBUTIONS[:2],
    }


async def build_ritm_latest_snapshot(
    session: AsyncSession,
    *,
    as_of_utc: datetime | None = None,
    hours: int = 24,
    future_hours: int = 12,
) -> dict[str, Any]:
    """Build ``ritm_latest.json`` (10-minute wind actuals + forecast bands)."""
    now = utcnow()
    as_of = ensure_utc(as_of_utc) if as_of_utc is not None else now
    start = as_of - timedelta(hours=hours)
    end = as_of + timedelta(hours=future_hours)
    rows = (
        await session.execute(
            select(WindRitmForecast)
            .where(WindRitmForecast.timestamp_utc >= start, WindRitmForecast.timestamp_utc <= end)
            .order_by(WindRitmForecast.timestamp_utc.asc())
        )
    ).scalars().all()
    items = [
        {
            "timestamp_utc": _iso(row.timestamp_utc),
            "actual_mw": row.actual_mw,
            "forecast_mw": row.forecast_mw,
            "q5_mw": row.q5_mw,
            "q25_mw": row.q25_mw,
            "q75_mw": row.q75_mw,
            "q95_mw": row.q95_mw,
        }
        for row in rows
    ]
    last_actual = next((item for item in reversed(items) if item["actual_mw"] is not None), None)
    return {
        "generated_at_utc": _iso(now),
        "as_of_utc": _iso(as_of),
        "disclaimer": DISCLAIMER,
        "source": "RİTM RES Üretim ve Tahmin (TEİAŞ / TÜBİTAK MAM) — EPİAŞ Şeffaflık Platformu üzerinden",
        "resolution_minutes": 10,
        "latest": items[-1] if items else None,
        "last_actual": last_actual,
        "items": items,
        "sources": SOURCE_ATTRIBUTIONS[:1],
    }


@dataclass
class SnapshotExportResult:
    generated_at_utc: str
    files: dict[str, dict[str, Any]] = field(default_factory=dict)
    uploaded: list[str] = field(default_factory=list)
    upload_skipped_reason: str | None = None

    def summary(self) -> dict[str, Any]:
        """Compact summary suitable for CLI output / logs (no payload bodies)."""
        return {
            "generated_at_utc": self.generated_at_utc,
            "files": {
                key: len(json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))
                for key, payload in self.files.items()
            },
            "uploaded": list(self.uploaded),
            "upload_skipped_reason": self.upload_skipped_reason,
        }


class SnapshotExporter:
    """Builds the three public snapshots and uploads them to R2 when enabled."""

    def __init__(self, r2: R2Storage | None = None) -> None:
        self._r2 = r2

    @property
    def r2_enabled(self) -> bool:
        return bool(self._r2 is not None and self._r2.is_configured)

    async def build_all(
        self,
        session: AsyncSession,
        *,
        as_of_utc: datetime | None = None,
        kgup_wind_mw: float | None = None,
        signal: MarketDirectionSignal | None = None,
    ) -> dict[str, dict[str, Any]]:
        as_of = ensure_utc(as_of_utc) if as_of_utc is not None else utcnow()
        direction_signal = signal or await collect_market_signal(
            session, as_of_utc=as_of, kgup_wind_mw=kgup_wind_mw
        )
        return {
            "dashboard.json": await build_dashboard_snapshot(
                session, as_of_utc=as_of, signal=direction_signal
            ),
            "plants_leaderboard.json": await build_plants_leaderboard_snapshot(session, as_of_utc=as_of),
            "ritm_latest.json": await build_ritm_latest_snapshot(session, as_of_utc=as_of),
        }

    async def export(
        self,
        session: AsyncSession,
        *,
        as_of_utc: datetime | None = None,
        kgup_wind_mw: float | None = None,
        signal: MarketDirectionSignal | None = None,
    ) -> SnapshotExportResult:
        as_of = ensure_utc(as_of_utc) if as_of_utc is not None else utcnow()
        files = await self.build_all(session, as_of_utc=as_of, kgup_wind_mw=kgup_wind_mw, signal=signal)
        result = SnapshotExportResult(generated_at_utc=_iso(as_of) or "", files=files)
        if not self.r2_enabled:
            result.upload_skipped_reason = "R2_ENABLED=false veya R2 kimlik bilgileri eksik; snapshot'lar yalnızca üretildi."
            return result
        assert self._r2 is not None
        for key, payload in files.items():
            await self._r2.put_json(key, payload)
            result.uploaded.append(key)
        return result


def local_day_label(value: datetime) -> str:
    """Europe/Istanbul date label ``YYYY-MM-DD`` for a datetime (helper for logs)."""
    return ensure_utc(value).astimezone(TURKEY_TZ).date().isoformat()
