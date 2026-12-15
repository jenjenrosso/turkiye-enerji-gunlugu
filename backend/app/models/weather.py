"""Wind (RİTM) forecasts and hub-height weather forecasts for provinces / districts."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import LOCATION_TYPES, WIND_REGIMES, sql_in
from app.models.base import BIGINT, Base


class WindRitmForecast(Base):
    """10-minute RİTM wind generation (actual + probabilistic forecast bands)."""

    __tablename__ = "wind_ritm_forecast"

    timestamp_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    actual_mw: Mapped[float | None] = mapped_column(Float, nullable=True)
    forecast_mw: Mapped[float | None] = mapped_column(Float, nullable=True)
    q5_mw: Mapped[float | None] = mapped_column(Float, nullable=True)
    q25_mw: Mapped[float | None] = mapped_column(Float, nullable=True)
    q75_mw: Mapped[float | None] = mapped_column(Float, nullable=True)
    q95_mw: Mapped[float | None] = mapped_column(Float, nullable=True)


class WeatherForecast(Base):
    """Hub-height wind & solar forecast records (100 m / 120 m etc.)."""

    __tablename__ = "weather_forecasts"

    forecast_for_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    location_type: Mapped[str] = mapped_column(String(16), primary_key=True)
    location_id: Mapped[int] = mapped_column(BIGINT, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    model_run_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    wind_10m_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    wind_80m_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    wind_100m_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    wind_120m_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    wind_dir_100m_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    wind_gust_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    ghi_wm2: Mapped[float | None] = mapped_column(Float, nullable=True)
    temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    wind_regime: Mapped[str | None] = mapped_column(String(24), nullable=True)

    __table_args__ = (
        CheckConstraint(sql_in("location_type", LOCATION_TYPES), name="location_type_valid"),
        CheckConstraint(
            f"wind_regime IS NULL OR {sql_in('wind_regime', WIND_REGIMES)}",
            name="wind_regime_valid",
        ),
        CheckConstraint(
            "wind_dir_100m_deg IS NULL OR (wind_dir_100m_deg >= 0 AND wind_dir_100m_deg < 360)",
            name="wind_dir_range",
        ),
        CheckConstraint(
            "wind_gust_ms IS NULL OR wind_gust_ms >= 0",
            name="wind_gust_non_negative",
        ),
        Index(
            "ix_weather_forecasts_location",
            "location_type",
            "location_id",
            "forecast_for_utc",
        ),
        Index("ix_weather_forecasts_provider_model_run", "provider", "model_run_utc"),
    )
