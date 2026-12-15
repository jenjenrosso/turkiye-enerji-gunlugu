"""Alembic migration tests (run against a temporary SQLite database)."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.models import Base

BACKEND_DIR = Path(__file__).resolve().parents[1]

EXPECTED_TABLES = {
    "provinces",
    "districts",
    "power_plants",
    "hourly_market_prices",
    "hourly_generation_by_source",
    "hourly_consumption",
    "hourly_plant_generation",
    "plant_outages_pms",
    "wind_ritm_forecast",
    "weather_forecasts",
    "natural_gas_daily",
    "dam_hydro_stats",
    "epdk_tariffs",
    "entsoe_spot_prices",
    "exchange_rates_daily",
    "yekdem_unit_costs",
    "users",
    "user_favorites",
    "user_alerts",
    "alert_logs",
}


def _config(db_path: Path) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db_path.as_posix()}")
    return config


def test_initial_migration_upgrade_head_creates_full_schema(tmp_path: Path) -> None:
    db_path = tmp_path / "upgrade.db"
    config = _config(db_path)

    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert tables == EXPECTED_TABLES | {"alembic_version"}

        # Migration DDL must match the ORM metadata column-for-column.
        assert set(Base.metadata.tables) == EXPECTED_TABLES
        for table_name, table in Base.metadata.tables.items():
            migrated_columns = {column["name"] for column in inspector.get_columns(table_name)}
            model_columns = {column.name for column in table.columns}
            assert migrated_columns == model_columns, f"column mismatch in {table_name}"

        # Composite primary keys are in place on time-series tables.
        generation_pk = inspector.get_pk_constraint("hourly_generation_by_source")["constrained_columns"]
        assert generation_pk == ["timestamp_utc", "source_type", "data_type"]
        weather_pk = inspector.get_pk_constraint("weather_forecasts")["constrained_columns"]
        assert weather_pk == [
            "forecast_for_utc",
            "location_type",
            "location_id",
            "provider",
            "model_run_utc",
        ]
    finally:
        engine.dispose()


def test_offline_postgresql_ddl_generates_and_respects_identifier_limits() -> None:
    import io
    import re

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", "postgresql+asyncpg://enerji:enerji@localhost:5432/enerji_radar")
    buffer = io.StringIO()
    config.output_buffer = buffer

    command.upgrade(config, "head", sql=True)

    sql = buffer.getvalue()
    assert "CREATE TABLE yekdem_unit_costs" in sql
    assert "ALTER TABLE power_plants ADD COLUMN uevcb_id VARCHAR(64)" in sql
    assert "TIMESTAMP WITH TIME ZONE" in sql
    assert "WHERE is_priority_energy_zone = true" in sql
    assert "ck_dam_hydro_stats_ck_" not in sql  # check constraint names are not double-prefixed
    identifiers = re.findall(r"CONSTRAINT\s+(\w+)", sql) + re.findall(r"CREATE INDEX\s+(\w+)", sql)
    assert [name for name in identifiers if len(name) > 63] == []


def test_initial_migration_can_downgrade_to_base(tmp_path: Path) -> None:
    db_path = tmp_path / "downgrade.db"
    config = _config(db_path)

    command.upgrade(config, "head")
    command.downgrade(config, "base")

    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        tables = set(inspect(engine).get_table_names())
        assert tables <= {"alembic_version"}
        assert EXPECTED_TABLES.isdisjoint(tables)
    finally:
        engine.dispose()


def test_schema_supports_representative_rows_and_constraints(tmp_path: Path) -> None:
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    import pytest

    from sqlalchemy import event

    db_path = tmp_path / "constraints.db"
    command.upgrade(_config(db_path), "head")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO provinces (id, plate_code, name, region, lat, lon) "
                    "VALUES (34, 34, 'İstanbul', 'Marmara', 41.01384, 28.94966)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO districts (id, province_id, name, lat, lon, is_priority_energy_zone) "
                    "VALUES (1, 34, 'Silivri', 41.073, 28.246, 1)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO power_plants (id, name, fuel_type, operational_mw, province_id) "
                    "VALUES (1, 'Test RES', 'wind', 50.0, 34)"
                )
            )

        # Invalid fuel type must be rejected by the CHECK constraint.
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(
                    text("INSERT INTO power_plants (id, name, fuel_type) VALUES (2, 'Bad', 'plutonium')")
                )

        # Capacity factor above 105% must be rejected.
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO hourly_plant_generation "
                        "(timestamp_utc, power_plant_id, capacity_factor_pct) "
                        "VALUES ('2026-01-01 00:00:00+00:00', 1, 106.0)"
                    )
                )

        # Deleting a province cascades to its districts.
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM provinces WHERE id = 34"))
            remaining = conn.execute(text("SELECT COUNT(*) FROM districts")).scalar_one()
            assert remaining == 0
    finally:
        engine.dispose()
