"""Power plant master data (EPDK / EPİAŞ) and planned outage (PMS) records."""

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
    Text,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import FUEL_TYPES, sql_in
from app.models.base import BIGINT, Base, utcnow

if TYPE_CHECKING:
    from app.models.geography import District, Province
    from app.models.market import HourlyPlantGeneration


class PowerPlant(Base):
    __tablename__ = "power_plants"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    epias_plant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    # Production/withdrawal unit id (UEVÇB) used by KGÜP (dpp-bulk) and EAK (aic) endpoints.
    uevcb_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    eic_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    epdk_license_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    short_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    organization_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    fuel_type: Mapped[str] = mapped_column(String(32), nullable=False)
    licensed_mw: Mapped[float | None] = mapped_column(Float, nullable=True)
    operational_mw: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_hybrid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    is_yekdem: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    province_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("provinces.id", ondelete="SET NULL"), nullable=True
    )
    district_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("districts.id", ondelete="SET NULL"), nullable=True
    )
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=utcnow,
    )

    province: Mapped["Province | None"] = relationship(back_populates="power_plants")
    district: Mapped["District | None"] = relationship(back_populates="power_plants")
    generation_rows: Mapped[list["HourlyPlantGeneration"]] = relationship(
        back_populates="power_plant", cascade="all, delete-orphan", passive_deletes=True
    )
    outages: Mapped[list["PlantOutagePMS"]] = relationship(back_populates="power_plant")

    __table_args__ = (
        CheckConstraint(sql_in("fuel_type", FUEL_TYPES), name="fuel_type_valid"),
        CheckConstraint(
            "(licensed_mw IS NULL OR licensed_mw >= 0) AND (operational_mw IS NULL OR operational_mw >= 0)",
            name="non_negative_capacity",
        ),
        CheckConstraint(
            "lat IS NULL OR (lat BETWEEN -90 AND 90 AND (lon IS NULL OR lon BETWEEN -180 AND 180))",
            name="valid_coordinates",
        ),
        Index("ix_power_plants_eic_code", "eic_code"),
        Index("ix_power_plants_uevcb_id", "uevcb_id"),
        Index("ix_power_plants_fuel_type", "fuel_type"),
        Index("ix_power_plants_province_id", "province_id"),
        Index("ix_power_plants_district_id", "district_id"),
        Index("ix_power_plants_organization_name", "organization_name"),
        Index("ix_power_plants_is_yekdem", "is_yekdem"),
        Index("ix_power_plants_is_active", "is_active"),
        Index("ix_power_plants_name", "name"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"PowerPlant(id={self.id!r}, name={self.name!r}, fuel_type={self.fuel_type!r})"


class PlantOutagePMS(Base):
    """Unplanned outage / maintenance notifications from EPİAŞ PMS."""

    __tablename__ = "plant_outages_pms"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    epias_message_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    power_plant_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("power_plants.id", ondelete="SET NULL"), nullable=True
    )
    organization_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    fault_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    unavailable_mw: Mapped[float | None] = mapped_column(Float, nullable=True)
    start_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())

    power_plant: Mapped["PowerPlant | None"] = relationship(back_populates="outages")

    __table_args__ = (
        CheckConstraint("unavailable_mw IS NULL OR unavailable_mw >= 0", name="unavailable_mw_non_negative"),
        CheckConstraint(
            "start_utc IS NULL OR end_utc IS NULL OR end_utc >= start_utc",
            name="valid_outage_window",
        ),
        Index("ix_plant_outages_pms_power_plant_id_is_active", "power_plant_id", "is_active"),
        Index("ix_plant_outages_pms_is_active_start_utc", "is_active", "start_utc"),
        Index("ix_plant_outages_pms_organization_name", "organization_name"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"PlantOutagePMS(id={self.id!r}, plant_id={self.power_plant_id!r}, active={self.is_active!r})"
