"""Idempotent seed of Turkey's 81 provinces and 973 districts.

Usage
-----
    python -m app.etl.seed_locations                 # seed DATABASE_URL from settings/.env
    python -m app.etl.seed_locations --dry-run       # validate files only
    python -m app.etl.seed_locations --database-url postgresql+asyncpg://...
    python -m app.etl.seed_locations --data-dir path/to/seed

The command is safe to run repeatedly: rows are upserted by primary key and
province-level installed capacity columns (``installed_wind_mw`` /
``installed_solar_mw``), which are maintained by the EPDK/EPİAŞ ETL jobs, are
never overwritten with the zero defaults from the seed file.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import get_settings
from app.core.constants import GEOGRAPHIC_REGIONS
from app.core.database import create_engine_from_url
from app.models import District, Province
from app.schemas.seed import DistrictSeed, DistrictSeedFile, ProvinceSeed, ProvinceSeedFile

logger = logging.getLogger(__name__)

EXPECTED_PROVINCE_COUNT = 81
EXPECTED_DISTRICT_COUNT = 973
DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
_BATCH_SIZE = 250

# Turkey bounding box (WGS84) used to reject obviously wrong coordinates.
_TURKEY_LAT_RANGE = (35.5, 42.5)
_TURKEY_LON_RANGE = (25.5, 45.5)


class SeedDataError(ValueError):
    """Raised when the committed seed files are missing or inconsistent."""


@dataclass(frozen=True)
class SeedResult:
    province_count: int
    district_count: int
    priority_district_count: int
    dialect: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _chunks(items: Sequence[dict[str, Any]], size: int) -> Iterable[list[dict[str, Any]]]:
    for start in range(0, len(items), size):
        yield list(items[start : start + size])


def _validate_datasets(provinces: list[ProvinceSeed], districts: list[DistrictSeed]) -> None:
    errors: list[str] = []

    if len(provinces) != EXPECTED_PROVINCE_COUNT:
        errors.append(f"expected {EXPECTED_PROVINCE_COUNT} provinces, found {len(provinces)}")
    if len(districts) != EXPECTED_DISTRICT_COUNT:
        errors.append(f"expected {EXPECTED_DISTRICT_COUNT} districts, found {len(districts)}")

    plate_codes = {p.plate_code for p in provinces}
    if plate_codes != set(range(1, EXPECTED_PROVINCE_COUNT + 1)):
        errors.append("plate_code values must be exactly 1..81")
    if len({p.id for p in provinces}) != len(provinces):
        errors.append("duplicate province ids")
    if len({p.name for p in provinces}) != len(provinces):
        errors.append("duplicate province names")
    if any(p.id != p.plate_code for p in provinces):
        errors.append("province id must equal plate_code")

    province_ids = {p.id for p in provinces}
    for province in provinces:
        if province.region not in GEOGRAPHIC_REGIONS:
            errors.append(f"unknown region '{province.region}' for province {province.name}")
        if not (_TURKEY_LAT_RANGE[0] <= province.lat <= _TURKEY_LAT_RANGE[1]):
            errors.append(f"province latitude out of Turkey bounds: {province.name}")
        if not (_TURKEY_LON_RANGE[0] <= province.lon <= _TURKEY_LON_RANGE[1]):
            errors.append(f"province longitude out of Turkey bounds: {province.name}")

    district_ids: set[int] = set()
    district_keys: set[tuple[int, str]] = set()
    districts_per_province: dict[int, int] = {}
    for district in districts:
        if district.id in district_ids:
            errors.append(f"duplicate district id {district.id}")
        district_ids.add(district.id)
        if district.province_id not in province_ids:
            errors.append(f"district {district.name} references unknown province {district.province_id}")
        key = (district.province_id, district.name.casefold())
        if key in district_keys:
            errors.append(f"duplicate district name in province: {district.province_id}/{district.name}")
        district_keys.add(key)
        if not (_TURKEY_LAT_RANGE[0] <= district.lat <= _TURKEY_LAT_RANGE[1]):
            errors.append(f"district latitude out of Turkey bounds: {district.name} ({district.province_id})")
        if not (_TURKEY_LON_RANGE[0] <= district.lon <= _TURKEY_LON_RANGE[1]):
            errors.append(f"district longitude out of Turkey bounds: {district.name} ({district.province_id})")
        districts_per_province[district.province_id] = districts_per_province.get(district.province_id, 0) + 1

    provinces_without_districts = sorted(province_ids - set(districts_per_province))
    if provinces_without_districts:
        errors.append(f"provinces without districts: {provinces_without_districts}")
    if not any(d.is_priority_energy_zone for d in districts):
        errors.append("no priority energy zones flagged in districts seed")

    if errors:
        raise SeedDataError("; ".join(errors))


def load_seed_files(data_dir: Path | str | None = None) -> tuple[list[ProvinceSeed], list[DistrictSeed]]:
    """Load and validate ``provinces.json`` and ``districts.json`` from ``data_dir``."""
    directory = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    provinces_path = directory / "provinces.json"
    districts_path = directory / "districts.json"

    for path in (provinces_path, districts_path):
        if not path.is_file():
            raise SeedDataError(f"seed file not found: {path}")

    try:
        province_doc = ProvinceSeedFile.model_validate_json(provinces_path.read_text(encoding="utf-8"))
        district_doc = DistrictSeedFile.model_validate_json(districts_path.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise SeedDataError(f"seed file failed schema validation: {exc}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise SeedDataError(f"seed file could not be read: {exc}") from exc

    provinces = sorted(province_doc.provinces, key=lambda p: p.plate_code)
    districts = sorted(district_doc.districts, key=lambda d: (d.province_id, d.id))
    _validate_datasets(provinces, districts)
    return provinces, districts


def _resolve_insert(dialect_name: str) -> Any:
    if dialect_name == "postgresql":
        return pg_insert
    if dialect_name == "sqlite":
        return sqlite_insert
    raise NotImplementedError(f"seed_locations does not support dialect '{dialect_name}'")


async def seed_locations(
    engine: AsyncEngine,
    data_dir: Path | str | None = None,
    *,
    batch_size: int = _BATCH_SIZE,
) -> SeedResult:
    """Upsert all provinces and districts into the database behind ``engine``.

    Runs in a single transaction: either everything is written or nothing is.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")

    provinces, districts = load_seed_files(data_dir)
    dialect = engine.dialect.name
    insert_fn = _resolve_insert(dialect)

    province_rows: list[dict[str, Any]] = [
        {
            "id": p.id,
            "plate_code": p.plate_code,
            "name": p.name,
            "region": p.region,
            "lat": p.lat,
            "lon": p.lon,
            "installed_wind_mw": p.installed_wind_mw,
            "installed_solar_mw": p.installed_solar_mw,
        }
        for p in provinces
    ]
    district_rows: list[dict[str, Any]] = [
        {
            "id": d.id,
            "province_id": d.province_id,
            "name": d.name,
            "lat": d.lat,
            "lon": d.lon,
            "is_priority_energy_zone": d.is_priority_energy_zone,
        }
        for d in districts
    ]

    async with engine.begin() as conn:
        for chunk in _chunks(province_rows, batch_size):
            stmt = insert_fn(Province).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=[Province.id],
                set_={
                    "plate_code": stmt.excluded.plate_code,
                    "name": stmt.excluded.name,
                    "region": stmt.excluded.region,
                    "lat": stmt.excluded.lat,
                    "lon": stmt.excluded.lon,
                    # installed_wind_mw / installed_solar_mw intentionally preserved.
                },
            )
            await conn.execute(stmt)

        for chunk in _chunks(district_rows, batch_size):
            stmt = insert_fn(District).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=[District.id],
                set_={
                    "province_id": stmt.excluded.province_id,
                    "name": stmt.excluded.name,
                    "lat": stmt.excluded.lat,
                    "lon": stmt.excluded.lon,
                    "is_priority_energy_zone": stmt.excluded.is_priority_energy_zone,
                },
            )
            await conn.execute(stmt)

        province_total = (
            await conn.execute(select(func.count()).select_from(Province))
        ).scalar_one()
        district_total = (
            await conn.execute(select(func.count()).select_from(District))
        ).scalar_one()

    return SeedResult(
        province_count=int(province_total),
        district_count=int(district_total),
        priority_district_count=sum(1 for d in districts if d.is_priority_energy_zone),
        dialect=dialect,
    )


