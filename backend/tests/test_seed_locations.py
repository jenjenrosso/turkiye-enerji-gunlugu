"""Tests for the committed 81-province / 973-district seed data and seeder."""

from __future__ import annotations

import json
import shutil

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.constants import GEOGRAPHIC_REGIONS
from app.core.database import create_session_factory
from app.etl.seed_locations import (
    DEFAULT_DATA_DIR,
    EXPECTED_DISTRICT_COUNT,
    EXPECTED_PROVINCE_COUNT,
    SeedDataError,
    load_seed_files,
    main,
    seed_locations,
)
from app.models import District, Province

EXPECTED_REGION_COUNTS = {
    "Akdeniz": 8,
    "Doğu Anadolu": 14,
    "Ege": 8,
    "Güneydoğu Anadolu": 9,
    "Karadeniz": 18,
    "Marmara": 11,
    "İç Anadolu": 13,
}


def test_seed_files_contain_81_provinces_and_973_districts() -> None:
    provinces, districts = load_seed_files()

    assert len(provinces) == EXPECTED_PROVINCE_COUNT
    assert len(districts) == EXPECTED_DISTRICT_COUNT
    assert sorted(p.plate_code for p in provinces) == list(range(1, 82))
    assert len({p.name for p in provinces}) == EXPECTED_PROVINCE_COUNT
    assert len({d.id for d in districts}) == EXPECTED_DISTRICT_COUNT
    assert len({(d.province_id, d.name) for d in districts}) == EXPECTED_DISTRICT_COUNT

    per_province = {p.id: 0 for p in provinces}
    for district in districts:
        per_province[district.province_id] += 1
    assert all(count > 0 for count in per_province.values())

    # İstanbul (34) has 39 districts (the most); Konya (42) follows with 31.
    assert per_province[34] == 39
    assert per_province[42] == 31
    assert max(per_province.values()) == per_province[34]


def test_seed_files_have_valid_regions_and_coordinates() -> None:
    provinces, districts = load_seed_files()

    region_counts = {region: sum(1 for p in provinces if p.region == region) for region in GEOGRAPHIC_REGIONS}
    assert region_counts == EXPECTED_REGION_COUNTS
    assert sum(region_counts.values()) == 81

    by_name = {p.name: p for p in provinces}
    # Upstream region mislabels corrected in the seed builder.
    assert by_name["Çankırı"].region == "İç Anadolu"
    assert by_name["Hakkari"].region == "Doğu Anadolu"

    for item in [*provinces, *districts]:
        assert 35.5 <= item.lat <= 42.5, f"{item.name}: lat out of Turkey bounds"
        assert 25.5 <= item.lon <= 45.5, f"{item.name}: lon out of Turkey bounds"


def test_priority_energy_zones_are_flagged_selectively() -> None:
    provinces, districts = load_seed_files()
    province_by_id = {p.id: p for p in provinces}

    priority = [d for d in districts if d.is_priority_energy_zone]
    assert 50 <= len(priority) <= 350
    assert len(priority) < len(districts) // 2

    priority_lookup = {(province_by_id[d.province_id].name, d.name) for d in priority}
    assert ("Konya", "Karapınar") in priority_lookup  # Kalyon Karapınar GES (YEKA)
    assert ("İzmir", "Çeşme") in priority_lookup  # major wind (RES) cluster
    assert ("Şanlıurfa", "Bozova") in priority_lookup  # Atatürk Dam
    assert ("Afyonkarahisar", "Merkez") in priority_lookup  # geothermal / wind
    assert ("İstanbul", "Adalar") not in priority_lookup


def test_seed_metadata_matches_record_counts() -> None:
    provinces_doc = json.loads((DEFAULT_DATA_DIR / "provinces.json").read_text(encoding="utf-8"))
    districts_doc = json.loads((DEFAULT_DATA_DIR / "districts.json").read_text(encoding="utf-8"))

    assert provinces_doc["metadata"]["record_count"] == 81
    assert districts_doc["metadata"]["record_count"] == 973
    assert districts_doc["metadata"]["priority_energy_zone_count"] == sum(
        1 for d in districts_doc["districts"] if d["is_priority_energy_zone"]
    )
    assert "turkiyeapi.dev" in districts_doc["metadata"]["source"]
    assert "open-admin-data" in districts_doc["metadata"]["source"]


