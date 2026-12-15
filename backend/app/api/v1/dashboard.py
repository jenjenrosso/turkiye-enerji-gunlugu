"""Dashboard summary endpoint (Canlı Piyasa Kokpiti)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_now, get_session
from app.services.cache import cached_json
from app.services.snapshot import build_dashboard_snapshot, signal_to_dict

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

_DASHBOARD_EXAMPLE = {
    "generated_at_utc": "2026-12-15T21:00:00+00:00",
    "as_of_utc": "2026-12-15T21:00:00+00:00",
    "disclaimer": "Bu uygulama EPDK, EPİAŞ, TEİAŞ veya hiçbir kamu kurumuyla resmi bağlantılı değildir...",
    "currency": "TRY",
    "current_prices": {
        "timestamp_utc": "2026-12-15T20:00:00+00:00",
        "ptf_try": 2940.78,
        "ptf_usd": 67.01,
        "ptf_eur": 57.24,
        "smf_try": 3136.86,
        "system_direction": "deficit",
        "gip_aof_try": 2950.2,
        "pos_imbalance_try": 2848.52,
        "neg_imbalance_try": 3290.7,
        "yal_mwh": 1094.49,
        "yat_mwh": 371.39,
        "is_finalized": False,
    },
    "tomorrow_ptf": {"date": "2026-12-16", "average_try": 3120.5, "hour_count": 24},
    "market_direction_signal": {
        "signal": "surplus_risk",
        "confidence": 0.71,
        "net_pressure_mw": 700.0,
        "drivers": [{"code": "ritm_wind_deviation", "direction": "surplus", "impact_mw": 500.0}],
        "is_probabilistic": True,
    },
    "generation_mix_realtime": {"timestamp_utc": "2026-12-15T20:00:00+00:00", "total_mw": 12000.0, "items": []},
    "sources": [{"name": "EPİAŞ Şeffaflık Platformu", "url": "https://seffaflik.epias.com.tr"}],
}


@router.get(
    "/summary",
    response_model=dict[str, Any],
    summary="Canlı Piyasa Kokpiti özeti",
    description=(
        "Güncel ve yarınki PTF (TL/USD/EUR), son SMF, sistem yönü, dengesizlik fiyatları, YAL/YAT, "
        "Piyasa Yön Sinyali, anlık kaynak bazlı üretim karması, tüketim, veri tazelik damgaları ve kaynak atıfları. "
        "Yanıt 60 saniye Redis'te önbelleklenir."
    ),
    responses={200: {"content": {"application/json": {"example": _DASHBOARD_EXAMPLE}}}},
)
async def dashboard_summary(
    request: Request,
    session: AsyncSession = Depends(get_session),
    now: datetime = Depends(get_now),
) -> dict[str, Any]:
    async def produce() -> dict[str, Any]:
        snapshot = await build_dashboard_snapshot(session, as_of_utc=now)
        # Ensure the probabilistic signal is JSON friendly for the cache round-trip.
        snapshot["market_direction_signal"] = signal_to_dict_dict_safe(snapshot["market_direction_signal"])
        return snapshot

    return await cached_json(request, "api:dashboard:summary", 60, produce)


def signal_to_dict_dict_safe(value: Any) -> Any:
    return value if isinstance(value, dict) else signal_to_dict(value)
