"""Macro energy & markets tables: natural gas, dams, EPDK tariffs, ENTSO-E, FX rates."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import TARIFF_CONSUMER_GROUPS, TARIFF_TIME_TYPES, sql_in
from app.models.base import BIGINT, Base, utcnow


class NaturalGasDaily(Base):
    """EPİAŞ natural gas service: STP GRF, trade volume, entry/exit and storage stock."""

    __tablename__ = "natural_gas_daily"

    gas_date: Mapped[date] = mapped_column(Date, primary_key=True)
    grf_try_1000sm3: Mapped[float | None] = mapped_column(Float, nullable=True)
    grf_usd_1000sm3: Mapped[float | None] = mapped_column(Float, nullable=True)
    trade_volume_sm3: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_entry_sm3: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_exit_sm3: Mapped[float | None] = mapped_column(Float, nullable=True)
    storage_stock_sm3: Mapped[float | None] = mapped_column(Float, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "(grf_try_1000sm3 IS NULL OR grf_try_1000sm3 >= 0) "
            "AND (grf_usd_1000sm3 IS NULL OR grf_usd_1000sm3 >= 0) "
            "AND (trade_volume_sm3 IS NULL OR trade_volume_sm3 >= 0) "
            "AND (total_entry_sm3 IS NULL OR total_entry_sm3 >= 0) "
            "AND (total_exit_sm3 IS NULL OR total_exit_sm3 >= 0) "
            "AND (storage_stock_sm3 IS NULL OR storage_stock_sm3 >= 0)",
            name="non_negative_values",
        ),
    )


class DamHydroStat(Base):
    """Daily dam / basin filling ratios and hydrology statistics."""

    __tablename__ = "dam_hydro_stats"

    stat_date: Mapped[date] = mapped_column(Date, primary_key=True)
    basin_or_dam_name: Mapped[str] = mapped_column(String(160), primary_key=True)
    active_fill_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    inflow_m3s: Mapped[float | None] = mapped_column(Float, nullable=True)
    energy_equivalent_gwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    prev_year_fill_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "active_fill_pct IS NULL OR (active_fill_pct >= 0 AND active_fill_pct <= 100)",
            name="active_fill_pct_range",
        ),
        CheckConstraint(
            "prev_year_fill_pct IS NULL OR (prev_year_fill_pct >= 0 AND prev_year_fill_pct <= 100)",
            name="prev_year_fill_pct_range",
        ),
        CheckConstraint("inflow_m3s IS NULL OR inflow_m3s >= 0", name="inflow_non_negative"),
        Index("ix_dam_hydro_stats_basin_or_dam_name_stat_date", "basin_or_dam_name", "stat_date"),
    )


class EpdkTariff(Base):
    """EPDK regulated electricity tariff table (kuruş/kWh)."""

    __tablename__ = "epdk_tariffs"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    consumer_group: Mapped[str] = mapped_column(String(32), nullable=False)
    voltage_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    time_type: Mapped[str | None] = mapped_column(String(24), nullable=True)
    energy_kr_kwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    distribution_kr_kwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_kr_kwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "effective_from",
            "consumer_group",
            "voltage_level",
            "time_type",
            # Keep identifiers <= 63 chars (PostgreSQL NAMEDATALEN limit).
            name="uq_epdk_tariffs_effective_group_voltage_time",
        ),
        CheckConstraint(sql_in("consumer_group", TARIFF_CONSUMER_GROUPS), name="consumer_group_valid"),
        CheckConstraint(
            f"time_type IS NULL OR {sql_in('time_type', TARIFF_TIME_TYPES)}",
            name="time_type_valid",
        ),
        CheckConstraint(
            "(energy_kr_kwh IS NULL OR energy_kr_kwh >= 0) "
            "AND (distribution_kr_kwh IS NULL OR distribution_kr_kwh >= 0) "
            "AND (total_kr_kwh IS NULL OR total_kr_kwh >= 0)",
            name="non_negative_values",
        ),
        Index("ix_epdk_tariffs_effective_from_consumer_group", "effective_from", "consumer_group"),
    )


class EntsoeSpotPrice(Base):
    """ENTSO-E Transparency API hourly spot prices and cross-border flows."""

    __tablename__ = "entsoe_spot_prices"

    timestamp_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    country_code: Mapped[str] = mapped_column(String(8), primary_key=True)
    price_eur_mwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    cross_border_flow_mw: Mapped[float | None] = mapped_column(Float, nullable=True)

    __table_args__ = (
        CheckConstraint("country_code IN ('GR', 'BG', 'DE-LU', 'TR')", name="country_code_valid"),
        Index("ix_entsoe_spot_prices_country_code_timestamp_utc", "country_code", "timestamp_utc"),
    )


class ExchangeRateDaily(Base):
    """TCMB EVDS daily USD/TRY and EUR/TRY rates (TRY per unit of foreign currency)."""

    __tablename__ = "exchange_rates_daily"

    rate_date: Mapped[date] = mapped_column(Date, primary_key=True)
    usd_try: Mapped[float | None] = mapped_column(Float, nullable=True)
    eur_try: Mapped[float | None] = mapped_column(Float, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "(usd_try IS NULL OR usd_try > 0) AND (eur_try IS NULL OR eur_try > 0)",
            name="positive_rates",
        ),
    )


class YekdemUnitCost(Base):
    """YEKDEM unit cost (YEKBED, TL/MWh) published monthly by EPİAŞ."""

    __tablename__ = "yekdem_unit_costs"

    period_date: Mapped[date] = mapped_column(Date, primary_key=True)
    yekbed_try_mwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="epias", server_default=text("'epias'"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "yekbed_try_mwh IS NULL OR yekbed_try_mwh >= 0",
            name="yekbed_non_negative",
        ),
    )
