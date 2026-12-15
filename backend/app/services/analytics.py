"""Energy engineering analytics: capacity factor, EAK utilization and market signal.

Key formulas (locked business rules)
------------------------------------
* **Kapasite Faktörü (KF)**: ``generation_mwh / operational_mw * 100`` — the
  denominator is always EPDK *İşletmedeki Güç* (``operational_mw``), never the
  licensed capacity. Values are bounded to ``[0, 105]`` % as a data-quality
  guard (overload / meter tolerance).
* **EAK Kullanım (%)**: ``generation_mwh / aic_mw * 100`` for an hourly period.
* **KGÜP Sapması**: ``generation_mwh - kgup_mwh``.
* **Piyasa Yön Sinyali**: a *probabilistic* forward-looking indicator for the
  next hours built from three drivers: RİTM wind forecast vs KGÜP wind plan,
  load-forecast bias and active unplanned PMS outage MW. It is NOT the official
  EPİAŞ SMF / system direction; those are ingested as realized data.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    HourlyConsumption,
    HourlyPlantGeneration,
    PlantOutagePMS,
    PowerPlant,
    WindRitmForecast,
)
from app.models.base import utcnow

MAX_CAPACITY_FACTOR_PCT = 105.0
DEFAULT_SIGNAL_THRESHOLD_MW = 500.0
SIGNAL_METHODOLOGY_NOTE = (
    "Olasılıksal göstergedir; resmi SMF veya Sistem Yönü değildir. "
    "Net baskı = (RİTM rüzgar tahmini − KGÜP rüzgar planı) + yük tahmini sapması − aktif plansız PMS kaybı. "
    "Pozitif değer arz fazlası, negatif değer arz açığı riskine işaret eder."
)

SignalName = Literal["deficit_risk", "surplus_risk", "balanced"]
DriverDirection = Literal["surplus", "deficit", "neutral"]


# ---------------------------------------------------------------------------
# Plant hourly metrics
# ---------------------------------------------------------------------------
def compute_capacity_factor_pct(generation_mwh: float | None, operational_mw: float | None) -> float | None:
    """Capacity factor (%) using EPDK operational capacity; bounded to [0, 105]."""
    if generation_mwh is None or operational_mw is None or operational_mw <= 0:
        return None
    raw = (float(generation_mwh) / float(operational_mw)) * 100.0
    bounded = min(MAX_CAPACITY_FACTOR_PCT, max(0.0, raw))
    return round(bounded, 4)


def compute_aic_utilization_pct(generation_mwh: float | None, aic_mw: float | None) -> float | None:
    """EAK (available installed capacity) utilization (%) for an hourly generation value."""
    if generation_mwh is None or aic_mw is None or aic_mw <= 0:
        return None
    utilization = (float(generation_mwh) / float(aic_mw)) * 100.0
    return round(max(0.0, utilization), 4)


def compute_kgup_deviation_mwh(generation_mwh: float | None, kgup_mwh: float | None) -> float | None:
    """Realized generation minus the final daily production program (KGÜP)."""
    if generation_mwh is None or kgup_mwh is None:
        return None
    return round(float(generation_mwh) - float(kgup_mwh), 4)


def compute_hourly_metrics(
    *,
    generation_mwh: float | None,
    kgup_mwh: float | None = None,
    aic_mw: float | None = None,
    operational_mw: float | None = None,
) -> dict[str, float | None]:
    """Compute all per-plant hourly derived metrics in one call."""
    return {
        "capacity_factor_pct": compute_capacity_factor_pct(generation_mwh, operational_mw),
        "aic_utilization_pct": compute_aic_utilization_pct(generation_mwh, aic_mw),
        "kgup_deviation_mwh": compute_kgup_deviation_mwh(generation_mwh, kgup_mwh),
    }


async def recompute_plant_metrics(
    session: AsyncSession,
    *,
    plant_ids: list[int] | None = None,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
) -> int:
    """Recompute derived columns on ``hourly_plant_generation`` rows.

    Joins each row with its plant's ``operational_mw`` so partially
    commissioned plants always use the operational capacity as denominator.
    Returns the number of rows updated (caller commits the transaction).
    """
    stmt = select(HourlyPlantGeneration, PowerPlant.operational_mw).join(
        PowerPlant, PowerPlant.id == HourlyPlantGeneration.power_plant_id
    )
    if plant_ids is not None:
        stmt = stmt.where(HourlyPlantGeneration.power_plant_id.in_(plant_ids))
    if start_utc is not None:
        stmt = stmt.where(HourlyPlantGeneration.timestamp_utc >= start_utc)
    if end_utc is not None:
        stmt = stmt.where(HourlyPlantGeneration.timestamp_utc < end_utc)

    result = await session.execute(stmt)
    updated = 0
    for row, operational_mw in result.all():
        row.capacity_factor_pct = compute_capacity_factor_pct(row.generation_mwh, operational_mw)
        row.aic_utilization_pct = compute_aic_utilization_pct(row.generation_mwh, row.aic_mw)
        row.kgup_deviation_mwh = compute_kgup_deviation_mwh(row.generation_mwh, row.kgup_mwh)
        updated += 1
    return updated


# ---------------------------------------------------------------------------
# Market direction signal
# ---------------------------------------------------------------------------
class SignalDriver(BaseModel):
    code: str
    label: str
    impact_mw: float
    direction: DriverDirection


class MarketDirectionSignal(BaseModel):
    signal: SignalName
    confidence: float = Field(ge=0.0, le=1.0)
    net_pressure_mw: float
    threshold_mw: float
    drivers: list[SignalDriver]
    is_probabilistic: bool = True
    methodology_note: str = SIGNAL_METHODOLOGY_NOTE
    computed_at_utc: datetime


def _driver_direction(value: float, neutral_band: float = 1.0) -> DriverDirection:
    if value > neutral_band:
        return "surplus"
    if value < -neutral_band:
        return "deficit"
    return "neutral"


def compute_market_direction_signal(
    *,
    ritm_forecast_mw: float,
    kgup_wind_mw: float | None = None,
    load_forecast_mw: float | None = None,
    load_actual_mw: float | None = None,
    active_pms_loss_mw: float = 0.0,
    threshold_mw: float = DEFAULT_SIGNAL_THRESHOLD_MW,
    computed_at_utc: datetime | None = None,
) -> MarketDirectionSignal:
    """Build the probabilistic "Piyasa Yön Sinyali" from the three drivers.

    Args:
        ritm_forecast_mw: Expected wind generation from the official RİTM forecast (MW).
        kgup_wind_mw: Wind component of the final daily production program (KGÜP, MW).
            ``None`` when no KGÜP wind breakdown is available (driver is neutral).
        load_forecast_mw / load_actual_mw: Average load forecast and realized
            consumption over the comparison window (MW). The difference is the
            load-forecast bias; omitted when either side is missing.
        active_pms_loss_mw: Sum of unavailable MW from active unplanned PMS
            outage/maintenance notices (deficit pressure).
        threshold_mw: Absolute net pressure (MW) below which the signal is ``balanced``.
    """
    if threshold_mw <= 0:
        raise ValueError("threshold_mw must be > 0")

    forecast = float(ritm_forecast_mw or 0.0)
    pms_loss = abs(float(active_pms_loss_mw or 0.0))

    # 1) RİTM wind forecast vs KGÜP wind plan
    if kgup_wind_mw is None:
        wind_deviation = 0.0
        wind_driver = SignalDriver(
            code="ritm_wind_deviation",
            label=f"KGÜP rüzgar planı verisi yok; RİTM rüzgar tahmini {forecast:.0f} MW (sapma hesaplanamadı).",
            impact_mw=0.0,
            direction="neutral",
        )
    else:
        kgup_wind = float(kgup_wind_mw)
        wind_deviation = forecast - kgup_wind
        wind_direction = _driver_direction(wind_deviation)
        if wind_direction == "surplus":
            wind_label = (
                f"RİTM rüzgar tahmini ({forecast:.0f} MW), KGÜP rüzgar planının ({kgup_wind:.0f} MW) "
                f"{abs(wind_deviation):.0f} MW üzerinde."
            )
        elif wind_direction == "deficit":
            wind_label = (
                f"RİTM rüzgar tahmini ({forecast:.0f} MW), KGÜP rüzgar planının ({kgup_wind:.0f} MW) "
                f"{abs(wind_deviation):.0f} MW altında."
            )
        else:
            wind_label = f"RİTM rüzgar tahmini ({forecast:.0f} MW) ile KGÜP rüzgar planı ({kgup_wind:.0f} MW) uyumlu."
        wind_driver = SignalDriver(
            code="ritm_wind_deviation",
            label=wind_label,
            impact_mw=round(wind_deviation, 2),
            direction=wind_direction,
        )

    # 2) Load forecast bias (forecast − realized)
    if load_forecast_mw is None or load_actual_mw is None:
        load_bias = 0.0
        load_driver = SignalDriver(
            code="load_forecast_gap",
            label="Yük tahmini karşılaştırması için yeterli veri yok.",
            impact_mw=0.0,
            direction="neutral",
        )
    else:
        load_bias = float(load_forecast_mw) - float(load_actual_mw)
        load_direction = _driver_direction(load_bias)
        if load_direction == "surplus":
            load_label = (
                f"Yük tahmini, gerçekleşen tüketimin {abs(load_bias):.0f} MW üzerinde "
                "(talebin tahminin altında kalması arz fazlası yönünde)."
            )
        elif load_direction == "deficit":
            load_label = (
                f"Yük tahmini, gerçekleşen tüketimin {abs(load_bias):.0f} MW altında "
                "(talebin tahminin üzerinde kalması arz açığı yönünde)."
            )
        else:
            load_label = "Yük tahmini ile gerçekleşen tüketim uyumlu."
        load_driver = SignalDriver(
            code="load_forecast_gap",
            label=load_label,
            impact_mw=round(load_bias, 2),
            direction=load_direction,
        )

    # 3) Active unplanned PMS outage loss (always deficit pressure)
    if pms_loss > 0.5:
        pms_driver = SignalDriver(
            code="pms_outage_loss",
            label=f"Aktif plansız PMS arıza/bakım kaybı: {pms_loss:.0f} MW (arz kısıtı).",
            impact_mw=round(-pms_loss, 2),
            direction="deficit",
        )
    else:
        pms_driver = SignalDriver(
            code="pms_outage_loss",
            label="Aktif plansız PMS arıza/bakım kaybı yok.",
            impact_mw=0.0,
            direction="neutral",
        )

    net_pressure = wind_deviation + load_bias - pms_loss

    if net_pressure >= threshold_mw:
        signal: SignalName = "surplus_risk"
    elif net_pressure <= -threshold_mw:
        signal = "deficit_risk"
    else:
        signal = "balanced"

    magnitude = abs(net_pressure)
    if signal == "balanced":
        confidence = max(0.30, 0.55 - 0.25 * (magnitude / threshold_mw))
    else:
        strength = min(1.0, (magnitude - threshold_mw) / (2.0 * threshold_mw))
        confidence = min(0.95, 0.55 + 0.40 * strength)

    return MarketDirectionSignal(
        signal=signal,
        confidence=round(confidence, 2),
        net_pressure_mw=round(net_pressure, 2),
        threshold_mw=float(threshold_mw),
        drivers=[wind_driver, load_driver, pms_driver],
        computed_at_utc=computed_at_utc or utcnow(),
    )


async def collect_market_signal(
    session: AsyncSession,
    *,
    as_of_utc: datetime | None = None,
    horizon_hours: int = 24,
    threshold_mw: float = DEFAULT_SIGNAL_THRESHOLD_MW,
    kgup_wind_mw: float | None = None,
) -> MarketDirectionSignal:
    """Gather drivers from the database and compute the market direction signal.

    * RİTM forecast: mean ``forecast_mw`` in ``[as_of, as_of + horizon)``; when
      no future rows exist, the mean of the latest available 6-hour block is used.
    * Load bias: mean load forecast − mean realized consumption over the last 24h.
    * PMS loss: sum of ``unavailable_mw`` for active notices overlapping the horizon.
    * ``kgup_wind_mw`` is supplied by the ETL job that fetched ``dpp-bulk`` (the
      wind column of KGÜP); when omitted the wind driver is neutral.
    """
    as_of = as_of_utc or utcnow()
    horizon_end = as_of + timedelta(hours=horizon_hours)

    ritm_avg = await session.scalar(
        select(func.avg(WindRitmForecast.forecast_mw)).where(
            WindRitmForecast.timestamp_utc >= as_of,
            WindRitmForecast.timestamp_utc < horizon_end,
            WindRitmForecast.forecast_mw.is_not(None),
        )
    )
    if ritm_avg is None:
        latest_ts = await session.scalar(
            select(func.max(WindRitmForecast.timestamp_utc)).where(WindRitmForecast.forecast_mw.is_not(None))
        )
        if latest_ts is not None:
            ritm_avg = await session.scalar(
                select(func.avg(WindRitmForecast.forecast_mw)).where(
                    WindRitmForecast.timestamp_utc > latest_ts - timedelta(hours=6),
                    WindRitmForecast.timestamp_utc <= latest_ts,
                    WindRitmForecast.forecast_mw.is_not(None),
                )
            )

    past_start = as_of - timedelta(hours=24)
    load_forecast_avg = await session.scalar(
        select(func.avg(HourlyConsumption.load_forecast_mwh)).where(
            HourlyConsumption.timestamp_utc >= past_start,
            HourlyConsumption.timestamp_utc <= as_of,
            HourlyConsumption.load_forecast_mwh.is_not(None),
        )
    )
    load_actual_avg = await session.scalar(
        select(func.avg(HourlyConsumption.realtime_mwh)).where(
            HourlyConsumption.timestamp_utc >= past_start,
            HourlyConsumption.timestamp_utc <= as_of,
            HourlyConsumption.realtime_mwh.is_not(None),
        )
    )

    pms_loss = await session.scalar(
        select(func.coalesce(func.sum(PlantOutagePMS.unavailable_mw), 0.0)).where(
            PlantOutagePMS.is_active.is_(True),
            or_(PlantOutagePMS.start_utc.is_(None), PlantOutagePMS.start_utc < horizon_end),
            or_(PlantOutagePMS.end_utc.is_(None), PlantOutagePMS.end_utc > as_of),
        )
    )

    return compute_market_direction_signal(
        ritm_forecast_mw=float(ritm_avg or 0.0),
        kgup_wind_mw=kgup_wind_mw,
        load_forecast_mw=float(load_forecast_avg) if load_forecast_avg is not None else None,
        load_actual_mw=float(load_actual_avg) if load_actual_avg is not None else None,
        active_pms_loss_mw=float(pms_loss or 0.0),
        threshold_mw=threshold_mw,
        computed_at_utc=as_of,
    )


def signal_to_dict(signal: MarketDirectionSignal) -> dict[str, Any]:
    """JSON-serialisable representation (for snapshots / API responses)."""
    return signal.model_dump(mode="json")
