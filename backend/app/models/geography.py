"""Geographic reference tables: provinces (81) and districts (973)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, SmallInteger, String, UniqueConstraint, false, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import BIGINT, Base

if TYPE_CHECKING:
    from app.models.plants import PowerPlant


class Province(Base):
    __tablename__ = "provinces"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    plate_code: Mapped[int] = mapped_column(SmallInteger, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    region: Mapped[str] = mapped_column(String(40), nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    installed_wind_mw: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0")
    )
    installed_solar_mw: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0")
    )

    districts: Mapped[list["District"]] = relationship(
        back_populates="province",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    power_plants: Mapped[list["PowerPlant"]] = relationship(back_populates="province")

    __table_args__ = (
        CheckConstraint("plate_code BETWEEN 1 AND 81", name="plate_code_range"),
        CheckConstraint("lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180", name="valid_coordinates"),
        CheckConstraint(
            "installed_wind_mw >= 0 AND installed_solar_mw >= 0",
            name="non_negative_capacity",
        ),
        Index("ix_provinces_region", "region"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"Province(id={self.id!r}, name={self.name!r}, plate_code={self.plate_code!r})"


class District(Base):
    __tablename__ = "districts"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    province_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("provinces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    is_priority_energy_zone: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    province: Mapped[Province] = relationship(back_populates="districts")
    power_plants: Mapped[list["PowerPlant"]] = relationship(back_populates="district")

    __table_args__ = (
        UniqueConstraint("province_id", "name", name="uq_districts_province_id_name"),
        CheckConstraint("lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180", name="valid_coordinates"),
        Index("ix_districts_province_id", "province_id"),
        Index(
            "ix_districts_is_priority_energy_zone",
            "is_priority_energy_zone",
            postgresql_where=text("is_priority_energy_zone = true"),
            sqlite_where=text("is_priority_energy_zone = 1"),
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"District(id={self.id!r}, province_id={self.province_id!r}, name={self.name!r})"
