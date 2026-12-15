"""Electricity market time-series tables (prices, generation, consumption, plant output)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import FUEL_TYPES, GENERATION_DATA_TYPES, SYSTEM_DIRECTIONS, sql_in
from app.models.base import BIGINT, Base

if TYPE_CHECKING:
    from app.models.plants import PowerPlant


class HourlyMarketPrice(Base):
    """Day-ahead (PTF), intraday (GİP AOF) and balancing (SMF/DGP) price series."""

    __tablename__ = "hourly_market_prices"

    timestamp_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    ptf_try: Mapped[float | None] = mapped_column(Float, nullable=True)
    ptf_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    ptf_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    smf_try: Mapped[float | None] = mapped_column(Float, nullable=True)
    system_direction: Mapped[str | None] = mapped_column(String(16), nullable=True)
    pos_imbalance_try: Mapped[float | None] = mapped_column(Float, nullable=True)
    neg_imbalance_try: Mapped[float | None] = mapped_column(Float, nullable=True)
    gip_aof_try: Mapped[float | None] = mapped_column(Float, nullable=True)
    yal_mwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    yat_mwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_finalized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())

    __table_args__ = (
        CheckConstraint(
            f"system_direction IS NULL OR {sql_in('system_direction', SYSTEM_DIRECTIONS)}",
            name="system_direction_valid",
        ),
        Index("ix_hourly_market_prices_is_finalized", "is_finalized"),
    )


class HourlyGenerationBySource(Base):
    """Real-time (licensed SCADA) and finalized monthly (UEVM) generation by source."""

    __tablename__ = "hourly_generation_by_source"

    timestamp_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    source_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    data_type: Mapped[str] = mapped_column(String(8), primary_key=True)
    generation_mwh: Mapped[float | None] = mapped_column(Float, nullable=True)

    __table_args__ = (
        CheckConstraint(sql_in("data_type", GENERATION_DATA_TYPES), name="data_type_valid"),
        CheckConstraint(sql_in("source_type", FUEL_TYPES), name="source_type_valid"),
        Index("ix_hourly_generation_by_source_source_type_timestamp_utc", "source_type", "timestamp_utc"),
        Index("ix_hourly_generation_by_source_data_type_timestamp_utc", "data_type", "timestamp_utc"),
    )


class HourlyConsumption(Base):
    """Real-time consumption, day-ahead load forecast plan and finalized (UEÇM) consumption."""

    __tablename__ = "hourly_consumption"

    timestamp_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    realtime_mwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    load_forecast_mwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    uecm_mwh: Mapped[float | None] = mapped_column(Float, nullable=True)


class HourlyPlantGeneration(Base):
    """Per-plant hourly generation with capacity factor and EAK utilization metrics."""

    __tablename__ = "hourly_plant_generation"

    timestamp_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    power_plant_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("power_plants.id", ondelete="CASCADE"), primary_key=True
    )
    generation_mwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    kgup_mwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    aic_mw: Mapped[float | None] = mapped_column(Float, nullable=True)
    capacity_factor_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    aic_utilization_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    kgup_deviation_mwh: Mapped[float | None] = mapped_column(Float, nullable=True)

    power_plant: Mapped["PowerPlant"] = relationship(back_populates="generation_rows")

    __table_args__ = (
        CheckConstraint(
            "capacity_factor_pct IS NULL OR (capacity_factor_pct >= 0 AND capacity_factor_pct <= 105)",
            name="capacity_factor_pct_range",
        ),
        CheckConstraint(
            "aic_utilization_pct IS NULL OR aic_utilization_pct >= 0",
            name="aic_utilization_pct_non_negative",
        ),
        CheckConstraint("aic_mw IS NULL OR aic_mw >= 0", name="aic_mw_non_negative"),
        Index("ix_hourly_plant_generation_power_plant_id_timestamp_utc", "power_plant_id", "timestamp_utc"),
    )