async def test_seed_locations_is_idempotent(db_engine: AsyncEngine) -> None:
    first = await seed_locations(db_engine)
    second = await seed_locations(db_engine)

    assert first == second
    assert first.province_count == 81
    assert first.district_count == 973
    assert 50 <= first.priority_district_count <= 350
    assert first.dialect == "sqlite"

    factory = create_session_factory(db_engine)
    async with factory() as session:
        province_total = (await session.execute(select(func.count()).select_from(Province))).scalar_one()
        district_total = (await session.execute(select(func.count()).select_from(District))).scalar_one()
        region_total = (
            await session.execute(select(func.count(func.distinct(Province.region))))
        ).scalar_one()
        priority_total = (
            await session.execute(
                select(func.count()).select_from(District).where(District.is_priority_energy_zone.is_(True))
            )
        ).scalar_one()

        istanbul = (await session.execute(select(Province).where(Province.plate_code == 34))).scalar_one()
        konya = (await session.execute(select(Province).where(Province.plate_code == 42))).scalar_one()
        karapinar = (
            await session.execute(
                select(District).where(District.province_id == konya.id, District.name == "Karapınar")
            )
        ).scalar_one()
        adalar = (
            await session.execute(
                select(District).where(District.province_id == istanbul.id, District.name == "Adalar")
            )
        ).scalar_one()

    assert province_total == 81
    assert district_total == 973
    assert region_total == 7
    assert priority_total == first.priority_district_count
    assert istanbul.name == "İstanbul"
    assert istanbul.region == "Marmara"
    assert 40.8 <= istanbul.lat <= 41.3
    assert 28.5 <= istanbul.lon <= 29.5
    assert 37.0 <= karapinar.lat <= 38.0
    assert 32.0 <= karapinar.lon <= 33.8
    assert karapinar.is_priority_energy_zone is True
    assert adalar.is_priority_energy_zone is False


async def test_reseed_updates_changed_fields_but_preserves_installed_capacity(db_engine: AsyncEngine) -> None:
    await seed_locations(db_engine)
    factory = create_session_factory(db_engine)

    async with factory() as session:
        istanbul = (await session.execute(select(Province).where(Province.plate_code == 34))).scalar_one()
        istanbul.name = "Bozuk İsim"
        istanbul.installed_wind_mw = 1234.5
        istanbul.installed_solar_mw = 678.9
        await session.commit()

    await seed_locations(db_engine)

    async with factory() as session:
        istanbul = (await session.execute(select(Province).where(Province.plate_code == 34))).scalar_one()
        assert istanbul.name == "İstanbul"
        assert istanbul.installed_wind_mw == pytest.approx(1234.5)
        assert istanbul.installed_solar_mw == pytest.approx(678.9)


async def test_seed_locations_accepts_custom_batch_size(db_engine: AsyncEngine) -> None:
    result = await seed_locations(db_engine, batch_size=7)

    assert result.province_count == 81
    assert result.district_count == 973


def test_invalid_seed_files_are_rejected(tmp_path) -> None:
    shutil.copy(DEFAULT_DATA_DIR / "provinces.json", tmp_path / "provinces.json")
    districts_doc = json.loads((DEFAULT_DATA_DIR / "districts.json").read_text(encoding="utf-8"))
    districts_doc["districts"] = districts_doc["districts"][:-1]  # 972 districts
    (tmp_path / "districts.json").write_text(json.dumps(districts_doc, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(SeedDataError, match="expected 973 districts"):
        load_seed_files(tmp_path)


def test_missing_seed_directory_is_rejected(tmp_path) -> None:
    with pytest.raises(SeedDataError, match="seed file not found"):
        load_seed_files(tmp_path / "nope")


def test_cli_dry_run_validates_without_database(capsys) -> None:
    exit_code = main(["--dry-run"])

    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "valid"
    assert payload["province_count"] == 81
    assert payload["district_count"] == 973
    assert payload["priority_district_count"] > 0
