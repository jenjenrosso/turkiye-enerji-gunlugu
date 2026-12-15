"""Phase-3 API tests: public endpoints, auth/me endpoints, caching, rate limiting & OpenAPI."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import fakeredis.aioredis
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.database import create_engine_from_url
from app.core.security import AuthError, VerifiedIdentity
from app.etl.jobs import build_context, run_full_etl
from app.etl.seed_locations import seed_locations
from app.etl.time_utils import TURKEY_TZ
from app.etl.weather.mock_provider import MockWeatherProvider
from app.main import create_app
from app.models import Base

UTC = timezone.utc
API_NOW_UTC = datetime(2026, 12, 15, 21, 0, tzinfo=UTC)  # 16 Dec 00:00 TRT? No: 15 Dec 2026 21:00 UTC = 16 Dec 00:00 TRT
# Use 20:30 UTC (23:30 TRT on 15 Dec) so "tomorrow" is 16 Dec and all 15 Dec hours are included.
API_NOW_UTC = datetime(2026, 12, 15, 20, 30, tzinfo=UTC)
MOCK_REF_TR = datetime(2026, 12, 15, 23, 59, tzinfo=TURKEY_TZ)  # = 20:59 UTC


def make_api_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "app_name": "enerji-radar-tr-api",
        "app_env": "test",
        "log_level": "WARNING",
        "database_url": "sqlite+aiosqlite:///:memory:",
        "ads_enabled": False,
        "weather_provider": "open_meteo_free",
        "rate_limit_enabled": False,
        "rate_limit_default": "240/minute",
        "weather_ondemand_enabled": True,
        "firebase_project_id": "proj-test",
        "min_app_version": "1.0.0",
        "cors_origins": "",
        "alerts_cooldown_hours": 6,
    }
    base.update(overrides)
    return Settings(**base)


def _populate_database(db_path: Path) -> None:
    async def run() -> None:
        engine = create_engine_from_url(f"sqlite+aiosqlite:///{db_path.as_posix()}")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await seed_locations(engine)
        context = build_context(mock=True, now=MOCK_REF_TR, settings=make_api_settings())
        summary = await run_full_etl(engine, context, target_dates=[date(2026, 12, 15)])
        assert summary["status"] == "ok", summary["errors"]
        await engine.dispose()

    asyncio.run(run())


@pytest.fixture(scope="module")
def api_db_path(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("api_db") / "api.db"
    _populate_database(path)
    return path


TOKENS = {
    "valid-token": VerifiedIdentity(uid="fb-user-1", email="user@example.com", display_name="Test Kullanıcı"),
    "other-token": VerifiedIdentity(uid="fb-user-2", email="other@example.com", display_name="Diğer Kullanıcı"),
}


class FakePvgisClient:
    async def estimate_yield(self, latitude: float, longitude: float, *, peak_power_kwp: float = 1.0, loss_pct: float = 14.0):
        from app.etl.pvgis_client import PvgisYieldResult

        return PvgisYieldResult(
            latitude=latitude,
            longitude=longitude,
            peak_power_kwp=peak_power_kwp,
            annual_kwh_per_kwp=1650.0,
            annual_kwh_total=1650.0 * peak_power_kwp,
            monthly_kwh_per_kwp=[137.5] * 12,
            optimal_angle_deg=35.0,
            optimal_azimuth_deg=0.0,
            system_loss_pct=loss_pct,
        )


class FakeTokenVerifier:
    async def verify(self, token: str) -> VerifiedIdentity:
        identity = TOKENS.get(token)
        if identity is None:
            raise AuthError("Geçersiz test token'ı")
        return identity


@pytest_asyncio.fixture
async def api_engine(api_db_path: Path) -> AsyncEngine:
    engine = create_engine_from_url(f"sqlite+aiosqlite:///{api_db_path.as_posix()}")
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
def api_settings() -> Settings:
    return make_api_settings()


@pytest_asyncio.fixture
async def api_app(api_settings: Settings, api_engine: AsyncEngine, fake_redis):
    provider = MockWeatherProvider(api_settings, now_fn=lambda: API_NOW_UTC, provider_name="open_meteo_free")
    app = create_app(
        api_settings,
        engine=api_engine,
        redis_client=fake_redis,
        weather_provider=provider,
        token_verifier=FakeTokenVerifier(),
        now_fn=lambda: API_NOW_UTC,
    )
    app.state.pvgis_client = FakePvgisClient()
    return app


@pytest_asyncio.fixture
async def api_client(api_app) -> AsyncClient:
    transport = ASGITransport(app=api_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


def auth(token: str = "valid-token") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ===========================================================================
# OpenAPI & meta
# ===========================================================================
async def test_openapi_documents_all_endpoints_with_schemas(api_client: AsyncClient) -> None:
    response = await api_client.get("/openapi.json")
    assert response.status_code == 200
    spec = response.json()
    paths = set(spec["paths"])
    expected = {
        "/api/v1/dashboard/summary",
        "/api/v1/markets/prices",
        "/api/v1/markets/generation",
        "/api/v1/plants",
        "/api/v1/plants/leaderboard",
        "/api/v1/plants/{plant_id}",
        "/api/v1/organizations/leaderboard",
        "/api/v1/wind/ritm",
        "/api/v1/weather/provinces",
        "/api/v1/weather/locations/{location_type}/{location_id}",
        "/api/v1/gas/summary",
        "/api/v1/dams/summary",
        "/api/v1/tariffs",
        "/api/v1/europe/comparison",
        "/api/v1/meta/legal",
        "/api/v1/auth/sync",
        "/api/v1/me/favorites",
        "/api/v1/me/alerts",
    }
    assert expected <= paths
    # Response schemas are documented
    for path in ("/api/v1/markets/prices", "/api/v1/plants", "/api/v1/weather/locations/{location_type}/{location_id}"):
        ok_schema = spec["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        assert ok_schema
    assert spec["paths"]["/api/v1/plants/{plant_id}"]["get"]["responses"].get("404") is not None
    assert spec["components"]["securitySchemes"].get("HTTPBearer")


async def test_meta_legal(api_client: AsyncClient) -> None:
    response = await api_client.get("/api/v1/meta/legal")
    assert response.status_code == 200
    body = response.json()
    assert "resmi bağlantılı değildir" in body["disclaimer"].lower() or "resmi bağlantılı değildir" in body["disclaimer"]
    assert "EPDK" in body["independence_statement"] and "EPİAŞ" in body["independence_statement"]
    source_names = {source["name"] for source in body["sources"]}
    assert {"EPİAŞ Şeffaflık Platformu", "EPDK", "TCMB EVDS", "ENTSO-E Transparency Platform"} <= source_names
    assert any("CC BY 4.0" in source["name"] for source in body["sources"])
    assert len(body["data_delays"]) >= 6
    assert set(body["weather_licenses"]) >= {"open_data_grib", "met_norway", "open_meteo_free"}
    assert body["minimum_app_version"] == "1.0.0"
    assert body["privacy_policy_url"].endswith("privacy.html")


# ===========================================================================
# Dashboard & markets
# ===========================================================================
async def test_dashboard_summary_and_redis_cache(api_client: AsyncClient, fake_redis) -> None:
    first = await api_client.get("/api/v1/dashboard/summary")
    assert first.status_code == 200
    body = first.json()
    assert body["disclaimer"]
    prices = body["current_prices"]
    assert prices["ptf_try"] and prices["ptf_try"] > 0
    assert prices["ptf_usd"] and prices["ptf_usd"] > 0
    assert prices["ptf_eur"] and prices["ptf_eur"] > 0
    assert prices["smf_try"] and prices["smf_try"] > 0
    assert prices["system_direction"] in ("deficit", "surplus", "balanced")
    assert prices["gip_aof_try"] is not None and prices["yal_mwh"] is not None
    assert body["tomorrow_ptf"]["hour_count"] == 24
    assert body["tomorrow_ptf"]["average_try"] is not None
    signal = body["market_direction_signal"]
    assert signal["signal"] in ("deficit_risk", "surplus_risk", "balanced")
    assert signal["is_probabilistic"] is True and len(signal["drivers"]) == 3
    assert body["generation_mix_realtime"]["total_mw"] > 0
    assert len(body["generation_mix_realtime"]["items"]) >= 5
    assert body["consumption"]["realtime_mwh"] is not None
    assert body["freshness"]["weather_model_run_utc"] is not None
    assert any(source["name"] == "EPİAŞ Şeffaflık Platformu" for source in body["sources"])

    # Cached in Redis for 60 seconds
    cached = await fake_redis.get("api:dashboard:summary")
    assert cached is not None
    assert 0 < await fake_redis.ttl("api:dashboard:summary") <= 60
    second = await api_client.get("/api/v1/dashboard/summary")
    assert second.status_code == 200
    assert second.json() == body


async def test_market_prices_range_and_validation(api_client: AsyncClient) -> None:
    response = await api_client.get("/api/v1/markets/prices", params={"start": "2026-12-15", "end": "2026-12-15"})
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 24
    assert body["start_utc"].startswith("2026-12-14T21:00:00")
    assert body["end_utc"].startswith("2026-12-15T21:00:00")
    full_row = next(item for item in body["items"] if item["smf_try"] is not None)
    for key in ("ptf_try", "ptf_usd", "ptf_eur", "smf_try", "system_direction", "pos_imbalance_try", "neg_imbalance_try", "gip_aof_try", "yal_mwh", "yat_mwh"):
        assert full_row[key] is not None, key
    # Timestamps are serialized in UTC: 2026-12-14T21:00Z = 15 Dec 00:00 Europe/Istanbul.
    assert datetime.fromisoformat(full_row["timestamp_utc"].replace("Z", "+00:00")) == datetime(2026, 12, 14, 21, 0, tzinfo=UTC)
    assert body["sources"]

    # Default range = last 48h → previous day's 24h + today's 24h + tomorrow's PTF-only 24h depending on window
    default = await api_client.get("/api/v1/markets/prices")
    assert default.status_code == 200
    assert default.json()["count"] >= 24

    # Tomorrow's PTF-only rows exist (published ~14:00) with SMF/imbalance still null
    tomorrow = await api_client.get("/api/v1/markets/prices", params={"start": "2026-12-16", "end": "2026-12-16"})
    assert tomorrow.status_code == 200
    assert tomorrow.json()["count"] == 24
    assert all(item["ptf_try"] is not None and item["smf_try"] is None for item in tomorrow.json()["items"])

    bad = await api_client.get("/api/v1/markets/prices", params={"start": "not-a-date"})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "validation_error"
    inverted = await api_client.get("/api/v1/markets/prices", params={"start": "2026-12-16", "end": "2026-12-15"})
    assert inverted.status_code == 422
    too_wide = await api_client.get("/api/v1/markets/prices", params={"start": "2026-01-01", "end": "2026-12-15"})
    assert too_wide.status_code == 422


async def test_market_generation_realtime_and_uevm(api_client: AsyncClient) -> None:
    realtime = await api_client.get(
        "/api/v1/markets/generation",
        params={"data_type": "realtime", "start": "2026-12-15", "end": "2026-12-15"},
    )
    assert realtime.status_code == 200
    body = realtime.json()
    assert body["data_type"] == "realtime"
    assert "Lisanslı SCADA" in body["label"]
    assert body["count"] == 24 * 9
    assert {item["source_type"] for item in body["items"]} >= {"wind", "solar", "hydro", "natural_gas", "coal", "geothermal", "biomass"}
    assert len(body["consumption"]) == 24
    assert body["consumption"][0]["realtime_mwh"] is not None

    uevm = await api_client.get("/api/v1/markets/generation", params={"data_type": "uevm"})
    assert uevm.status_code == 200
    uevm_body = uevm.json()
    assert "UEVM" in uevm_body["label"] and "lisanssız" in uevm_body["label"]
    assert uevm_body["count"] == 5040
    assert {item["source_type"] for item in uevm_body["items"]} == {"wind", "solar", "hydro", "natural_gas", "coal", "geothermal", "biomass"}

    invalid = await api_client.get("/api/v1/markets/generation", params={"data_type": "monthly"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"


# ===========================================================================
# Plants & organizations
# ===========================================================================
async def _plant_id(api_client: AsyncClient, query: str) -> int:
    response = await api_client.get("/api/v1/plants", params={"q": query})
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1, items
    return int(items[0]["id"])


async def test_plants_list_filters_sorting_and_pagination(api_client: AsyncClient) -> None:
    default = await api_client.get("/api/v1/plants")
    assert default.status_code == 200
    body = default.json()
    assert body["total"] == 22
    assert body["page"] == 1 and body["page_size"] == 20 and body["period"] == "24h"
    assert len(body["items"]) == 20
    generations = [item["total_generation_mwh"] for item in body["items"]]
    assert generations == sorted(generations, reverse=True)
    first = body["items"][0]
    assert first["hour_count"] == 24
    assert 0.0 <= first["avg_capacity_factor_pct"] <= 105.0
    assert first["avg_aic_utilization_pct"] is not None
    assert any(item["has_active_outage"] for item in body["items"])

    page2 = await api_client.get("/api/v1/plants", params={"page": 2, "page_size": 20})
    assert len(page2.json()["items"]) == 2
    assert page2.json()["total"] == 22

    search = await api_client.get("/api/v1/plants", params={"q": "karaburun"})
    assert search.json()["total"] == 1
    karaburun = search.json()["items"][0]
    assert karaburun["name"] == "Karaburun Rüzgar Santrali"
    assert karaburun["province_name"] == "İzmir" and karaburun["district_name"] == "Karaburun"
    assert karaburun["operational_mw"] == 120.0 and karaburun["licensed_mw"] == 150.0
    assert karaburun["fuel_type"] == "wind"

    wind = await api_client.get("/api/v1/plants", params={"fuel_type": "wind", "period": "7d"})
    assert wind.json()["total"] == 5
    assert all(item["fuel_type"] == "wind" for item in wind.json()["items"])
    assert wind.json()["period"] == "7d"
    assert wind.json()["items"][0]["hour_count"] == 24  # only one day of mock data exists even for 7d window

    izmir = await api_client.get("/api/v1/plants", params={"province_id": 35})
    assert izmir.json()["total"] == 2
    assert {item["name"] for item in izmir.json()["items"]} == {"Karaburun Rüzgar Santrali", "Çeşme Rüzgar Santrali"}

    yekdem = await api_client.get("/api/v1/plants", params={"is_yekdem": "true"})
    assert yekdem.json()["total"] == 8

    outage = await api_client.get("/api/v1/plants", params={"has_active_outage": "true"})
    assert outage.json()["total"] == 3
    assert all(item["has_active_outage"] and item["active_outage_mw"] and item["active_outage_mw"] > 0 for item in outage.json()["items"])
    assert {item["epias_plant_id"] for item in outage.json()["items"]} == {"1003", "1010", "1017"}

    healthy = await api_client.get("/api/v1/plants", params={"has_active_outage": "false"})
    assert healthy.json()["total"] == 19

    by_org = await api_client.get("/api/v1/plants", params={"organization": "ege jeotermal"})
    assert by_org.json()["total"] == 2

    by_cf = await api_client.get("/api/v1/plants", params={"sort": "cf_desc", "period": "24h", "page_size": 5})
    cfs = [item["avg_capacity_factor_pct"] for item in by_cf.json()["items"]]
    assert cfs == sorted(cfs, reverse=True)

    by_capacity = await api_client.get("/api/v1/plants", params={"sort": "operational_mw_desc", "page_size": 3})
    capacities = [item["operational_mw"] for item in by_capacity.json()["items"]]
    assert capacities == sorted(capacities, reverse=True)
    assert capacities[0] == 2400.0

    by_name = await api_client.get("/api/v1/plants", params={"sort": "name_asc", "page_size": 3})
    names = [item["name"] for item in by_name.json()["items"]]
    assert names == sorted(names)

    invalid_fuel = await api_client.get("/api/v1/plants", params={"fuel_type": "nuclear"})
    assert invalid_fuel.status_code == 422
    assert invalid_fuel.json()["error"]["code"] == "validation_error"
    invalid_sort = await api_client.get("/api/v1/plants", params={"sort": "random"})
    assert invalid_sort.status_code == 422
    invalid_page = await api_client.get("/api/v1/plants", params={"page": 0})
    assert invalid_page.status_code == 422


async def test_plants_leaderboard_periods_and_filters(api_client: AsyncClient) -> None:
    daily = await api_client.get("/api/v1/plants/leaderboard", params={"period": "24h", "limit": 5})
    assert daily.status_code == 200
    body = daily.json()
    assert body["period"] == "24h" and body["window_hours"] == 24
    assert len(body["items"]) == 5
    assert [item["rank"] for item in body["items"]] == [1, 2, 3, 4, 5]
    assert body["items"][0]["generation_mwh"] >= body["items"][-1]["generation_mwh"]
    assert body["metric"]

    wind = await api_client.get("/api/v1/plants/leaderboard", params={"period": "7d", "fuel_type": "wind", "limit": 10})
    assert wind.status_code == 200
    wind_body = wind.json()
    assert wind_body["window_hours"] == 168
    assert len(wind_body["items"]) == 5
    assert all(item["fuel_type"] == "wind" for item in wind_body["items"])
    assert wind_body["items"][0]["rank"] == 1

    monthly = await api_client.get("/api/v1/plants/leaderboard", params={"period": "30d"})
    assert monthly.status_code == 200 and monthly.json()["window_hours"] == 720

    invalid = await api_client.get("/api/v1/plants/leaderboard", params={"period": "1y"})
    assert invalid.status_code == 422


async def test_plant_detail_series_outages_weather_and_404(api_client: AsyncClient) -> None:
    bandirma_id = await _plant_id(api_client, "Bandırma")
    response = await api_client.get(f"/api/v1/plants/{bandirma_id}", params={"range": "24h"})
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Bandırma Rüzgar Santrali"
    assert body["organization_name"] == "Marmara Enerji Üretim A.Ş."
    assert body["province_name"] == "Balıkesir" and body["district_name"] == "Bandırma"
    assert body["licensed_mw"] == 140.0 and body["operational_mw"] == 100.0
    assert body["range"] == "24h"
    assert len(body["series"]) == 24
    point = body["series"][0]
    for key in ("timestamp_utc", "generation_mwh", "kgup_mwh", "aic_mw", "capacity_factor_pct", "aic_utilization_pct", "kgup_deviation_mwh"):
        assert point[key] is not None, key
    summary = body["summary"]
    assert summary["window_hours"] == 24 and summary["hour_count"] == 24
    assert summary["total_generation_mwh"] > 0
    assert 0 <= summary["avg_capacity_factor_pct"] <= 105
    assert summary["avg_aic_utilization_pct"] is not None
    assert len(body["outages"]) == 1
    assert body["outages"][0]["is_active"] is True
    assert "Plansız Arıza" in body["outages"][0]["fault_type"]
    assert body["outages"][0]["unavailable_mw"] == 35.0
    weather = body["weather_48h"]
    assert weather is not None
    assert weather["location_type"] == "district" and weather["name"] == "Bandırma"
    assert len(weather["items"]) >= 40
    assert weather["max_wind_100m_ms"] is not None and weather["avg_ghi_wm2"] is not None
    assert "capacity_factor" in body["labels"] and "realtime" in body["labels"]

    week = await api_client.get(f"/api/v1/plants/{bandirma_id}", params={"range": "7d"})
    assert week.status_code == 200 and week.json()["range"] == "7d"
    assert len(week.json()["series"]) == 24  # only one day of mock data exists

    missing = await api_client.get("/api/v1/plants/999999")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    bad_range = await api_client.get(f"/api/v1/plants/{bandirma_id}", params={"range": "1y"})
    assert bad_range.status_code == 422


async def test_organizations_leaderboard(api_client: AsyncClient) -> None:
    response = await api_client.get("/api/v1/organizations/leaderboard", params={"range": "24h"})
    assert response.status_code == 200
    body = response.json()
    assert body["period"] == "24h" and body["window_hours"] == 24
    assert body["count"] == 16
    items = body["items"]
    totals = [item["total_generation_mwh"] for item in items]
    assert totals == sorted(totals, reverse=True)
    assert items[0]["rank"] == 1 and items[0]["plant_count"] >= 1 and items[0]["capacity_mw"] > 0
    assert all(0 <= item["avg_capacity_factor_pct"] <= 105 for item in items if item["avg_capacity_factor_pct"] is not None)
    anadolu = next(item for item in items if item["organization_name"] == "Anadolu Güneş Yatırımları A.Ş.")
    assert anadolu["plant_count"] == 2 and anadolu["capacity_mw"] == 1100.0  # Karapınar 1000 + Karatay 100

    week = await api_client.get("/api/v1/organizations/leaderboard", params={"range": "7d", "limit": 3})
    assert week.status_code == 200 and len(week.json()["items"]) == 3 and week.json()["window_hours"] == 168

    invalid = await api_client.get("/api/v1/organizations/leaderboard", params={"range": "1y"})
    assert invalid.status_code == 422


# ===========================================================================
# Wind & weather
# ===========================================================================
async def test_wind_ritm_bands(api_client: AsyncClient) -> None:
    response = await api_client.get("/api/v1/wind/ritm", params={"range": "24h"})
    assert response.status_code == 200
    body = response.json()
    assert body["range"] == "24h" and body["resolution_minutes"] == 10
    assert body["count"] > 150
    assert "RİTM" in body["source"]
    for item in body["items"]:
        assert item["q5_mw"] <= item["q25_mw"] <= item["forecast_mw"] <= item["q75_mw"] <= item["q95_mw"]
    timestamps = [item["timestamp_utc"] for item in body["items"]]
    assert timestamps == sorted(timestamps)
    assert body["last_actual"] is not None and body["latest"] is not None

    longer = await api_client.get("/api/v1/wind/ritm", params={"range": "72h"})
    assert longer.status_code == 200 and longer.json()["count"] > body["count"]
    invalid = await api_client.get("/api/v1/wind/ritm", params={"range": "12h"})
    assert invalid.status_code == 422


async def test_weather_provinces_heat_values_and_cache(api_client: AsyncClient, fake_redis) -> None:
    response = await api_client.get("/api/v1/weather/provinces")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 81
    assert len(body["items"]) == 81
    assert set(body["legend"]) == {"below_cut_in", "low_moderate", "high_productive", "rated_peak", "storm_cut_out"}
    by_name = {item["name"]: item for item in body["items"]}
    ankara = by_name["Ankara"]
    assert ankara["plate_code"] == 6 and ankara["region"] == "İç Anadolu"
    assert ankara["current"]["wind_100m_ms"] is not None
    assert ankara["current"]["wind_120m_ms"] >= ankara["current"]["wind_100m_ms"] >= ankara["current"]["wind_80m_ms"]
    assert 0 <= ankara["current"]["wind_dir_100m_deg"] < 360
    assert ankara["current"]["wind_regime"] in body["legend"]
    assert ankara["peak_24h_wind_100m_ms"] == ankara["heat_value"] and ankara["heat_value"] > 0
    assert ankara["avg_24h_ghi_wm2"] is not None and ankara["avg_24h_ghi_wm2"] >= 0
    assert 0 <= ankara["wind_potential_index"] <= 100
    assert ankara["provider"] == "open_meteo_free" and ankara["model_run_utc"] is not None
    assert all(item["current"] is not None for item in body["items"])
    assert await fake_redis.get("api:weather:provinces") is not None


async def test_weather_location_province_and_on_demand_district(api_client: AsyncClient) -> None:
    province = await api_client.get("/api/v1/weather/locations/province/6", params={"hours": 24})
    assert province.status_code == 200
    body = province.json()
    assert body["location"]["name"] == "Ankara" and body["location"]["location_type"] == "province"
    assert body["hours"] == 24
    assert body["count"] == 24
    assert body["model_run_utc"] is not None and body["provider"] == "open_meteo_free"
    first = body["items"][0]
    for key in ("wind_10m_ms", "wind_80m_ms", "wind_100m_ms", "wind_120m_ms", "wind_dir_100m_deg", "wind_gust_ms", "ghi_wm2", "temp_c", "wind_regime"):
        assert first[key] is not None, key
    assert body["max_wind_100m_ms"] >= first["wind_100m_ms"]
    assert body["wind_potential_index"] is not None and body["storm_warning"] in (True, False)

    # Non-priority district (Adalar, İstanbul — id 1103) has no synced rows → on-demand fetch + cache
    district = await api_client.get("/api/v1/weather/locations/district/1103", params={"hours": 12})
    assert district.status_code == 200
    district_body = district.json()
    assert district_body["location"]["name"] == "Adalar"
    assert district_body["location"]["province_name"] == "İstanbul"
    assert district_body["count"] == 12
    assert district_body["provider"] == "open_meteo_free"
    # Second call is served from cache but still returns 12 rows
    again = await api_client.get("/api/v1/weather/locations/district/1103", params={"hours": 12})
    assert again.status_code == 200 and again.json()["count"] == 12

    capped = await api_client.get("/api/v1/weather/locations/province/6", params={"hours": 500})
    assert capped.status_code == 422
    invalid_hours = await api_client.get("/api/v1/weather/locations/province/6", params={"hours": 0})
    assert invalid_hours.status_code == 422
    missing_province = await api_client.get("/api/v1/weather/locations/province/9999")
    assert missing_province.status_code == 404
    missing_district = await api_client.get("/api/v1/weather/locations/district/999999")
    assert missing_district.status_code == 404
    bad_type = await api_client.get("/api/v1/weather/locations/village/1")
    assert bad_type.status_code == 404


# ===========================================================================
# Macro endpoints
# ===========================================================================
async def test_gas_dams_tariffs_europe(api_client: AsyncClient) -> None:
    gas = await api_client.get("/api/v1/gas/summary", params={"days": 30})
    assert gas.status_code == 200
    gas_body = gas.json()
    assert gas_body["days"] == 30 and gas_body["count"] == 30
    assert gas_body["latest"]["gas_date"] == "2026-12-15"
    assert gas_body["latest"]["grf_try_1000sm3"] > 0 and gas_body["latest"]["grf_usd_1000sm3"] > 0
    assert gas_body["latest"]["storage_stock_sm3"] > 4_000_000_000
    assert gas_body["net_flow_sm3"] == round(gas_body["latest"]["total_entry_sm3"] - gas_body["latest"]["total_exit_sm3"], 2)
    assert [item["gas_date"] for item in gas_body["items"]] == sorted(item["gas_date"] for item in gas_body["items"])
    assert (await api_client.get("/api/v1/gas/summary", params={"days": 0})).status_code == 422

    dams = await api_client.get("/api/v1/dams/summary")
    assert dams.status_code == 200
    dams_body = dams.json()
    assert dams_body["stat_date"] == "2026-12-15" and dams_body["count"] == 10
    assert dams_body["avg_active_fill_pct"] is not None and dams_body["total_inflow_m3s"] > 0
    fills = [item["active_fill_pct"] for item in dams_body["items"]]
    assert fills == sorted(fills, reverse=True)
    keban = next(item for item in dams_body["items"] if "Keban" in item["basin_or_dam_name"])
    assert keban["change_yoy_pp"] == round(keban["active_fill_pct"] - keban["prev_year_fill_pct"], 2)

    tariffs = await api_client.get("/api/v1/tariffs")
    assert tariffs.status_code == 200
    tariff_body = tariffs.json()
    assert tariff_body["effective_from"] == "2026-10-01" and tariff_body["count"] == 8
    assert tariff_body["yekdem_latest"]["period_date"] == "2026-12-01"
    assert tariff_body["yekdem_latest"]["yekbed_try_mwh"] > 0
    assert len(tariff_body["yekdem_history"]) == 2
    assert "EPDK" in tariff_body["disclaimer"]
    residential = await api_client.get("/api/v1/tariffs", params={"consumer_group": "residential"})
    assert residential.status_code == 200 and residential.json()["count"] == 2
    assert all(item["consumer_group"] == "residential" for item in residential.json()["items"])
    assert (await api_client.get("/api/v1/tariffs", params={"consumer_group": "uzayli"})).status_code == 422

    europe = await api_client.get("/api/v1/europe/comparison", params={"days": 7})
    assert europe.status_code == 200
    eu_body = europe.json()
    assert eu_body["days"] == 7 and eu_body["count"] > 140
    averages = eu_body["averages_eur_mwh"]
    for key in ("tr_eur_mwh", "gr_eur_mwh", "bg_eur_mwh", "de_lu_eur_mwh"):
        assert averages[key] is not None and averages[key] > 0, key
    assert eu_body["latest"]["tr_eur_mwh"] is not None and eu_body["latest"]["gr_eur_mwh"] is not None
    assert eu_body["latest"]["flow_gr_mw"] is not None and eu_body["latest"]["flow_bg_mw"] is not None
    assert eu_body["latest_spreads_eur_mwh"]["tr_minus_gr"] == round(
        eu_body["latest"]["tr_eur_mwh"] - eu_body["latest"]["gr_eur_mwh"], 2
    )
    assert eu_body["note"]
    assert (await api_client.get("/api/v1/europe/comparison", params={"days": 0})).status_code == 422


# ===========================================================================
# Auth, favorites & alerts
# ===========================================================================
async def test_me_endpoints_require_valid_token(api_client: AsyncClient) -> None:
    for method, path in (
        ("get", "/api/v1/me/favorites"),
        ("get", "/api/v1/me/alerts"),
        ("post", "/api/v1/auth/sync"),
    ):
        response = await api_client.request(method.upper(), path, json={} if method == "post" else None)
        assert response.status_code == 401, path
        assert response.json()["error"]["code"] == "unauthorized"
        assert response.headers.get("www-authenticate") == "Bearer"

    invalid = await api_client.get("/api/v1/me/favorites", headers=auth("bad-token"))
    assert invalid.status_code == 401
    assert "Geçersiz kimlik token" in invalid.json()["error"]["message"]


async def test_auth_sync_and_favorites_lifecycle(api_client: AsyncClient) -> None:
    sync = await api_client.post("/api/v1/auth/sync", json={"fcm_token": "fcm-abc", "display_name": "Mehmet"}, headers=auth())
    assert sync.status_code == 200
    user = sync.json()
    assert user["firebase_uid"] == "fb-user-1"
    assert user["email"] == "user@example.com"
    assert user["display_name"] == "Mehmet"
    assert user["has_fcm_token"] is True

    empty = await api_client.get("/api/v1/me/favorites", headers=auth())
    assert empty.status_code == 200
    assert empty.json() == {"count": 0, "items": []}

    plant_id = await _plant_id(api_client, "Karaburun")
    created = await api_client.post("/api/v1/me/favorites", json={"entity_type": "plant", "entity_id": plant_id}, headers=auth())
    assert created.status_code == 201
    favorite = created.json()
    assert favorite["entity_type"] == "plant" and favorite["entity_id"] == plant_id
    assert favorite["name"] == "Karaburun Rüzgar Santrali"
    assert "wind" in favorite["detail"] and "Ege Rüzgar" in favorite["detail"]

    # Idempotent create
    again = await api_client.post("/api/v1/me/favorites", json={"entity_type": "plant", "entity_id": plant_id}, headers=auth())
    assert again.status_code == 201

    province = await api_client.post("/api/v1/me/favorites", json={"entity_type": "province", "entity_id": 35}, headers=auth())
    assert province.status_code == 201 and province.json()["name"] == "İzmir" and province.json()["detail"] == "Ege"
    district = await api_client.post("/api/v1/me/favorites", json={"entity_type": "district", "entity_id": 1103}, headers=auth())
    assert district.status_code == 201 and district.json()["name"] == "Adalar" and district.json()["detail"] == "İstanbul"

    missing = await api_client.post("/api/v1/me/favorites", json={"entity_type": "plant", "entity_id": 999999}, headers=auth())
    assert missing.status_code == 404
    bad_type = await api_client.post("/api/v1/me/favorites", json={"entity_type": "city", "entity_id": 1}, headers=auth())
    assert bad_type.status_code == 422

    listing = await api_client.get("/api/v1/me/favorites", headers=auth())
    assert listing.status_code == 200
    body = listing.json()
    assert body["count"] == 3
    assert {(item["entity_type"], item["entity_id"]) for item in body["items"]} == {
        ("plant", plant_id),
        ("province", 35),
        ("district", 1103),
    }

    # Another user has an isolated empty favorites list
    other = await api_client.get("/api/v1/me/favorites", headers=auth("other-token"))
    assert other.status_code == 200 and other.json()["count"] == 0

    deleted = await api_client.delete(f"/api/v1/me/favorites/plant/{plant_id}", headers=auth())
    assert deleted.status_code == 200 and deleted.json() == {"deleted": True}
    assert (await api_client.delete(f"/api/v1/me/favorites/plant/{plant_id}", headers=auth())).status_code == 404
    after = await api_client.get("/api/v1/me/favorites", headers=auth())
    assert after.json()["count"] == 2

    # Sync again updates the token
    resync = await api_client.post("/api/v1/auth/sync", json={"fcm_token": "fcm-xyz"}, headers=auth())
    assert resync.status_code == 200 and resync.json()["has_fcm_token"] is True and resync.json()["id"] == user["id"]


async def test_alerts_crud_validation_and_ownership(api_client: AsyncClient) -> None:
    empty = await api_client.get("/api/v1/me/alerts", headers=auth())
    assert empty.status_code == 200 and empty.json() == {"count": 0, "items": []}

    tomorrow = await api_client.post("/api/v1/me/alerts", json={"alert_type": "ptf_tomorrow_published"}, headers=auth())
    assert tomorrow.status_code == 201
    assert tomorrow.json()["label"] == "Yarınki PTF açıklandığında bildir"
    assert tomorrow.json()["is_enabled"] is True

    ptf_rule = await api_client.post(
        "/api/v1/me/alerts",
        json={"alert_type": "ptf_threshold", "threshold_value": 3000, "operator": "gte"},
        headers=auth(),
    )
    assert ptf_rule.status_code == 201
    ptf_body = ptf_rule.json()
    assert ptf_body["threshold_value"] == 3000.0 and ptf_body["operator"] == "gte"
    assert "PTF ≥ 3000" in ptf_body["label"]

    plant_id = await _plant_id(api_client, "Soma")
    pms_rule = await api_client.post(
        "/api/v1/me/alerts",
        json={"alert_type": "plant_pms_outage", "target_id": plant_id},
        headers=auth(),
    )
    assert pms_rule.status_code == 201
    assert pms_rule.json()["target_type"] == "plant" and pms_rule.json()["target_id"] == plant_id

    wind_rule = await api_client.post(
        "/api/v1/me/alerts",
        json={"alert_type": "wind_threshold", "target_id": 6, "target_type": "province", "threshold_value": 15},
        headers=auth(),
    )
    assert wind_rule.status_code == 201
    assert wind_rule.json()["target_type"] == "province" and "100m rüzgar ≥ 15 m/s" in wind_rule.json()["label"]

    # Validation errors
    assert (
        await api_client.post("/api/v1/me/alerts", json={"alert_type": "ptf_threshold", "threshold_value": 3000}, headers=auth())
    ).status_code == 422
    assert (
        await api_client.post(
            "/api/v1/me/alerts",
            json={"alert_type": "smf_threshold", "threshold_value": -5, "operator": "lt"},
            headers=auth(),
        )
    ).status_code == 422
    assert (
        await api_client.post("/api/v1/me/alerts", json={"alert_type": "plant_pms_outage"}, headers=auth())
    ).status_code == 422
    assert (
        await api_client.post(
            "/api/v1/me/alerts", json={"alert_type": "plant_pms_outage", "target_id": 999999}, headers=auth()
        )
    ).status_code == 404
    assert (
        await api_client.post(
            "/api/v1/me/alerts", json={"alert_type": "wind_threshold", "target_id": 6, "target_type": "plant"}, headers=auth()
        )
    ).status_code == 422
    assert (
        await api_client.post(
            "/api/v1/me/alerts", json={"alert_type": "wind_threshold", "target_id": 999999, "target_type": "district"}, headers=auth()
        )
    ).status_code == 404
    assert (
        await api_client.post("/api/v1/me/alerts", json={"alert_type": "unknown_alert"}, headers=auth())
    ).status_code == 422

    listing = await api_client.get("/api/v1/me/alerts", headers=auth())
    assert listing.status_code == 200 and listing.json()["count"] == 4

    # PATCH: disable + change threshold/operator
    rule_id = ptf_body["id"]
    patched = await api_client.patch(
        f"/api/v1/me/alerts/{rule_id}",
        json={"is_enabled": False, "threshold_value": 3500, "operator": "lte"},
        headers=auth(),
    )
    assert patched.status_code == 200
    patched_body = patched.json()
    assert patched_body["is_enabled"] is False
    assert patched_body["threshold_value"] == 3500.0 and patched_body["operator"] == "lte"
    assert "PTF ≤ 3500" in patched_body["label"]

    invalid_patch = await api_client.patch(f"/api/v1/me/alerts/{rule_id}", json={"threshold_value": -1}, headers=auth())
    assert invalid_patch.status_code == 422

    # Ownership isolation: another user cannot see, patch or delete this alert
    other_list = await api_client.get("/api/v1/me/alerts", headers=auth("other-token"))
    assert other_list.status_code == 200 and other_list.json()["count"] == 0
    assert (await api_client.patch(f"/api/v1/me/alerts/{rule_id}", json={"is_enabled": True}, headers=auth("other-token"))).status_code == 404
    assert (await api_client.delete(f"/api/v1/me/alerts/{rule_id}", headers=auth("other-token"))).status_code == 404

    deleted = await api_client.delete(f"/api/v1/me/alerts/{rule_id}", headers=auth())
    assert deleted.status_code == 200 and deleted.json() == {"deleted": True}
    assert (await api_client.delete(f"/api/v1/me/alerts/{rule_id}", headers=auth())).status_code == 404
    final = await api_client.get("/api/v1/me/alerts", headers=auth())
    assert final.json()["count"] == 3


# ===========================================================================
# Rate limiting
# ===========================================================================
async def test_ip_rate_limit_returns_429_with_error_envelope(api_engine: AsyncEngine, api_settings: Settings) -> None:
    limited_settings = make_api_settings(rate_limit_enabled=True, rate_limit_default="3/minute")
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    app = create_app(limited_settings, engine=api_engine, redis_client=redis, token_verifier=FakeTokenVerifier(), now_fn=lambda: API_NOW_UTC)
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            statuses = []
            for _ in range(4):
                response = await client.get("/api/v1/meta/legal")
                statuses.append(response.status_code)
            assert statuses[:3] == [200, 200, 200]
            assert statuses[3] == 429
            last = await client.get("/api/v1/meta/legal")
            assert last.status_code == 429
            payload = last.json()
            assert payload["error"]["code"] == "rate_limited"
            assert "sınırı" in payload["error"]["message"]
            assert last.headers.get("retry-after") == "60"
            # Health endpoints stay reachable & other paths are limited independently
            assert (await client.get("/api/v1/dams/summary")).status_code == 200
    finally:
        await redis.aclose()


# ===========================================================================
# Phase 7 (v2.0): solar yield (PVGIS) & portfolio simulator
# ===========================================================================
async def test_solar_yield_endpoint_with_cache_and_error_paths(api_client: AsyncClient, api_app, fake_redis) -> None:
    response = await api_client.get("/api/v1/solar/yield/province/42")
    assert response.status_code == 200
    body = response.json()
    assert body["location_type"] == "province" and body["location_id"] == 42
    assert body["name"] == "Konya"
    assert body["peak_power_kwp"] == 1000.0
    assert body["annual_kwh_per_kwp"] == pytest.approx(1650.0)
    assert body["annual_gwh_for_1mw"] == pytest.approx(1.65)
    assert len(body["monthly_gwh_for_1mw"]) == 12 and body["monthly_gwh_for_1mw"][0] == pytest.approx(0.1375)
    assert body["optimal_angle_deg"] == pytest.approx(35.0)
    assert "PVGIS" in body["source"]
    cached = await fake_redis.get("api:solar:yield:province:42")
    assert cached is not None and 0 < await fake_redis.ttl("api:solar:yield:province:42") <= 86400

    district = await api_client.get("/api/v1/solar/yield/district/1103")
    assert district.status_code == 200 and district.json()["name"] == "Adalar"

    assert (await api_client.get("/api/v1/solar/yield/province/9999")).status_code == 404
    assert (await api_client.get("/api/v1/solar/yield/village/1")).status_code == 404

    class FailingPvgis:
        async def estimate_yield(self, *args, **kwargs):
            from app.etl.pvgis_client import PvgisError

            raise PvgisError("zaman aşımı")

    original = api_app.state.pvgis_client
    api_app.state.pvgis_client = FailingPvgis()
    try:
        failed = await api_client.get("/api/v1/solar/yield/province/6")
        assert failed.status_code == 503
    finally:
        api_app.state.pvgis_client = original


async def test_portfolio_simulate_endpoint(api_client: AsyncClient) -> None:
    payload = {
        "positions": [
            {"name": "Karaburun RES", "fuel_type": "wind", "capacity_mw": 120, "forecast_generation_mwh": 240, "actual_generation_mwh": 220, "is_yekdem": False},
            {"name": "Karapınar GES", "fuel_type": "solar", "capacity_mw": 1000, "forecast_generation_mwh": 150, "actual_generation_mwh": 160, "is_yekdem": True},
        ],
        "imbalance_penalty_factor": 1.0,
    }
    response = await api_client.post("/api/v1/portfolio/simulate", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["ptf_avg_try"] > 0 and body["smf_avg_try"] > 0
    assert body["yekbed_try_mwh"] is not None and body["yekbed_try_mwh"] > 0
    assert len(body["positions"]) == 2
    wind, solar = body["positions"]
    assert wind["price_source"] == "PTF" and solar["price_source"] == "YEKBED"
    assert wind["imbalance_cost_try"] > 0 and solar["imbalance_cost_try"] > 0
    expected_net = round(body["total_energy_revenue_try"] - body["total_imbalance_cost_try"], 2)
    assert body["total_net_revenue_try"] == pytest.approx(expected_net, abs=0.02)
    assert "assumptions" in body and body["notes"]

    invalid = await api_client.post("/api/v1/portfolio/simulate", json={"positions": []})
    assert invalid.status_code == 422
    invalid_factor = await api_client.post(
        "/api/v1/portfolio/simulate", json={**payload, "imbalance_penalty_factor": 5.0}
    )
    assert invalid_factor.status_code == 422
