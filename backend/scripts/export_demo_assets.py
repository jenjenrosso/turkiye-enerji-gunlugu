"""Export bundled demo JSON assets for the Flutter app from a deterministic mock ETL run.

Usage (from ``backend/``)::

    .venv/Scripts/python.exe scripts/export_demo_assets.py

The script builds a temporary SQLite database, runs the seeded locations and the full
mock ETL (reference date 2026-12-15 TRT), then calls the FastAPI application in-process
(``httpx.ASGITransport``) and writes every response used by the mobile app into
``mobile/assets/demo/``.  The mobile app ships these assets so it works fully offline
and in app-store review without any backend credentials.

All values are deterministic synthetic demo data (EPİAŞ mock source, mock weather,
representative PVGIS yields). The app labels them as demo data.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import fakeredis.aioredis  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.core.database import create_engine_from_url  # noqa: E402
from app.etl.jobs import build_context, run_full_etl  # noqa: E402
from app.etl.seed_locations import seed_locations  # noqa: E402
from app.etl.time_utils import TURKEY_TZ  # noqa: E402
from app.etl.weather.mock_provider import MockWeatherProvider  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Base, District, PowerPlant, Province  # noqa: E402

logging.getLogger("httpx").setLevel(logging.WARNING)

UTC = timezone.utc
MOCK_REF_TR = datetime(2026, 12, 15, 23, 59, tzinfo=TURKEY_TZ)
API_NOW_UTC = datetime(2026, 12, 15, 20, 30, tzinfo=UTC)
DEMO_DATE = "2026-12-15"
OUTPUT_DIR = BACKEND_DIR.parent / "mobile" / "assets" / "demo"

# Districts showcased in demo favorites / weather lookups: (district name, province plate)
DEMO_DISTRICTS: list[tuple[str, int]] = [
    ("Bandırma", 10),
    ("Karaburun", 35),
    ("Çeşme", 35),
    ("Adalar", 34),
    ("Soma", 45),
    ("Karapınar", 42),
    ("Karatay", 42),
    ("Silivri", 34),
    ("Aliağa", 35),
    ("Ayvalık", 10),
    ("Datça", 48),
    ("Bozcaada", 17),
    ("Çan", 17),
    ("Gelibolu", 17),
    ("İskenderun", 31),
    ("Samandağ", 31),
]


def make_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_name="enerji-radar-tr-api",
        app_env="test",
        log_level="WARNING",
        database_url="sqlite+aiosqlite:///:memory:",
        ads_enabled=False,
        weather_provider="open_meteo_free",
        rate_limit_enabled=False,
        weather_ondemand_enabled=True,
        firebase_project_id="demo-project",
        min_app_version="1.0.0",
        cors_origins="",
    )


class DemoPvgisClient:
    """Deterministic representative PVGIS-like yield model for offline demo assets."""

    async def estimate_yield(self, latitude: float, longitude: float, *, peak_power_kwp: float = 1.0, loss_pct: float = 14.0):
        from app.etl.pvgis_client import PvgisYieldResult

        # South-east Anatolia & Konya basin are the best solar regions; Black Sea coast the lowest.
        base = 1380.0 + (41.5 - latitude) * 42.0 + (longitude - 26.0) * 8.5
        base = max(1180.0, min(1950.0, base))
        seasonal = [0.58, 0.66, 0.86, 1.02, 1.18, 1.28, 1.32, 1.24, 1.06, 0.86, 0.64, 0.54]
        weights = [value / sum(seasonal) for value in seasonal]
        annual_total = round(base * peak_power_kwp, 2)
        return PvgisYieldResult(
            latitude=latitude,
            longitude=longitude,
            peak_power_kwp=peak_power_kwp,
            annual_kwh_per_kwp=round(base, 2),
            annual_kwh_total=annual_total,
            monthly_kwh_per_kwp=[round(base * weight, 2) for weight in weights],
            optimal_angle_deg=round(abs(latitude) * 0.85, 1),
            optimal_azimuth_deg=180.0,
            system_loss_pct=loss_pct,
            source="PVGIS v5.2 — European Commission Joint Research Centre (CC BY 4.0) — demo temsili değer",
        )


def _write(path: Path, payload: Any) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


async def export() -> None:
    tmp_dir = Path(tempfile.mkdtemp(prefix="enerji_demo_"))
    db_path = tmp_dir / "demo.db"
    db_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    settings = make_settings()

    engine = create_engine_from_url(db_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await seed_locations(engine)
    context = build_context(mock=True, now=MOCK_REF_TR, settings=settings)
    summary = await run_full_etl(engine, context, target_dates=[date(2026, 12, 15)])
    if summary["status"] != "ok":
        raise SystemExit(f"Mock ETL failed: {summary['errors']}")

    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession

    async with AsyncSession(engine) as session:
        provinces = (await session.execute(select(Province).order_by(Province.id))).scalars().all()
        plants = (await session.execute(select(PowerPlant).where(PowerPlant.is_active.is_(True)).order_by(PowerPlant.id))).scalars().all()
        district_ids: dict[str, int] = {}
        for name, plate in DEMO_DISTRICTS:
            row = (
                await session.execute(
                    select(District).join(Province, Province.id == District.province_id).where(District.name == name, Province.plate_code == plate)
                )
            ).scalar_one_or_none()
            if row is not None:
                district_ids[f"{name}|{plate}"] = row.id
        province_rows = [(p.id, p.name, p.lat, p.lon) for p in provinces]
        plant_ids = [p.id for p in plants]

    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    provider = MockWeatherProvider(settings, now_fn=lambda: API_NOW_UTC, provider_name="open_meteo_free")
    app = create_app(
        settings,
        engine=engine,
        redis_client=redis,
        weather_provider=provider,
        token_verifier=None,
        now_fn=lambda: API_NOW_UTC,
    )
    app.state.pvgis_client = DemoPvgisClient()
    transport = ASGITransport(app=app)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for old in OUTPUT_DIR.rglob("*.json"):
        old.unlink()
    weather_dir = OUTPUT_DIR / "weather"
    plant_dir = OUTPUT_DIR / "plants"
    province_weather_dir = weather_dir / "provinces"
    district_weather_dir = weather_dir / "districts"
    solar_dir = OUTPUT_DIR / "solar"
    for directory in (plant_dir, province_weather_dir, district_weather_dir, solar_dir):
        directory.mkdir(parents=True, exist_ok=True)

    total_bytes = 0
    files: list[str] = []

    async with AsyncClient(transport=transport, base_url="http://demo.local") as client:

        async def dump(rel_path: str, url: str, params: dict[str, Any] | None = None) -> Any:
            nonlocal total_bytes
            response = await client.get(url, params=params)
            if response.status_code != 200:
                raise RuntimeError(f"{url} {params} -> HTTP {response.status_code}: {response.text[:200]}")
            payload = response.json()
            target = OUTPUT_DIR / rel_path
            size = _write(target, payload)
            total_bytes += size
            files.append(rel_path)
            return payload

        await dump("meta_legal.json", "/api/v1/meta/legal")
        await dump("dashboard_summary.json", "/api/v1/dashboard/summary")
        await dump("markets_prices.json", "/api/v1/markets/prices")
        await dump(
            "markets_generation_realtime.json",
            "/api/v1/markets/generation",
            {"data_type": "realtime", "start": DEMO_DATE, "end": DEMO_DATE},
        )
        await dump("markets_generation_uevm.json", "/api/v1/markets/generation", {"data_type": "uevm"})
        await dump("plants.json", "/api/v1/plants", {"page": 1, "page_size": 100})
        await dump("plants_leaderboard_24h.json", "/api/v1/plants/leaderboard", {"period": "24h", "limit": 20})
        await dump("plants_leaderboard_7d.json", "/api/v1/plants/leaderboard", {"period": "7d", "limit": 20})
        await dump("organizations_leaderboard.json", "/api/v1/organizations/leaderboard", {"range": "24h"})
        await dump("wind_ritm.json", "/api/v1/wind/ritm", {"range": "72h"})
        await dump("weather_provinces.json", "/api/v1/weather/provinces")
        await dump("gas_summary.json", "/api/v1/gas/summary", {"days": 30})
        await dump("dams_summary.json", "/api/v1/dams/summary")
        await dump("tariffs.json", "/api/v1/tariffs")
        await dump("europe_comparison.json", "/api/v1/europe/comparison", {"days": 7})

        for plant_id in plant_ids:
            await dump(f"plants/plant_{plant_id}.json", f"/api/v1/plants/{plant_id}", {"range": "24h"})

        for province_id, _name, _lat, _lon in province_rows:
            await dump(
                f"weather/provinces/province_{province_id}.json",
                f"/api/v1/weather/locations/province/{province_id}",
                {"hours": 48},
            )
            await dump(f"solar/province_{province_id}.json", f"/api/v1/solar/yield/province/{province_id}")

        for district_id in district_ids.values():
            await dump(
                f"weather/districts/district_{district_id}.json",
                f"/api/v1/weather/locations/district/{district_id}",
                {"hours": 48},
            )
            await dump(f"solar/district_{district_id}.json", f"/api/v1/solar/yield/district/{district_id}")

        await redis.aclose()
        await engine.dispose()

    index = {
        "schema_version": 1,
        "demo": True,
        "reference_date": DEMO_DATE,
        "now_utc": API_NOW_UTC.isoformat().replace("+00:00", "Z"),
        "generated_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "notice": "Tüm değerler --mock ETL ile üretilmiş deterministik demodur; gerçek piyasa verisi değildir.",
        "plants": [{"id": p.id, "name": p.name, "fuel_type": p.fuel_type, "province_id": p.province_id, "district_id": p.district_id} for p in plants],
        "provinces": [{"id": pid, "name": name, "lat": lat, "lon": lon} for pid, name, lat, lon in province_rows],
        "districts": district_ids,
        "files": sorted(files),
    }
    _write(OUTPUT_DIR / "index.json", index)
    print(f"Exported {len(files) + 1} demo asset files ({total_bytes / 1024:.1f} KiB) to {OUTPUT_DIR}")
    print(f"Plants: {len(plant_ids)}, provinces: {len(province_rows)}, demo districts: {len(district_ids)}")


if __name__ == "__main__":
    asyncio.run(export())
