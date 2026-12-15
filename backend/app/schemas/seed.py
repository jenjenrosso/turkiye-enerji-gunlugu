"""Validation schemas for the committed province / district seed files."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SeedFileMetadata(BaseModel):
    model_config = ConfigDict(extra="allow")

    title: str
    source: str | None = None
    source_url: str | None = None
    source_urls: list[str] | None = None
    retrieved_at: date | str | None = None
    coordinate_reference_system: str | None = None
    record_count: int | None = None
    notes: str | None = None


class ProvinceSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int = Field(ge=1, le=81)
    plate_code: int = Field(ge=1, le=81)
    name: str = Field(min_length=1, max_length=80)
    region: str = Field(min_length=1, max_length=40)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    installed_wind_mw: float = Field(default=0.0, ge=0)
    installed_solar_mw: float = Field(default=0.0, ge=0)


class ProvinceSeedFile(BaseModel):
    metadata: SeedFileMetadata
    provinces: list[ProvinceSeed]


class DistrictSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int = Field(gt=0)
    province_id: int = Field(ge=1, le=81)
    name: str = Field(min_length=1, max_length=100)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    is_priority_energy_zone: bool = False


class DistrictSeedFile(BaseModel):
    metadata: dict[str, Any]
    districts: list[DistrictSeed]