async def _seed_with_new_engine(database_url: str, data_dir: Path | None) -> SeedResult:
    engine = create_engine_from_url(database_url)
    try:
        return await seed_locations(engine, data_dir)
    finally:
        await engine.dispose()


def _friendly_db_error(exc: Exception) -> str:
    """Short, actionable error text (never dumps full SQL statements/parameters)."""
    orig = getattr(exc, "orig", None)
    raw = str(orig) if orig is not None else str(exc)
    first_line = (raw.splitlines()[0] if raw else exc.__class__.__name__)[:300]
    lowered = first_line.lower()
    missing_schema = (
        "no such table" in lowered
        or "does not exist" in lowered
        or "undefinedtable" in type(orig).__name__.lower()
    )
    if missing_schema:
        return f"{first_line} — veritabanı şeması hazır değil; önce 'alembic upgrade head' çalıştırın."
    return first_line or exc.__class__.__name__


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.etl.seed_locations",
        description="Seed Turkey's 81 provinces and 973 districts (idempotent upsert).",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help=f"Directory containing provinces.json and districts.json (default: {DEFAULT_DATA_DIR})",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="Override DATABASE_URL for this run (default: value from settings/.env)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate the seed files and print counts without connecting to the database",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress informational log lines")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="%(levelname)s | %(name)s | %(message)s",
    )

    if args.dry_run:
        try:
            provinces, districts = load_seed_files(args.data_dir)
        except SeedDataError as exc:
            print(f"Seed validation failed: {exc}", file=sys.stderr)
            return 2
        print(
            json.dumps(
                {
                    "status": "valid",
                    "dry_run": True,
                    "province_count": len(provinces),
                    "district_count": len(districts),
                    "priority_district_count": sum(1 for d in districts if d.is_priority_energy_zone),
                },
                ensure_ascii=False,
            )
        )
        return 0

    database_url = args.database_url or get_settings().database_url
    try:
        result = asyncio.run(_seed_with_new_engine(database_url, args.data_dir))
    except SeedDataError as exc:
        print(f"Seed validation failed: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - CLI must exit with a clear message
        message = _friendly_db_error(exc)
        logger.error("Seeding failed: %s", message)
        print(f"Seeding failed: {message}", file=sys.stderr)
        return 1

    print(json.dumps({"status": "ok", "seeded": True, **result.to_dict()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
