"""Shared helpers for API routers (time ranges, labels, formatting)."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Literal

from fastapi import HTTPException

from app.etl.time_utils import ensure_utc, parse_epias_datetime, turkey_day_utc_bounds, utcnow

PERIOD_HOURS: dict[str, int] = {"24h": 24, "7d": 168, "30d": 720}
PeriodLiteral = Literal["24h", "7d", "30d"]

REALTIME_LABEL = "Gerçek Zamanlı Üretim (Lisanslı SCADA, ~1–2 saat gecikmeli)"
UEVM_LABEL = "Kesinleşmiş Aylık Üretim (UEVM — lisanssız dahil)"
PLANT_LABELS: dict[str, str] = {
    "realtime": REALTIME_LABEL,
    "uevm": UEVM_LABEL,
    "capacity_factor": "Kapasite Faktörü (%) — payda EPDK İşletmedeki Güç (MWe)",
    "aic_utilization": "EAK Kullanım (%) — payda Emre Amade Kapasite (MW)",
    "kgup_deviation": "KGÜP Sapması (MWh) = Gerçekleşen − KGÜP",
    "licensed_mw": "Lisans Gücü (MWe)",
    "operational_mw": "İşletmedeki Güç (MWe)",
}

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes for UTC values; re-attach UTC for JSON output."""
    if value is None:
        return None
    return ensure_utc(value)


def period_hours(period: str) -> int:
    if period not in PERIOD_HOURS:
        raise HTTPException(status_code=422, detail=f"Geçersiz dönem: {period!r} (24h, 7d, 30d)")
    return PERIOD_HOURS[period]


def parse_bound(value: str | None, *, end: bool = False) -> datetime | None:
    if value is None or not value.strip():
        return None
    text = value.strip()
    if _DATE_ONLY_RE.match(text):
        try:
            day = date.fromisoformat(text)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"Geçersiz tarih: {value!r}") from exc
        start_utc, end_utc = turkey_day_utc_bounds(day)
        return end_utc if end else start_utc
    parsed = parse_epias_datetime(text)
    if parsed is None:
        raise HTTPException(status_code=422, detail=f"Geçersiz tarih/saat: {value!r} (ISO 8601 veya YYYY-MM-DD bekleniyor)")
    return parsed


def resolve_time_range(
    start: str | None,
    end: str | None,
    *,
    default_hours: int = 48,
    max_days: int = 62,
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Resolve ``[start, end)`` query params with defaults and guardrails."""
    now_utc = ensure_utc(now) if now is not None else utcnow()
    start_utc = parse_bound(start, end=False)
    end_utc = parse_bound(end, end=True)
    if start_utc is None and end_utc is None:
        end_utc = now_utc
        start_utc = now_utc - timedelta(hours=default_hours)
    elif start_utc is None:
        assert end_utc is not None
        start_utc = end_utc - timedelta(hours=default_hours)
    elif end_utc is None:
        end_utc = now_utc if start_utc <= now_utc else start_utc + timedelta(hours=24)
    assert start_utc is not None and end_utc is not None
    if end_utc <= start_utc:
        raise HTTPException(status_code=422, detail="`end` değeri `start` değerinden sonra olmalıdır.")
    if end_utc - start_utc > timedelta(days=max_days):
        raise HTTPException(status_code=422, detail=f"Tarih aralığı en fazla {max_days} gün olabilir.")
    return start_utc, end_utc


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return ensure_utc(value).isoformat()


def round_or_none(value: Any, digits: int = 2) -> float | None:
    if value is None:
        return None
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def mean(values: list[float | None]) -> float | None:
    present = [float(v) for v in values if v is not None]
    if not present:
        return None
    return sum(present) / len(present)
