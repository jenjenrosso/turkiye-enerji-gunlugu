"""initial schema: geography, plants, markets, weather, macro, users

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-15 00:00:00.000000+00:00

Creates all 18 Phase-0 tables with UTC ``TIMESTAMPTZ`` columns, CHECK
constraints, composite primary keys and query indexes. DDL is portable between
PostgreSQL 16 (production) and SQLite (unit tests): ``BIGINT`` columns use the
INTEGER variant on SQLite so autoincrement keys work there as well.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")

FUEL_TYPES_SQL = "'wind', 'solar', 'hydro', 'natural_gas', 'coal', 'geothermal', 'biomass', 'oil', 'other'"
SYSTEM_DIRECTIONS_SQL = "'deficit', 'surplus', 'balanced'"
WIND_REGIMES_SQL = "'below_cut_in', 'low_moderate', 'high_productive', 'rated_peak', 'storm_cut_out'"
TARIFF_CONSUMER_GROUPS_SQL = "'residential', 'commercial', 'industrial', 'agricultural', 'street_lighting', 'other'"
TARIFF_TIME_TYPES_SQL = "'single', 'double', 'triple'"
ALERT_TYPES_SQL = (
    "'ptf_tomorrow_published', 'ptf_threshold', 'smf_threshold', "
    "'plant_pms_outage', 'wind_threshold'"
)
ALERT_OPERATORS_SQL = "'gt', 'gte', 'lt', 'lte'"


def upgrade() -> None:
    # ------------------------------------------------------------------ geography
    op.create_table(
        "provinces",
        sa.Column("id", BIGINT, autoincrement=True, nullable=False),
        sa.Column("plate_code", sa.SmallInteger(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("region", sa.String(length=40), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.Column("installed_wind_mw", sa.Float(), server_default=sa.text("0"), nullable=False),
        sa.Column("installed_solar_mw", sa.Float(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_provinces"),
        sa.UniqueConstraint("plate_code", name="uq_provinces_plate_code"),
        sa.UniqueConstraint("name", name="uq_provinces_name"),
        sa.CheckConstraint("plate_code BETWEEN 1 AND 81", name="plate_code_range"),
        sa.CheckConstraint(
            "lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180",
            name="valid_coordinates",
        ),
        sa.CheckConstraint(
            "installed_wind_mw >= 0 AND installed_solar_mw >= 0",
            name="non_negative_capacity",
        ),
    )
    op.create_index("ix_provinces_region", "provinces", ["region"], unique=False)

    op.create_table(
        "districts",
        sa.Column("id", BIGINT, autoincrement=True, nullable=False),
        sa.Column("province_id", BIGINT, nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.Column("is_priority_energy_zone", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_districts"),
        sa.ForeignKeyConstraint(
            ["province_id"],
            ["provinces.id"],
            name="fk_districts_province_id_provinces",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("province_id", "name", name="uq_districts_province_id_name"),
        sa.CheckConstraint(
            "lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180",
            name="valid_coordinates",
        ),
    )
    op.create_index("ix_districts_province_id", "districts", ["province_id"], unique=False)
    op.create_index(
        "ix_districts_is_priority_energy_zone",
        "districts",
        ["is_priority_energy_zone"],
        unique=False,
        postgresql_where=sa.text("is_priority_energy_zone = true"),
        sqlite_where=sa.text("is_priority_energy_zone = 1"),
    )

    # --------------------------------------------------------------- plants
    op.create_table(
        "power_plants",
        sa.Column("id", BIGINT, autoincrement=True, nullable=False),
        sa.Column("epias_plant_id", sa.String(length=64), nullable=True),
        sa.Column("eic_code", sa.String(length=32), nullable=True),
        sa.Column("epdk_license_no", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("short_name", sa.String(length=120), nullable=True),
        sa.Column("organization_name", sa.String(length=255), nullable=True),
        sa.Column("fuel_type", sa.String(length=32), nullable=False),
        sa.Column("licensed_mw", sa.Float(), nullable=True),
        sa.Column("operational_mw", sa.Float(), nullable=True),
        sa.Column("is_hybrid", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_yekdem", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("province_id", BIGINT, nullable=True),
        sa.Column("district_id", BIGINT, nullable=True),
        sa.Column("lat", sa.Float(), nullable=True),
        sa.Column("lon", sa.Float(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_power_plants"),
        sa.ForeignKeyConstraint(
            ["province_id"],
            ["provinces.id"],
            name="fk_power_plants_province_id_provinces",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["district_id"],
            ["districts.id"],
            name="fk_power_plants_district_id_districts",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("epias_plant_id", name="uq_power_plants_epias_plant_id"),
        sa.CheckConstraint(
            f"fuel_type IN ({FUEL_TYPES_SQL})",
            name="fuel_type_valid",
        ),
        sa.CheckConstraint(
            "(licensed_mw IS NULL OR licensed_mw >= 0) AND (operational_mw IS NULL OR operational_mw >= 0)",
            name="non_negative_capacity",
        ),
        sa.CheckConstraint(
            "lat IS NULL OR (lat BETWEEN -90 AND 90 AND (lon IS NULL OR lon BETWEEN -180 AND 180))",
            name="valid_coordinates",
        ),
    )
    op.create_index("ix_power_plants_eic_code", "power_plants", ["eic_code"], unique=False)
    op.create_index("ix_power_plants_fuel_type", "power_plants", ["fuel_type"], unique=False)
    op.create_index("ix_power_plants_province_id", "power_plants", ["province_id"], unique=False)
    op.create_index("ix_power_plants_district_id", "power_plants", ["district_id"], unique=False)
    op.create_index(
        "ix_power_plants_organization_name",
        "power_plants",
        ["organization_name"],
        unique=False,
    )
    op.create_index("ix_power_plants_is_yekdem", "power_plants", ["is_yekdem"], unique=False)
    op.create_index("ix_power_plants_is_active", "power_plants", ["is_active"], unique=False)
    op.create_index("ix_power_plants_name", "power_plants", ["name"], unique=False)

    op.create_table(
        "plant_outages_pms",
        sa.Column("id", BIGINT, autoincrement=True, nullable=False),
        sa.Column("epias_message_id", sa.String(length=64), nullable=True),
        sa.Column("power_plant_id", BIGINT, nullable=True),
        sa.Column("organization_name", sa.String(length=255), nullable=True),
        sa.Column("fault_type", sa.String(length=64), nullable=True),
        sa.Column("unavailable_mw", sa.Float(), nullable=True),
        sa.Column("start_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_plant_outages_pms"),
        sa.ForeignKeyConstraint(
            ["power_plant_id"],
            ["power_plants.id"],
            name="fk_plant_outages_pms_power_plant_id_power_plants",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("epias_message_id", name="uq_plant_outages_pms_epias_message_id"),
        sa.CheckConstraint(
            "unavailable_mw IS NULL OR unavailable_mw >= 0",
            name="unavailable_mw_non_negative",
        ),
        sa.CheckConstraint(
            "start_utc IS NULL OR end_utc IS NULL OR end_utc >= start_utc",
            name="valid_outage_window",
        ),
    )
    op.create_index(
        "ix_plant_outages_pms_power_plant_id_is_active",
        "plant_outages_pms",
        ["power_plant_id", "is_active"],
        unique=False,
    )
    op.create_index(
        "ix_plant_outages_pms_is_active_start_utc",
        "plant_outages_pms",
        ["is_active", "start_utc"],
        unique=False,
    )
    op.create_index(
        "ix_plant_outages_pms_organization_name",
        "plant_outages_pms",
        ["organization_name"],
        unique=False,
    )

    # ------------------------------------------------------------------ markets
    op.create_table(
        "hourly_market_prices",
        sa.Column("timestamp_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ptf_try", sa.Float(), nullable=True),
        sa.Column("ptf_usd", sa.Float(), nullable=True),
        sa.Column("ptf_eur", sa.Float(), nullable=True),
        sa.Column("smf_try", sa.Float(), nullable=True),
        sa.Column("system_direction", sa.String(length=16), nullable=True),
        sa.Column("pos_imbalance_try", sa.Float(), nullable=True),
        sa.Column("neg_imbalance_try", sa.Float(), nullable=True),
        sa.Column("gip_aof_try", sa.Float(), nullable=True),
        sa.Column("yal_mwh", sa.Float(), nullable=True),
        sa.Column("yat_mwh", sa.Float(), nullable=True),
        sa.Column("is_finalized", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.PrimaryKeyConstraint("timestamp_utc", name="pk_hourly_market_prices"),
        sa.CheckConstraint(
            f"system_direction IS NULL OR system_direction IN ({SYSTEM_DIRECTIONS_SQL})",
            name="system_direction_valid",
        ),
    )
    op.create_index(
        "ix_hourly_market_prices_is_finalized",
        "hourly_market_prices",
        ["is_finalized"],
        unique=False,
    )

    op.create_table(
        "hourly_generation_by_source",
        sa.Column("timestamp_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("data_type", sa.String(length=8), nullable=False),
        sa.Column("generation_mwh", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("timestamp_utc", "source_type", "data_type", name="pk_hourly_generation_by_source"),
        sa.CheckConstraint(
            "data_type IN ('realtime', 'uevm')",
            name="data_type_valid",
        ),
        sa.CheckConstraint(
            f"source_type IN ({FUEL_TYPES_SQL})",
            name="source_type_valid",
        ),
    )
    op.create_index(
        "ix_hourly_generation_by_source_source_type_timestamp_utc",
        "hourly_generation_by_source",
        ["source_type", "timestamp_utc"],
        unique=False,
    )
    op.create_index(
        "ix_hourly_generation_by_source_data_type_timestamp_utc",
        "hourly_generation_by_source",
        ["data_type", "timestamp_utc"],
        unique=False,
    )

    op.create_table(
        "hourly_consumption",
        sa.Column("timestamp_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("realtime_mwh", sa.Float(), nullable=True),
        sa.Column("load_forecast_mwh", sa.Float(), nullable=True),
        sa.Column("uecm_mwh", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("timestamp_utc", name="pk_hourly_consumption"),
    )

    op.create_table(
        "hourly_plant_generation",
        sa.Column("timestamp_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("power_plant_id", BIGINT, nullable=False),
        sa.Column("generation_mwh", sa.Float(), nullable=True),
        sa.Column("kgup_mwh", sa.Float(), nullable=True),
        sa.Column("aic_mw", sa.Float(), nullable=True),
        sa.Column("capacity_factor_pct", sa.Float(), nullable=True),
        sa.Column("aic_utilization_pct", sa.Float(), nullable=True),
        sa.Column("kgup_deviation_mwh", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("timestamp_utc", "power_plant_id", name="pk_hourly_plant_generation"),
        sa.ForeignKeyConstraint(
            ["power_plant_id"],
            ["power_plants.id"],
            name="fk_hourly_plant_generation_power_plant_id_power_plants",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "capacity_factor_pct IS NULL OR (capacity_factor_pct >= 0 AND capacity_factor_pct <= 105)",
            name="capacity_factor_pct_range",
        ),
        sa.CheckConstraint(
            "aic_utilization_pct IS NULL OR aic_utilization_pct >= 0",
            name="aic_utilization_pct_non_negative",
        ),
        sa.CheckConstraint(
            "aic_mw IS NULL OR aic_mw >= 0",
            name="aic_mw_non_negative",
        ),
    )
    op.create_index(
        "ix_hourly_plant_generation_power_plant_id_timestamp_utc",
        "hourly_plant_generation",
        ["power_plant_id", "timestamp_utc"],
        unique=False,
    )

    # ------------------------------------------------------------------ weather
    op.create_table(
        "wind_ritm_forecast",
        sa.Column("timestamp_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actual_mw", sa.Float(), nullable=True),
        sa.Column("forecast_mw", sa.Float(), nullable=True),
        sa.Column("q5_mw", sa.Float(), nullable=True),
        sa.Column("q25_mw", sa.Float(), nullable=True),
        sa.Column("q75_mw", sa.Float(), nullable=True),
        sa.Column("q95_mw", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("timestamp_utc", name="pk_wind_ritm_forecast"),
    )

    op.create_table(
        "weather_forecasts",
        sa.Column("forecast_for_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("location_type", sa.String(length=16), nullable=False),
        sa.Column("location_id", BIGINT, nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model_run_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("wind_10m_ms", sa.Float(), nullable=True),
        sa.Column("wind_80m_ms", sa.Float(), nullable=True),
        sa.Column("wind_100m_ms", sa.Float(), nullable=True),
        sa.Column("wind_120m_ms", sa.Float(), nullable=True),
        sa.Column("wind_dir_100m_deg", sa.Float(), nullable=True),
        sa.Column("wind_gust_ms", sa.Float(), nullable=True),
        sa.Column("ghi_wm2", sa.Float(), nullable=True),
        sa.Column("temp_c", sa.Float(), nullable=True),
        sa.Column("wind_regime", sa.String(length=24), nullable=True),
        sa.PrimaryKeyConstraint(
            "forecast_for_utc",
            "location_type",
            "location_id",
            "provider",
            "model_run_utc",
            name="pk_weather_forecasts",
        ),
        sa.CheckConstraint(
            "location_type IN ('province', 'district')",
            name="location_type_valid",
        ),
        sa.CheckConstraint(
            f"wind_regime IS NULL OR wind_regime IN ({WIND_REGIMES_SQL})",
            name="wind_regime_valid",
        ),
        sa.CheckConstraint(
            "wind_dir_100m_deg IS NULL OR (wind_dir_100m_deg >= 0 AND wind_dir_100m_deg < 360)",
            name="wind_dir_range",
        ),
        sa.CheckConstraint(
            "wind_gust_ms IS NULL OR wind_gust_ms >= 0",
            name="wind_gust_non_negative",
        ),
    )
    op.create_index(
        "ix_weather_forecasts_location",
        "weather_forecasts",
        ["location_type", "location_id", "forecast_for_utc"],
        unique=False,
    )
    op.create_index(
        "ix_weather_forecasts_provider_model_run",
        "weather_forecasts",
        ["provider", "model_run_utc"],
        unique=False,
    )

    # -------------------------------------------------------------------- macro
    op.create_table(
        "natural_gas_daily",
        sa.Column("gas_date", sa.Date(), nullable=False),
        sa.Column("grf_try_1000sm3", sa.Float(), nullable=True),
        sa.Column("grf_usd_1000sm3", sa.Float(), nullable=True),
        sa.Column("trade_volume_sm3", sa.Float(), nullable=True),
        sa.Column("total_entry_sm3", sa.Float(), nullable=True),
        sa.Column("total_exit_sm3", sa.Float(), nullable=True),
        sa.Column("storage_stock_sm3", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("gas_date", name="pk_natural_gas_daily"),
        sa.CheckConstraint(
            "(grf_try_1000sm3 IS NULL OR grf_try_1000sm3 >= 0) "
            "AND (grf_usd_1000sm3 IS NULL OR grf_usd_1000sm3 >= 0) "
            "AND (trade_volume_sm3 IS NULL OR trade_volume_sm3 >= 0) "
            "AND (total_entry_sm3 IS NULL OR total_entry_sm3 >= 0) "
            "AND (total_exit_sm3 IS NULL OR total_exit_sm3 >= 0) "
            "AND (storage_stock_sm3 IS NULL OR storage_stock_sm3 >= 0)",
            name="non_negative_values",
        ),
    )

    op.create_table(
        "dam_hydro_stats",
        sa.Column("stat_date", sa.Date(), nullable=False),
        sa.Column("basin_or_dam_name", sa.String(length=160), nullable=False),
        sa.Column("active_fill_pct", sa.Float(), nullable=True),
        sa.Column("inflow_m3s", sa.Float(), nullable=True),
        sa.Column("energy_equivalent_gwh", sa.Float(), nullable=True),
        sa.Column("prev_year_fill_pct", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("stat_date", "basin_or_dam_name", name="pk_dam_hydro_stats"),
        sa.CheckConstraint(
            "active_fill_pct IS NULL OR (active_fill_pct >= 0 AND active_fill_pct <= 100)",
            name="active_fill_pct_range",
        ),
        sa.CheckConstraint(
            "prev_year_fill_pct IS NULL OR (prev_year_fill_pct >= 0 AND prev_year_fill_pct <= 100)",
            name="prev_year_fill_pct_range",
        ),
        sa.CheckConstraint(
            "inflow_m3s IS NULL OR inflow_m3s >= 0",
            name="inflow_non_negative",
        ),
    )
    op.create_index(
        "ix_dam_hydro_stats_basin_or_dam_name_stat_date",
        "dam_hydro_stats",
        ["basin_or_dam_name", "stat_date"],
        unique=False,
    )

    op.create_table(
        "epdk_tariffs",
        sa.Column("id", BIGINT, autoincrement=True, nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("consumer_group", sa.String(length=32), nullable=False),
        sa.Column("voltage_level", sa.String(length=32), nullable=True),
        sa.Column("time_type", sa.String(length=24), nullable=True),
        sa.Column("energy_kr_kwh", sa.Float(), nullable=True),
        sa.Column("distribution_kr_kwh", sa.Float(), nullable=True),
        sa.Column("total_kr_kwh", sa.Float(), nullable=True),
        sa.Column("source_url", sa.String(length=512), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_epdk_tariffs"),
        sa.UniqueConstraint(
            "effective_from",
            "consumer_group",
            "voltage_level",
            "time_type",
            name="uq_epdk_tariffs_effective_group_voltage_time",
        ),
        sa.CheckConstraint(
            f"consumer_group IN ({TARIFF_CONSUMER_GROUPS_SQL})",
            name="consumer_group_valid",
        ),
        sa.CheckConstraint(
            f"time_type IS NULL OR time_type IN ({TARIFF_TIME_TYPES_SQL})",
            name="time_type_valid",
        ),
        sa.CheckConstraint(
            "(energy_kr_kwh IS NULL OR energy_kr_kwh >= 0) "
            "AND (distribution_kr_kwh IS NULL OR distribution_kr_kwh >= 0) "
            "AND (total_kr_kwh IS NULL OR total_kr_kwh >= 0)",
            name="non_negative_values",
        ),
    )
    op.create_index(
        "ix_epdk_tariffs_effective_from_consumer_group",
        "epdk_tariffs",
        ["effective_from", "consumer_group"],
        unique=False,
    )

    op.create_table(
        "entsoe_spot_prices",
        sa.Column("timestamp_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("country_code", sa.String(length=8), nullable=False),
        sa.Column("price_eur_mwh", sa.Float(), nullable=True),
        sa.Column("cross_border_flow_mw", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("timestamp_utc", "country_code", name="pk_entsoe_spot_prices"),
        sa.CheckConstraint(
            "country_code IN ('GR', 'BG', 'DE-LU', 'TR')",
            name="country_code_valid",
        ),
    )
    op.create_index(
        "ix_entsoe_spot_prices_country_code_timestamp_utc",
        "entsoe_spot_prices",
        ["country_code", "timestamp_utc"],
        unique=False,
    )

    op.create_table(
        "exchange_rates_daily",
        sa.Column("rate_date", sa.Date(), nullable=False),
        sa.Column("usd_try", sa.Float(), nullable=True),
        sa.Column("eur_try", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("rate_date", name="pk_exchange_rates_daily"),
        sa.CheckConstraint(
            "(usd_try IS NULL OR usd_try > 0) AND (eur_try IS NULL OR eur_try > 0)",
            name="positive_rates",
        ),
    )

    # -------------------------------------------------------------------- users
    op.create_table(
        "users",
        sa.Column("id", BIGINT, autoincrement=True, nullable=False),
        sa.Column("firebase_uid", sa.String(length=128), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("display_name", sa.String(length=160), nullable=True),
        sa.Column("fcm_token", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("firebase_uid", name="uq_users_firebase_uid"),
    )

    op.create_table(
        "user_favorites",
        sa.Column("user_id", BIGINT, nullable=False),
        sa.Column("entity_type", sa.String(length=16), nullable=False),
        sa.Column("entity_id", BIGINT, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("user_id", "entity_type", "entity_id", name="pk_user_favorites"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_user_favorites_user_id_users",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "entity_type IN ('plant', 'province', 'district')",
            name="entity_type_valid",
        ),
    )
    op.create_index(
        "ix_user_favorites_entity_type_entity_id",
        "user_favorites",
        ["entity_type", "entity_id"],
        unique=False,
    )

    op.create_table(
        "user_alerts",
        sa.Column("id", BIGINT, autoincrement=True, nullable=False),
        sa.Column("user_id", BIGINT, nullable=False),
        sa.Column("alert_type", sa.String(length=48), nullable=False),
        sa.Column("target_id", BIGINT, nullable=True),
        sa.Column("threshold_value", sa.Float(), nullable=True),
        sa.Column("operator", sa.String(length=4), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("last_triggered_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_user_alerts"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_user_alerts_user_id_users",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            f"alert_type IN ({ALERT_TYPES_SQL})",
            name="alert_type_valid",
        ),
        sa.CheckConstraint(
            f"operator IS NULL OR operator IN ({ALERT_OPERATORS_SQL})",
            name="operator_valid",
        ),
    )
    op.create_index(
        "ix_user_alerts_user_id_is_enabled",
        "user_alerts",
        ["user_id", "is_enabled"],
        unique=False,
    )
    op.create_index(
        "ix_user_alerts_alert_type_is_enabled",
        "user_alerts",
        ["alert_type", "is_enabled"],
        unique=False,
    )


def downgrade() -> None:
    # Drop in reverse dependency order (indexes are dropped with their tables;
    # explicit drop_index calls are kept for clarity / dialect safety).
    op.drop_index("ix_user_alerts_alert_type_is_enabled", table_name="user_alerts")
    op.drop_index("ix_user_alerts_user_id_is_enabled", table_name="user_alerts")
    op.drop_table("user_alerts")

    op.drop_index("ix_user_favorites_entity_type_entity_id", table_name="user_favorites")
    op.drop_table("user_favorites")
    op.drop_table("users")

    op.drop_table("exchange_rates_daily")

    op.drop_index("ix_entsoe_spot_prices_country_code_timestamp_utc", table_name="entsoe_spot_prices")
    op.drop_table("entsoe_spot_prices")

    op.drop_index("ix_epdk_tariffs_effective_from_consumer_group", table_name="epdk_tariffs")
    op.drop_table("epdk_tariffs")

    op.drop_index("ix_dam_hydro_stats_basin_or_dam_name_stat_date", table_name="dam_hydro_stats")
    op.drop_table("dam_hydro_stats")
    op.drop_table("natural_gas_daily")

    op.drop_index("ix_weather_forecasts_provider_model_run", table_name="weather_forecasts")
    op.drop_index("ix_weather_forecasts_location", table_name="weather_forecasts")
    op.drop_table("weather_forecasts")
    op.drop_table("wind_ritm_forecast")

    op.drop_index(
        "ix_hourly_plant_generation_power_plant_id_timestamp_utc",
        table_name="hourly_plant_generation",
    )
    op.drop_table("hourly_plant_generation")
    op.drop_table("hourly_consumption")

    op.drop_index(
        "ix_hourly_generation_by_source_data_type_timestamp_utc",
        table_name="hourly_generation_by_source",
    )
    op.drop_index(
        "ix_hourly_generation_by_source_source_type_timestamp_utc",
        table_name="hourly_generation_by_source",
    )
    op.drop_table("hourly_generation_by_source")

    op.drop_index("ix_hourly_market_prices_is_finalized", table_name="hourly_market_prices")
    op.drop_table("hourly_market_prices")

    op.drop_index("ix_plant_outages_pms_organization_name", table_name="plant_outages_pms")
    op.drop_index("ix_plant_outages_pms_is_active_start_utc", table_name="plant_outages_pms")
    op.drop_index("ix_plant_outages_pms_power_plant_id_is_active", table_name="plant_outages_pms")
    op.drop_table("plant_outages_pms")

    op.drop_index("ix_power_plants_name", table_name="power_plants")
    op.drop_index("ix_power_plants_is_active", table_name="power_plants")
    op.drop_index("ix_power_plants_is_yekdem", table_name="power_plants")
    op.drop_index("ix_power_plants_organization_name", table_name="power_plants")
    op.drop_index("ix_power_plants_district_id", table_name="power_plants")
    op.drop_index("ix_power_plants_province_id", table_name="power_plants")
    op.drop_index("ix_power_plants_fuel_type", table_name="power_plants")
    op.drop_index("ix_power_plants_eic_code", table_name="power_plants")
    op.drop_table("power_plants")

    op.drop_index("ix_districts_is_priority_energy_zone", table_name="districts")
    op.drop_index("ix_districts_province_id", table_name="districts")
    op.drop_table("districts")

    op.drop_index("ix_provinces_region", table_name="provinces")
    op.drop_table("provinces")
