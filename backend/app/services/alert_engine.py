"""Push alert evaluation engine (Phase 3).

Scans all enabled ``user_alerts`` rules after ETL updates, decides whether a
notification should be sent, prevents duplicates per event (``alert_logs``
unique ``(alert_id, dedupe_key)``) and rate-limits repeats with a cooldown
window, then delivers Turkish notifications via FCM.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.etl.time_utils import TURKEY_TZ, ensure_utc, turkey_day_utc_bounds, to_turkey_date, utcnow
from app.models import (
    AlertLog,
    District,
    HourlyMarketPrice,
    PlantOutagePMS,
    PowerPlant,
    Province,
    User,
    UserAlert,
    WeatherForecast,
)
from app.services.fcm import FcmSender, NoopFcmSender

logger = logging.getLogger(__name__)

_OPERATORS: dict[str, Callable[[float, float], bool]] = {
    "gt": lambda value, threshold: value > threshold,
    "gte": lambda value, threshold: value >= threshold,
    "lt": lambda value, threshold: value < threshold,
    "lte": lambda value, threshold: value <= threshold,
}
OPERATOR_LABELS: dict[str, str] = {"gt": ">", "gte": "≥", "lt": "<", "lte": "≤"}
STORM_CUT_OUT_MS = 25.0


@dataclass
class AlertEvaluationResult:
    evaluated_rules: int = 0
    triggered: int = 0
    sent: int = 0
    skipped_cooldown: int = 0
    skipped_duplicate: int = 0
    skipped_no_condition: int = 0
    logged: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "evaluated_rules": self.evaluated_rules,
            "triggered": self.triggered,
            "sent": self.sent,
            "skipped_cooldown": self.skipped_cooldown,
            "skipped_duplicate": self.skipped_duplicate,
            "skipped_no_condition": self.skipped_no_condition,
            "logged": self.logged,
            "errors": list(self.errors),
        }


@dataclass
class _Candidate:
    title: str
    body: str
    data: dict[str, Any]
    dedupe_key: str


def _format_trt(value: datetime) -> str:
    return ensure_utc(value).astimezone(TURKEY_TZ).strftime("%d.%m.%Y %H:%M")


async def _latest_value(session: AsyncSession, column: Any) -> tuple[float, datetime] | None:
    row = (
        await session.execute(
            select(HourlyMarketPrice)
            .where(column.is_not(None))
            .order_by(HourlyMarketPrice.timestamp_utc.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    value = getattr(row, column.key)
    return (float(value), ensure_utc(row.timestamp_utc))


async def evaluate_alerts(
    session: AsyncSession,
    *,
    fcm_sender: FcmSender | None = None,
    now: datetime | None = None,
    cooldown_hours: int | None = None,
    settings: Settings | None = None,
) -> AlertEvaluationResult:
    """Evaluate every enabled alert rule once and deliver due notifications."""
    settings = settings or get_settings()
    sender: FcmSender = fcm_sender or NoopFcmSender()
    now_utc = ensure_utc(now) if now is not None else utcnow()
    cooldown = timedelta(hours=int(cooldown_hours or settings.alerts_cooldown_hours))
    result = AlertEvaluationResult()

    rows = (
        await session.execute(
            select(UserAlert, User)
            .join(User, User.id == UserAlert.user_id)
            .where(UserAlert.is_enabled.is_(True))
            .order_by(UserAlert.id.asc())
        )
    ).all()
    if not rows:
        return result

    today_tr = to_turkey_date(now_utc)
    tomorrow_tr = today_tr + timedelta(days=1)
    tomorrow_start, tomorrow_end = turkey_day_utc_bounds(tomorrow_tr)
    tomorrow_avg, tomorrow_count = (
        await session.execute(
            select(func.avg(HourlyMarketPrice.ptf_try), func.count(HourlyMarketPrice.ptf_try)).where(
                HourlyMarketPrice.timestamp_utc >= tomorrow_start,
                HourlyMarketPrice.timestamp_utc < tomorrow_end,
                HourlyMarketPrice.ptf_try.is_not(None),
            )
        )
    ).one()
    tomorrow_count = int(tomorrow_count or 0)

    plant_names: dict[int, str] = {
        plant_id: name
        for plant_id, name in (await session.execute(select(PowerPlant.id, PowerPlant.name))).all()
    }
    active_outages: dict[int, list[PlantOutagePMS]] = {}
    for outage in (
        await session.execute(
            select(PlantOutagePMS)
            .where(PlantOutagePMS.is_active.is_(True), PlantOutagePMS.power_plant_id.is_not(None))
            .order_by(PlantOutagePMS.start_utc.desc(), PlantOutagePMS.id.desc())
        )
    ).scalars().all():
        active_outages.setdefault(int(outage.power_plant_id), []).append(outage)

    ptf_latest = await _latest_value(session, HourlyMarketPrice.ptf_try)
    smf_latest = await _latest_value(session, HourlyMarketPrice.smf_try)
    weather_cache: dict[tuple[str, int], tuple[str, list[WeatherForecast]]] = {}

    async def load_upcoming_weather(location_type: str, location_id: int) -> tuple[str, list[WeatherForecast]]:
        key = (location_type, location_id)
        if key in weather_cache:
            return weather_cache[key]
        latest_run = await session.scalar(
            select(func.max(WeatherForecast.model_run_utc)).where(
                WeatherForecast.location_type == location_type,
                WeatherForecast.location_id == location_id,
            )
        )
        upcoming: list[WeatherForecast] = []
        name = f"{location_type} #{location_id}"
        if latest_run is not None:
            upcoming = list(
                (
                    await session.execute(
                        select(WeatherForecast)
                        .where(
                            WeatherForecast.location_type == location_type,
                            WeatherForecast.location_id == location_id,
                            WeatherForecast.model_run_utc == latest_run,
                            WeatherForecast.forecast_for_utc >= now_utc,
                            WeatherForecast.forecast_for_utc <= now_utc + timedelta(hours=48),
                        )
                        .order_by(WeatherForecast.forecast_for_utc.asc())
                    )
                )
                .scalars()
                .all()
            )
        if location_type == "province":
            found = await session.get(Province, location_id)
            if found is not None:
                name = found.name
        else:
            found = await session.get(District, location_id)
            if found is not None:
                name = found.name
        weather_cache[key] = (name, upcoming)
        return weather_cache[key]

    async def build_candidate(rule: UserAlert) -> _Candidate | None:
        alert_type = rule.alert_type

        if alert_type == "ptf_tomorrow_published":
            if tomorrow_count < 20 or tomorrow_avg is None:
                return None
            return _Candidate(
                title="Yarınki PTF Açıklandı",
                body=(
                    f"{tomorrow_tr.strftime('%d.%m.%Y')} gün öncesi piyasa PTF ortalaması "
                    f"{float(tomorrow_avg):,.2f} TL/MWh ({tomorrow_count} saat)."
                ),
                data={"type": alert_type, "route": "/markets", "date": tomorrow_tr.isoformat()},
                dedupe_key=f"ptf_tomorrow:{tomorrow_tr.isoformat()}",
            )

        if alert_type in ("ptf_threshold", "smf_threshold"):
            label = "PTF" if alert_type == "ptf_threshold" else "SMF"
            latest = ptf_latest if alert_type == "ptf_threshold" else smf_latest
            if latest is None or rule.threshold_value is None or rule.operator not in _OPERATORS:
                return None
            value, timestamp = latest
            if not _OPERATORS[rule.operator](value, float(rule.threshold_value)):
                return None
            op_label = OPERATOR_LABELS[rule.operator]
            return _Candidate(
                title=f"{label} Eşik Alarmı",
                body=(
                    f"Güncel {label} {value:,.2f} TL/MWh ({_format_trt(timestamp)}); "
                    f"tanımlı eşik {op_label} {float(rule.threshold_value):,.2f} TL/MWh."
                ),
                data={"type": alert_type, "route": "/markets", "value": round(value, 2)},
                dedupe_key=f"{alert_type}:{timestamp.isoformat()}",
            )

        if alert_type == "plant_pms_outage":
            if rule.target_id is None:
                return None
            plant_id = int(rule.target_id)
            plant_name = plant_names.get(plant_id, f"Santral #{plant_id}")
            for outage in active_outages.get(plant_id, []):
                message_id = outage.epias_message_id or f"outage-{outage.id}"
                dedupe_key = f"pms:{message_id}"
                already = (
                    await session.execute(
                        select(func.count())
                        .select_from(AlertLog)
                        .where(AlertLog.alert_id == rule.id, AlertLog.dedupe_key == dedupe_key)
                    )
                ).scalar_one()
                if already:
                    continue
                fault = outage.fault_type or "Arıza/Bakım"
                mw = f"{outage.unavailable_mw:.0f} MW" if outage.unavailable_mw is not None else "MW bilgisi yok"
                return _Candidate(
                    title="Santral Arıza/Bakım Bildirimi (PMS)",
                    body=f"{plant_name} santralinde {fault}: {mw} kapasite devre dışı.",
                    data={"type": alert_type, "route": f"/plants/{plant_id}", "plant_id": plant_id},
                    dedupe_key=dedupe_key,
                )
            return None

        if alert_type == "wind_threshold":
            if rule.target_id is None:
                return None
            target_type = rule.target_type if rule.target_type in ("province", "district") else "province"
            location_name, upcoming = await load_upcoming_weather(target_type, int(rule.target_id))
            if not upcoming:
                return None
            threshold = float(rule.threshold_value) if rule.threshold_value is not None else STORM_CUT_OUT_MS
            matching = [
                row
                for row in upcoming
                if (row.wind_100m_ms is not None and row.wind_100m_ms >= threshold)
                or row.wind_regime == "storm_cut_out"
            ]
            if not matching:
                return None
            first = matching[0]
            speed = float(first.wind_100m_ms or 0.0)
            is_storm = first.wind_regime == "storm_cut_out" or speed >= STORM_CUT_OUT_MS
            title = "Rüzgar Fırtına Uyarısı (Cut-Out)" if is_storm else "Rüzgar Eşiği Alarmı"
            return _Candidate(
                title=title,
                body=(
                    f"{location_name}: {_format_trt(first.forecast_for_utc)} için 100m rüzgar {speed:.1f} m/s "
                    f"(eşik {threshold:.1f} m/s)."
                ),
                data={
                    "type": alert_type,
                    "route": f"/wind/{target_type}/{int(rule.target_id)}",
                    "location_type": target_type,
                    "location_id": int(rule.target_id),
                },
                dedupe_key=f"wind:{first.forecast_for_utc.isoformat()}:{threshold:.1f}",
            )

        return None

    for rule, user in rows:
        result.evaluated_rules += 1
        try:
            candidate = await build_candidate(rule)
            if candidate is None:
                result.skipped_no_condition += 1
                continue

            duplicate = (
                await session.execute(
                    select(func.count())
                    .select_from(AlertLog)
                    .where(AlertLog.alert_id == rule.id, AlertLog.dedupe_key == candidate.dedupe_key[:128])
                )
            ).scalar_one()
            if duplicate:
                result.skipped_duplicate += 1
                continue

            last_log = (
                await session.execute(
                    select(AlertLog)
                    .where(AlertLog.alert_id == rule.id)
                    .order_by(AlertLog.created_at.desc(), AlertLog.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if last_log is not None and now_utc - ensure_utc(last_log.created_at) < cooldown:
                result.skipped_cooldown += 1
                continue

            delivery = await sender.send(user.fcm_token, candidate.title, candidate.body, candidate.data)
            session.add(
                AlertLog(
                    alert_id=rule.id,
                    user_id=user.id,
                    alert_type=rule.alert_type,
                    dedupe_key=candidate.dedupe_key[:128],
                    title=candidate.title[:160],
                    body=candidate.body,
                    payload_json=json.dumps(candidate.data, ensure_ascii=False),
                    sent_ok=delivery.ok,
                    error=delivery.error,
                    created_at=now_utc,
                )
            )
            rule.last_triggered_at = now_utc
            result.triggered += 1
            result.logged += 1
            if delivery.ok:
                result.sent += 1
            else:
                logger.info("Alarm tetiklendi ancak push gönderilemedi (alert_id=%s): %s", rule.id, delivery.error)
        except Exception as exc:  # noqa: BLE001 - one bad rule must not abort the evaluation
            message = f"alert {rule.id}: {type(exc).__name__}: {str(exc).splitlines()[0][:160]}"
            logger.exception("Alarm değerlendirme hatası: %s", message)
            result.errors.append(message)

    await session.flush()
    return result


__all__ = ["AlertEvaluationResult", "OPERATOR_LABELS", "evaluate_alerts"]
