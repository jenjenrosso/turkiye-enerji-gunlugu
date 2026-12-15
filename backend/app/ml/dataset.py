"""Training dataset extraction for empirical wind power curve models (Phase 7).

Joins ``hourly_plant_generation`` rows of wind plants with the latest
``weather_forecasts`` rows for the plant's district (or province if no
district is assigned) at the same hour. The database keeps all historical rows,
so after 6–12 months of ETL a dataset of ``(wind_100m, wind_dir, temp, aic,
time features) -> generation_mwh`` is available without extra logging.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

import numpy as np
from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.etl.time_utils import TURKEY_TZ, ensure_utc
from app.models import HourlyPlantGeneration, PowerPlant, WeatherForecast

FEATURE_NAMES: tuple[str, ...] = (
    "wind_100m_ms",
    "wind_dir_sin",
    "wind_dir_cos",
    "temp_c",
    "aic_mw",
    "hour_sin",
    "hour_cos",
    "month_sin",
    "month_cos",
)


@dataclass(frozen=True)
class TrainingRow:
    timestamp_utc: datetime
    plant_id: int
    generation_mwh: float
    wind_100m_ms: float
    wind_dir_100m_deg: float | None
    temp_c: float | None
    aic_mw: float | None
    operational_mw: float | None


def featurize_rows(rows: list[TrainingRow]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(X, y, timestamps_as_epoch_seconds)`` for a list of training rows."""
    features: list[list[float]] = []
    targets: list[float] = []
    epochs: list[float] = []
    for row in rows:
        local = ensure_utc(row.timestamp_utc).astimezone(TURKEY_TZ)
        direction = math.radians(row.wind_dir_100m_deg if row.wind_dir_100m_deg is not None else 0.0)
        hour_angle = 2.0 * math.pi * local.hour / 24.0
        month_angle = 2.0 * math.pi * (local.month - 1) / 12.0
        temp = row.temp_c if row.temp_c is not None else 15.0
        aic = row.aic_mw if row.aic_mw is not None else (row.operational_mw or 0.0)
        features.append(
            [
                float(row.wind_100m_ms),
                math.sin(direction),
                math.cos(direction),
                float(temp),
                float(aic),
                math.sin(hour_angle),
                math.cos(hour_angle),
                math.sin(month_angle),
                math.cos(month_angle),
            ]
        )
        targets.append(max(0.0, float(row.generation_mwh)))
        epochs.append(ensure_utc(row.timestamp_utc).timestamp())
    return (
        np.asarray(features, dtype=np.float64),
        np.asarray(targets, dtype=np.float64),
        np.asarray(epochs, dtype=np.float64),
    )


async def load_training_rows(
    session: AsyncSession,
    *,
    plant_ids: list[int] | None = None,
    fuel_types: tuple[str, ...] = ("wind",),
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
) -> list[TrainingRow]:
    """Load hourly plant generation joined with hub-height weather features."""
    location_type = case((PowerPlant.district_id.is_not(None), "district"), else_="province")
    location_id = func.coalesce(PowerPlant.district_id, PowerPlant.province_id)

    latest_weather = (
        select(
            WeatherForecast.location_type.label("location_type"),
            WeatherForecast.location_id.label("location_id"),
            WeatherForecast.forecast_for_utc.label("forecast_for_utc"),
            func.max(WeatherForecast.model_run_utc).label("max_run"),
        )
        .group_by(WeatherForecast.location_type, WeatherForecast.location_id, WeatherForecast.forecast_for_utc)
        .subquery("latest_weather")
    )

    stmt = (
        select(
            HourlyPlantGeneration.timestamp_utc,
            PowerPlant.id,
            HourlyPlantGeneration.generation_mwh,
            WeatherForecast.wind_100m_ms,
            WeatherForecast.wind_dir_100m_deg,
            WeatherForecast.temp_c,
            HourlyPlantGeneration.aic_mw,
            PowerPlant.operational_mw,
        )
        .join(PowerPlant, PowerPlant.id == HourlyPlantGeneration.power_plant_id)
        .join(
            latest_weather,
            and_(
                latest_weather.c.location_type == location_type,
                latest_weather.c.location_id == location_id,
                latest_weather.c.forecast_for_utc == HourlyPlantGeneration.timestamp_utc,
            ),
        )
        .join(
            WeatherForecast,
            and_(
                WeatherForecast.location_type == latest_weather.c.location_type,
                WeatherForecast.location_id == latest_weather.c.location_id,
                WeatherForecast.forecast_for_utc == latest_weather.c.forecast_for_utc,
                WeatherForecast.model_run_utc == latest_weather.c.max_run,
            ),
        )
        .where(
            PowerPlant.fuel_type.in_(list(fuel_types)),
            PowerPlant.is_active.is_(True),
            HourlyPlantGeneration.generation_mwh.is_not(None),
            WeatherForecast.wind_100m_ms.is_not(None),
        )
        .order_by(HourlyPlantGeneration.timestamp_utc.asc(), PowerPlant.id.asc())
    )
    if plant_ids:
        stmt = stmt.where(PowerPlant.id.in_(plant_ids))
    if start_utc is not None:
        stmt = stmt.where(HourlyPlantGeneration.timestamp_utc >= start_utc)
    if end_utc is not None:
        stmt = stmt.where(HourlyPlantGeneration.timestamp_utc < end_utc)

    result = await session.execute(stmt)
    rows: list[TrainingRow] = []
    for timestamp, plant_id, generation, wind, direction, temp, aic, operational in result.all():
        if generation is None or wind is None:
            continue
        rows.append(
            TrainingRow(
                timestamp_utc=ensure_utc(timestamp),
                plant_id=int(plant_id),
                generation_mwh=float(generation),
                wind_100m_ms=float(wind),
                wind_dir_100m_deg=float(direction) if direction is not None else None,
                temp_c=float(temp) if temp is not None else None,
                aic_mw=float(aic) if aic is not None else None,
                operational_mw=float(operational) if operational is not None else None,
            )
        )
    return rows


__all__ = ["FEATURE_NAMES", "TrainingRow", "featurize_rows", "load_training_rows"]
