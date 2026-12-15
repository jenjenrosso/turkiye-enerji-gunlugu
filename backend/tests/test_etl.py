"""Phase-1 ETL tests: EPİAŞ client, TCMB, ENTSO-E, EPDK importer, R2 snapshots, mock pipeline."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any

import fakeredis.aioredis
import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.database import create_session_factory
from app.etl.entsoe_client import (
    EntsoeClient,
    parse_flow_xml,
    parse_price_xml,
)
from app.etl.epdk_importer import (
    DEFAULT_EPDK_SAMPLE_PATH,
    DEFAULT_TARIFF_SAMPLE_PATH,
    EpdkImportError,
    EpdkPlantRecord,
    import_epdk_plants,
    import_tariffs,
    import_tariffs_file,
    load_tariff_records,
    match_epdk_records,
    name_similarity,
    parse_epdk_plants_file,
    parse_epdk_plants_rows,
    parse_tariff_json,
)
from app.etl.epias_client import (
    TGT_CACHE_KEY_PREFIX,
    EpiasAuthError,
    EpiasClient,
    EpiasConfigError,
    EpiasError,
    EpiasRateLimitError,
    TokenBucket,
)
from app.etl.jobs import (
    apply_fx_to_market_prices,
    build_context,
    run_full_etl,
    sync_entsoe,
    sync_fx_rates,
)
from app.etl.seed_locations import seed_locations
from app.etl.tcmb_client import (
    ExchangeRatePoint,
    TcmbAuthError,
    TcmbEvdsClient,
    parse_evds_payload,
)
from app.etl.time_utils import TURKEY_TZ, UTC, epias_date_param, extract_timestamp, parse_epias_datetime, to_float
from app.models import (
    DamHydroStat,
    EntsoeSpotPrice,
    EpdkTariff,
    ExchangeRateDaily,
    HourlyConsumption,
    HourlyGenerationBySource,
    HourlyMarketPrice,
    HourlyPlantGeneration,
    NaturalGasDaily,
    PlantOutagePMS,
    PowerPlant,
    WindRitmForecast,
    YekdemUnitCost,
)
from app.services.r2_storage import R2Error, R2Storage, sign_r2_put
from app.services.snapshot import (
    SNAPSHOT_KEYS,
    SnapshotExporter,
    build_dashboard_snapshot,
    build_plants_leaderboard_snapshot,
    build_ritm_latest_snapshot,
)

FIXED_NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def make_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "app_name": "enerji-radar-tr-api",
        "app_env": "test",
        "log_level": "WARNING",
        "database_url": "sqlite+aiosqlite:///:memory:",
        "cors_origins": "",
        "epias_username": "demo-user",
        "epias_password": "demo-pass",
        "epias_cas_url": "https://cas.test/cas/v1/tickets",
        "epias_electricity_base_url": "https://elec.test/electricity-service/v1",
        "epias_natural_gas_base_url": "https://ng.test/natural-gas-service/v1",
        "epias_reporting_base_url": "https://rep.test/reporting-service/v1",
        "epias_rate_limit_per_second": 50.0,
        "epias_max_retries": 3,
        "epias_tgt_ttl_seconds": 6000,
        "epias_request_timeout_seconds": 5.0,
        "tcmb_evds_api_key": "evds-test-key",
        "tcmb_evds_base_url": "https://evds.test/service/evds",
        "entsoe_api_key": "entsoe-test-key",
        "entsoe_base_url": "https://entsoe.test/api",
        "r2_enabled": False,
        "ads_enabled": False,
        "weather_provider": "open_meteo_free",
    }
    base.update(overrides)
    return Settings(**base)


class FakeClock:
    """Deterministic monotonic clock + sleep recorder for rate limiter/backoff tests."""

    def __init__(self, start: float = 100.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 6))
        self.now += seconds


def make_epias_client(
    handler: Any,
    *,
    settings: Settings | None = None,
    redis: Any = None,
    clock: FakeClock | None = None,
    **kwargs: Any,
) -> EpiasClient:
    fake_clock = clock or FakeClock()
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return EpiasClient(
        settings or make_settings(),
        http_client=http_client,
        redis=redis,
        clock=fake_clock.time,
        sleep=fake_clock.sleep,
        random_source=lambda: 0.5,  # deterministic jitter factor = 1.0
        **kwargs,
    )


# ===========================================================================
# Token bucket
# ===========================================================================
async def test_token_bucket_limits_rate_and_waits() -> None:
    clock = FakeClock()
    bucket = TokenBucket(rate_per_second=2.0, burst=2.0, clock=clock.time, sleep=clock.sleep)

    assert await bucket.acquire() == 0.0
    assert await bucket.acquire() == 0.0
    waited = await bucket.acquire()
    assert waited == pytest.approx(0.5)
    assert clock.sleeps == [pytest.approx(0.5)]
    assert await bucket.acquire() == pytest.approx(0.5)
    assert len(clock.sleeps) == 2


async def test_token_bucket_validates_inputs() -> None:
    with pytest.raises(ValueError):
        TokenBucket(rate_per_second=0.0)
    bucket = TokenBucket(rate_per_second=1.0, burst=1.0)
    with pytest.raises(ValueError):
        await bucket.acquire(tokens=2.0)


# ===========================================================================
# EPİAŞ client
# ===========================================================================
async def test_epias_cas_login_tgt_reuse_and_request_shape() -> None:
    calls: dict[str, Any] = {"cas": 0, "api": []}

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://cas.test/cas/v1/tickets":
            calls["cas"] += 1
            assert request.method == "POST"
            assert request.headers["content-type"].startswith("application/x-www-form-urlencoded")
            body = request.content.decode()
            assert "username=demo-user" in body and "password=demo-pass" in body
            return httpx.Response(201, text="TGT-demo-001")
        calls["api"].append(request)
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "date": "2026-07-01T00:00:00+03:00",
                        "hour": "00:00",
                        "price": 4090.67,
                        "priceUsd": 87.87,
                        "priceEur": 77.04,
                    }
                ]
            },
        )

    client = make_epias_client(handler)
    first = await client.fetch_mcp("2026-07-01", "2026-07-01")
    second = await client.fetch_mcp("2026-07-01", "2026-07-01")
    await client.aclose()

    assert calls["cas"] == 1  # TGT reused from memory
    assert len(calls["api"]) == 2
    assert first == second
    assert first[0]["price"] == 4090.67
    api_request = calls["api"][0]
    assert str(api_request.url) == "https://elec.test/electricity-service/v1/markets/dam/data/mcp"
    assert api_request.headers["TGT"] == "TGT-demo-001"
    assert json.loads(api_request.content) == {
        "startDate": "2026-07-01T00:00:00+03:00",
        "endDate": "2026-07-01T00:00:00+03:00",
    }


async def test_epias_tgt_cached_in_redis_and_reused_by_new_client() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    cas_calls = 0

    def first_handler(request: httpx.Request) -> httpx.Response:
        nonlocal cas_calls
        if "cas.test" in str(request.url):
            cas_calls += 1
            return httpx.Response(201, text="TGT-redis-1")
        return httpx.Response(200, json={"items": [{"price": 1}]})

    first_client = make_epias_client(first_handler, redis=redis)
    await first_client.fetch_mcp("2026-07-01", "2026-07-01")
    await first_client.aclose()

    keys = await redis.keys(f"{TGT_CACHE_KEY_PREFIX}*")
    assert len(keys) == 1
    assert await redis.ttl(keys[0]) > 0
    stored = json.loads(await redis.get(keys[0]))
    assert stored["tgt"] == "TGT-redis-1"

    def second_handler(request: httpx.Request) -> httpx.Response:
        if "cas.test" in str(request.url):
            raise AssertionError("CAS should be served from Redis cache, not called again")
        assert request.headers["TGT"] == "TGT-redis-1"
        return httpx.Response(200, json={"items": [{"price": 2}]})

    second_client = make_epias_client(second_handler, redis=redis)
    items = await second_client.fetch_mcp("2026-07-01", "2026-07-01")
    await second_client.aclose()

    assert items[0]["price"] == 2
    assert cas_calls == 1
    await redis.aclose()


async def test_epias_tgt_is_renewed_after_expiry() -> None:
    clock = FakeClock()
    wall = {"now": 1_000_000.0}
    cas_calls = 0
    seen_tgts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal cas_calls
        if "cas.test" in str(request.url):
            cas_calls += 1
            return httpx.Response(201, text=f"TGT-{cas_calls}")
        seen_tgts.append(request.headers["TGT"])
        return httpx.Response(200, json={"items": []})

    client = EpiasClient(
        make_settings(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        clock=clock.time,
        sleep=clock.sleep,
        wall_clock=lambda: wall["now"],
        random_source=lambda: 0.5,
        tgt_ttl_seconds=600,
    )
    await client.fetch_mcp("2026-07-01", "2026-07-01")
    wall["now"] += 500  # still within TTL minus 60s safety margin
    await client.fetch_mcp("2026-07-01", "2026-07-01")
    assert cas_calls == 1

    wall["now"] += 120  # beyond expiry margin → automatic renewal
    await client.fetch_mcp("2026-07-01", "2026-07-01")
    await client.aclose()

    assert cas_calls == 2
    assert seen_tgts == ["TGT-1", "TGT-1", "TGT-2"]


async def test_epias_401_triggers_single_tgt_refresh_and_replay() -> None:
    cas_calls = 0
    api_tgts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal cas_calls
        if "cas.test" in str(request.url):
            cas_calls += 1
            return httpx.Response(201, text=f"TGT-{cas_calls}")
        api_tgts.append(request.headers["TGT"])
        if request.headers["TGT"] == "TGT-1":
            return httpx.Response(401, text="TGT expired")
        return httpx.Response(200, json={"items": [{"price": 42}]})

    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    client = make_epias_client(handler, redis=redis)
    items = await client.fetch_mcp("2026-07-01", "2026-07-01")
    await client.aclose()

    assert items == [{"price": 42}]
    assert cas_calls == 2
    assert api_tgts == ["TGT-1", "TGT-2"]
    keys = await redis.keys(f"{TGT_CACHE_KEY_PREFIX}*")
    assert json.loads(await redis.get(keys[0]))["tgt"] == "TGT-2"
    await redis.aclose()


async def test_epias_persistent_401_raises_auth_error_after_one_retry() -> None:
    cas_calls = 0
    api_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal cas_calls, api_calls
        if "cas.test" in str(request.url):
            cas_calls += 1
            return httpx.Response(201, text=f"TGT-{cas_calls}")
        api_calls += 1
        return httpx.Response(403, text="forbidden")

    client = make_epias_client(handler)
    with pytest.raises(EpiasAuthError):
        await client.fetch_mcp("2026-07-01", "2026-07-01")
    await client.aclose()

    assert cas_calls == 2
    assert api_calls == 2  # original + one replay only


async def test_epias_429_uses_exponential_backoff_and_honours_retry_after() -> None:
    clock = FakeClock()
    state = {"api_calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if "cas.test" in str(request.url):
            return httpx.Response(201, text="TGT-1")
        state["api_calls"] += 1
        if state["api_calls"] == 1:
            return httpx.Response(429, text="rate limited")  # → 0.5s
        if state["api_calls"] == 2:
            return httpx.Response(429, text="rate limited", headers={"Retry-After": "2"})  # → 2s
        return httpx.Response(200, json={"items": [{"ok": True}]})

    client = make_epias_client(handler, clock=clock, backoff_base=0.5, backoff_max=8.0)
    items = await client.fetch_mcp("2026-07-01", "2026-07-01")
    await client.aclose()

    assert items == [{"ok": True}]
    assert state["api_calls"] == 3
    assert clock.sleeps == [pytest.approx(0.5), pytest.approx(2.0)]


async def test_epias_429_exhausts_retries_and_raises_rate_limit_error() -> None:
    clock = FakeClock()
    api_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal api_calls
        if "cas.test" in str(request.url):
            return httpx.Response(201, text="TGT-1")
        api_calls += 1
        return httpx.Response(429, text="rate limited")

    client = make_epias_client(handler, clock=clock, backoff_base=0.5, max_retries=3)
    with pytest.raises(EpiasRateLimitError):
        await client.fetch_mcp("2026-07-01", "2026-07-01")
    await client.aclose()

    assert api_calls == 4  # 1 initial + 3 retries
    assert clock.sleeps == [pytest.approx(0.5), pytest.approx(1.0), pytest.approx(2.0)]


async def test_epias_5xx_is_retried_but_4xx_is_not() -> None:
    clock = FakeClock()
    state = {"api_calls": 0}

    def flaky_handler(request: httpx.Request) -> httpx.Response:
        if "cas.test" in str(request.url):
            return httpx.Response(201, text="TGT-1")
        state["api_calls"] += 1
        if state["api_calls"] == 1:
            return httpx.Response(503, text="service unavailable")
        return httpx.Response(200, json={"items": [{"price": 7}]})

    client = make_epias_client(flaky_handler, clock=clock)
    assert await client.fetch_mcp("2026-07-01", "2026-07-01") == [{"price": 7}]
    assert state["api_calls"] == 2
    assert clock.sleeps == [pytest.approx(0.5)]
    await client.aclose()

    bad_calls = 0

    def bad_request_handler(request: httpx.Request) -> httpx.Response:
        nonlocal bad_calls
        if "cas.test" in str(request.url):
            return httpx.Response(201, text="TGT-1")
        bad_calls += 1
        return httpx.Response(400, text="bad request parameters")

    client2 = make_epias_client(bad_request_handler)
    with pytest.raises(EpiasError, match="HTTP 400"):
        await client2.fetch_mcp("2026-07-01", "2026-07-01")
    await client2.aclose()
    assert bad_calls == 1


async def test_epias_missing_credentials_raise_config_error_without_http() -> None:
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"items": []})

    client = make_epias_client(handler, settings=make_settings(epias_username="", epias_password=""))
    with pytest.raises(EpiasConfigError):
        await client.fetch_mcp("2026-07-01", "2026-07-01")
    await client.aclose()
    assert called is False


async def test_epias_endpoint_urls_and_bodies() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "cas.test" in str(request.url):
            return httpx.Response(201, text="TGT-x")
        requests.append(request)
        return httpx.Response(200, json={"items": []})

    client = make_epias_client(handler)
    await client.fetch_kgup_bulk(date(2026, 7, 1), [733, 734])
    await client.fetch_realtime_generation_bulk(date(2026, 7, 1), [641])
    await client.fetch_ptf_smf_imbalance("2026-07-01", "2026-07-01")
    await client.fetch_ng_daily_reference_price("2026-07-01", "2026-07-01")
    await client.fetch_res_generation_forecast("2026-07-01", "2026-07-01")
    await client.fetch_aic("2026-07-01", "2026-07-01", region="TR1")
    await client.fetch_pms_messages("2026-07-01", "2026-07-01")
    await client.fetch_plant_list("2026-07-01", "2026-07-01")
    await client.fetch_organization_list("2026-07-01", "2026-07-01")
    await client.fetch_generation_realtime("2026-07-01", "2026-07-01")
    await client.fetch_uevm("2026-07-01", "2026-07-01")
    await client.fetch_uecm("2026-07-01", "2026-07-01")
    await client.fetch_load_plan("2026-07-01", "2026-07-01")
    await client.fetch_realtime_consumption("2026-07-01", "2026-07-01")
    await client.fetch_bpm_up("2026-07-01", "2026-07-01")
    await client.fetch_bpm_down("2026-07-01", "2026-07-01")
    await client.fetch_system_direction("2026-07-01", "2026-07-01")
    await client.fetch_smp("2026-07-01", "2026-07-01")
    await client.fetch_wap("2026-07-01", "2026-07-01")
    await client.fetch_yekdem_unit_cost("2026-07-01", "2026-07-01")
    await client.aclose()

    urls = [str(request.url) for request in requests]
    base = "https://elec.test/electricity-service/v1"
    assert urls[0] == f"{base}/generation/data/dpp-bulk"
    assert json.loads(requests[0].content) == {
        "date": "2026-07-01T00:00:00+03:00",
        "uevcbIds": ["733", "734"],
        "region": "TR1",
    }
    assert urls[1] == f"{base}/generation/data/realtime-generation-bulk"
    assert json.loads(requests[1].content)["powerPlantIds"] == ["641"]
    assert urls[2] == "https://rep.test/reporting-service/v1/data/ptf-smf-sdf"
    assert urls[3] == "https://ng.test/natural-gas-service/v1/markets/sgp/data/daily-reference-price"
    assert urls[4] == f"{base}/renewables/data/res-generation-and-forecast"
    assert urls[5] == f"{base}/generation/data/aic"
    assert json.loads(requests[5].content)["region"] == "TR1"
    assert urls[6] == f"{base}/markets/data/market-message-system"
    assert json.loads(requests[6].content)["regionId"] == "1"
    expected_suffixes = [
        "generation/data/powerplant-list-for-date-range",
        "generation/data/organization-list",
        "generation/data/realtime-generation",
        "generation/data/injection-quantity",
        "consumption/data/uecm",
        "consumption/data/load-estimation-plan",
        "consumption/data/realtime-consumption",
        "markets/bpm/data/order-summary-up",
        "markets/bpm/data/order-summary-down",
        "markets/bpm/data/system-direction",
        "markets/bpm/data/system-marginal-price",
        "markets/idm/data/weighted-average-price",
        "renewables/data/unit-cost",
    ]
    assert urls[7:] == [f"{base}/{suffix}" for suffix in expected_suffixes]


async def test_epias_extract_items_variants_and_error_payload() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "cas.test" in str(request.url):
            return httpx.Response(201, text="TGT-x")
        path = request.url.path
        if path.endswith("/mcp"):
            return httpx.Response(200, json=[{"price": 1}])  # bare list
        if path.endswith("/weighted-average-price"):
            return httpx.Response(200, json={"data": [{"wap": 2}]})  # data envelope
        return httpx.Response(200, json={"errors": ["yetkisiz alan"]})

    client = make_epias_client(handler)
    assert await client.fetch_mcp("2026-07-01", "2026-07-01") == [{"price": 1}]
    assert await client.fetch_wap("2026-07-01", "2026-07-01") == [{"wap": 2}]
    with pytest.raises(EpiasError, match="EPİAŞ hata döndürdü"):
        await client.fetch_smp("2026-07-01", "2026-07-01")
    await client.aclose()


# ===========================================================================
# Time & parsing helpers
# ===========================================================================
def test_time_helpers_and_float_parsing() -> None:
    assert epias_date_param(date(2026, 7, 1)) == "2026-07-01T00:00:00+03:00"
    # 22:00 UTC on Dec 14 is 01:00 on Dec 15 in Turkey
    assert epias_date_param(datetime(2026, 12, 14, 22, 0, tzinfo=UTC)) == "2026-12-15T00:00:00+03:00"
    parsed = parse_epias_datetime("2026-07-01T00:00:00+03:00")
    assert parsed == datetime(2026, 6, 30, 21, 0, tzinfo=UTC)
    # Naive timestamps are accepted as Europe/Istanbul market time
    assert parse_epias_datetime("2026-07-01T03:00:00") == datetime(2026, 7, 1, 0, 0, tzinfo=UTC)
    assert parse_epias_datetime("2026-07-01") == datetime(2026, 6, 30, 21, 0, tzinfo=UTC)
    assert to_float("1.234,56") == pytest.approx(1234.56)
    assert to_float("1234,5") == pytest.approx(1234.5)
    assert to_float("1,234.56") == pytest.approx(1234.56)
    assert to_float("Yok") is None
    assert to_float(True) is None
    # Full hour timestamps in "date" win (EPİAŞ pattern: date=00:00+03:00, hour="00:00").
    assert extract_timestamp({"date": "2026-07-01T00:00:00+03:00", "hour": "00:00"}) == datetime(
        2026, 6, 30, 21, 0, tzinfo=UTC
    )
    # Date-only "date" + "HH:MM" hour are combined in Europe/Istanbul time.
    assert extract_timestamp({"date": "2026-07-01", "hour": "05:00"}) == datetime(2026, 7, 1, 2, 0, tzinfo=UTC)
    assert extract_timestamp({"period": "2026-07-01"}) == datetime(2026, 6, 30, 21, 0, tzinfo=UTC)
    assert extract_timestamp({"hour": "2026-07-01T00:00:00+03:00"}) == datetime(2026, 6, 30, 21, 0, tzinfo=UTC)


# ===========================================================================
# TCMB EVDS
# ===========================================================================
def test_parse_evds_payload_handles_turkish_numbers_and_placeholders() -> None:
    payload = {
        "totalCount": 4,
        "items": [
            {"Tarih": "15-12-2026", "TP_DK_USD_A": 43.95, "TP_DK_EUR_A": "51,40"},
            {"Tarih": "14-12-2026", "TP_DK_USD_A": "43,80", "TP_DK_EUR_A": "51,20"},
            {"Tarih": "16-12-2026", "TP_DK_USD_A": "Yok", "TP_DK_EUR_A": "Yok"},
        ],
    }
    points = parse_evds_payload(payload)
    assert [point.rate_date for point in points] == [date(2026, 12, 14), date(2026, 12, 15)]
    assert points[0].usd_try == pytest.approx(43.80)
    assert points[0].eur_try == pytest.approx(51.20)
    assert points[1].usd_try == pytest.approx(43.95)
    assert points[1].eur_try == pytest.approx(51.40)


async def test_tcmb_client_builds_request_with_key_header_and_parses() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("key")
        return httpx.Response(
            200,
            json={"items": [{"Tarih": "15-12-2026", "TP_DK_USD_A": "43,8860", "TP_DK_EUR_A": "51,3730"}]},
        )

    client = TcmbEvdsClient(make_settings(), http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    points = await client.fetch_exchange_rates(date(2026, 12, 1), date(2026, 12, 15))
    await client.aclose()

    assert len(points) == 1
    assert points[0].rate_date == date(2026, 12, 15)
    assert points[0].usd_try == pytest.approx(43.886)
    assert points[0].eur_try == pytest.approx(51.373)
    assert seen["key"] == "evds-test-key"
    assert "/series=TP.DK.USD.A-TP.DK.EUR.A&" in seen["url"]
    assert "startDate=01-12-2026" in seen["url"]
    assert "endDate=15-12-2026" in seen["url"]
    assert "type=json" in seen["url"]


async def test_tcmb_client_without_key_is_gracefully_skipped() -> None:
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(500)

    client = TcmbEvdsClient(
        make_settings(tcmb_evds_api_key=None), http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    assert client.is_configured is False
    assert await client.fetch_exchange_rates(date(2026, 12, 1), date(2026, 12, 15)) == []
    await client.aclose()
    assert called is False


async def test_tcmb_client_403_raises_auth_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="forbidden")

    client = TcmbEvdsClient(make_settings(), http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    with pytest.raises(TcmbAuthError):
        await client.fetch_exchange_rates(date(2026, 12, 1), date(2026, 12, 15))
    await client.aclose()


async def test_fx_sync_updates_ptf_usd_eur_with_turkey_local_date_and_carry_forward(db_engine: AsyncEngine) -> None:
    factory = create_session_factory(db_engine)
    # 2026-12-14 10:00 UTC → TR date 2026-12-14; 2026-12-14 22:00 UTC → TR date 2026-12-15
    dec14_local = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
    dec15_local_early = datetime(2026, 12, 14, 22, 0, tzinfo=UTC)

    class FakeTcmb:
        is_configured = True

        async def fetch_exchange_rates(self, start_date: Any, end_date: Any) -> list[ExchangeRatePoint]:
            return [ExchangeRatePoint(rate_date=date(2026, 12, 15), usd_try=43.8, eur_try=51.2)]

    async with factory() as session:
        session.add_all(
            [
                HourlyMarketPrice(timestamp_utc=dec14_local, ptf_try=4000.0),
                HourlyMarketPrice(timestamp_utc=dec15_local_early, ptf_try=4380.0),
            ]
        )
        session.add(ExchangeRateDaily(rate_date=date(2026, 12, 14), usd_try=40.0, eur_try=50.0))
        await session.commit()

        sync_result = await sync_fx_rates(session, FakeTcmb(), date(2026, 12, 14), date(2026, 12, 15))
        await session.commit()
        assert sync_result.rows == 1
        rates = (await session.execute(select(ExchangeRateDaily).order_by(ExchangeRateDaily.rate_date))).scalars().all()
        assert [(r.rate_date, r.usd_try, r.eur_try) for r in rates] == [
            (date(2026, 12, 14), 40.0, 50.0),
            (date(2026, 12, 15), 43.8, 51.2),
        ]

        conversion = await apply_fx_to_market_prices(session, date(2026, 12, 14), date(2026, 12, 15))
        await session.commit()
        assert conversion.rows == 2

        row_dec14 = (
            await session.execute(select(HourlyMarketPrice).where(HourlyMarketPrice.timestamp_utc == dec14_local))
        ).scalar_one()
        row_dec15 = (
            await session.execute(
                select(HourlyMarketPrice).where(HourlyMarketPrice.timestamp_utc == dec15_local_early)
            )
        ).scalar_one()
        # Dec 14 10:00 UTC → TR Dec 14 → rate 40.0 / 50.0
        assert row_dec14.ptf_usd == pytest.approx(100.0)
        assert row_dec14.ptf_eur == pytest.approx(80.0)
        # Dec 14 22:00 UTC → TR Dec 15 01:00 → rate 43.8 / 51.2
        assert row_dec15.ptf_usd == pytest.approx(100.0)
        assert row_dec15.ptf_eur == pytest.approx(85.5469, abs=1e-3)


async def test_fx_sync_skips_gracefully_without_tcmb_key(db_engine: AsyncEngine) -> None:
    factory = create_session_factory(db_engine)
    client = TcmbEvdsClient(make_settings(tcmb_evds_api_key=None))
    try:
        async with factory() as session:
            result = await sync_fx_rates(session, client, date(2026, 12, 1), date(2026, 12, 15))
        assert result.rows == 0
        assert result.details["skipped"] is True
    finally:
        await client.aclose()


# ===========================================================================
# ENTSO-E
# ===========================================================================
PRICE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Publication_MarketDocument xmlns="urn:iec62325.351:tc57wg16:451-3:publicationdocument:7:3">
  <TimeSeries>
    <curveType>A01</curveType>
    <Period>
      <timeInterval>
        <start>2026-12-14T21:00Z</start>
        <end>2026-12-15T21:00Z</end>
      </timeInterval>
      <resolution>PT60M</resolution>
      <Point><position>1</position><price.amount>95.25</price.amount></Point>
      <Point><position>2</position><price.amount>88.10</price.amount></Point>
    </Period>
  </TimeSeries>
</Publication_MarketDocument>
"""

FLOW_XML = """<?xml version="1.0" encoding="UTF-8"?>
<GL_MarketDocument xmlns="urn:iec62325.351:tc57wg16:451-3:publicationdocument:7:3">
  <TimeSeries>
    <Period>
      <timeInterval>
        <start>2026-12-15T00:00Z</start>
        <end>2026-12-15T02:00Z</end>
      </timeInterval>
      <resolution>PT60M</resolution>
      <Point><position>1</position><quantity>120.5</quantity></Point>
      <Point><position>2</position><quantity>-40.0</quantity></Point>
    </Period>
  </TimeSeries>
</GL_MarketDocument>
"""


def test_entsoe_xml_parsers() -> None:
    prices = parse_price_xml(PRICE_XML, "GR")
    assert len(prices) == 2
    # Period start is 21:00Z (00:00 Istanbul); positions are hourly.
    assert prices[0].country_code == "GR"
    assert prices[0].timestamp_utc == datetime(2026, 12, 14, 21, 0, tzinfo=UTC)
    assert prices[0].price_eur_mwh == pytest.approx(95.25)
    assert prices[1].timestamp_utc == datetime(2026, 12, 14, 22, 0, tzinfo=UTC)
    assert prices[1].price_eur_mwh == pytest.approx(88.10)

    flows = parse_flow_xml(FLOW_XML)
    assert flows == [
        (datetime(2026, 12, 15, 0, 0, tzinfo=UTC), pytest.approx(120.5)),
        (datetime(2026, 12, 15, 1, 0, tzinfo=UTC), pytest.approx(-40.0)),
    ]
    assert parse_price_xml("", "GR") == []
    assert parse_flow_xml("") == []


async def test_entsoe_client_requests_prices_and_flows() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        seen.append(params)
        assert params["securityToken"] == "entsoe-test-key"
        if params["documentType"] == "A44":
            return httpx.Response(200, text=PRICE_XML)
        return httpx.Response(200, text=FLOW_XML)

    client = EntsoeClient(make_settings(), http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    prices = await client.fetch_day_ahead_prices(["GR", "BG", "DE-LU"], date(2026, 12, 15), date(2026, 12, 15))
    flows = await client.fetch_cross_border_flows(["GR", "BG"], date(2026, 12, 15), date(2026, 12, 15))
    await client.aclose()

    assert len(prices) == 6  # 3 countries × 2 points
    assert {p.country_code for p in prices} == {"GR", "BG", "DE-LU"}
    assert len(flows) == 4  # 2 countries × 2 points
    assert {f.country_code for f in flows} == {"GR", "BG"}
    price_requests = [p for p in seen if p["documentType"] == "A44"]
    assert len(price_requests) == 3
    assert price_requests[0]["in_Domain"] == "10YGR-HTSO-----V"
    assert price_requests[0]["periodStart"] == "202612150000"
    assert price_requests[0]["periodEnd"] == "202612160000"
    flow_requests = [p for p in seen if p["documentType"] == "A11"]
    assert flow_requests[0]["out_Domain"] == "10YTR-TEIAS----W"
    assert flow_requests[0]["in_Domain"] == "10YGR-HTSO-----V"


async def test_entsoe_client_without_key_is_gracefully_skipped(db_engine: AsyncEngine) -> None:
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, text=PRICE_XML)

    client = EntsoeClient(
        make_settings(entsoe_api_key=None), http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    assert client.is_configured is False
    assert await client.fetch_day_ahead_prices(["GR"], date(2026, 12, 15), date(2026, 12, 15)) == []
    assert await client.fetch_cross_border_flows(["GR"], date(2026, 12, 15), date(2026, 12, 15)) == []
    await client.aclose()
    assert called is False

    factory = create_session_factory(db_engine)
    async with factory() as session:
        result = await sync_entsoe(session, client, date(2026, 12, 15), date(2026, 12, 15))
    assert result.rows == 0
    assert result.details["skipped"] is True


async def test_entsoe_client_no_data_400_returns_empty() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="no matching data found")

    client = EntsoeClient(make_settings(), http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert await client.fetch_day_ahead_prices(["GR"], date(2026, 12, 15), date(2026, 12, 15)) == []
    await client.aclose()


# ===========================================================================
# R2 storage + snapshots
# ===========================================================================
def test_sign_r2_put_produces_well_formed_sigv4_headers() -> None:
    body = b'{"hello":"world"}'
    now = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    headers = sign_r2_put(
        host="acc123.r2.cloudflarestorage.com",
        bucket="snapshots",
        key="dashboard.json",
        body=body,
        access_key="AKTEST",
        secret_key="secret-test",
        now=now,
        extra_headers={"content-type": "application/json; charset=utf-8", "cache-control": "public, max-age=60"},
    )
    assert "host" not in headers  # httpx sets Host automatically
    assert headers["x-amz-date"] == "20261215T120000Z"
    assert headers["x-amz-content-sha256"] == hashlib.sha256(body).hexdigest()
    authorization = headers["Authorization"]
    assert authorization.startswith("AWS4-HMAC-SHA256 Credential=AKTEST/20261215/auto/s3/aws4_request, ")
    assert "SignedHeaders=cache-control;content-type;host;x-amz-content-sha256;x-amz-date" in authorization
    signature = authorization.rsplit("Signature=", 1)[1]
    assert len(signature) == 64 and all(ch in "0123456789abcdef" for ch in signature)

    # Deterministic for identical input, different for different body/key
    again = sign_r2_put(
        host="acc123.r2.cloudflarestorage.com",
        bucket="snapshots",
        key="dashboard.json",
        body=body,
        access_key="AKTEST",
        secret_key="secret-test",
        now=now,
        extra_headers={"content-type": "application/json; charset=utf-8", "cache-control": "public, max-age=60"},
    )
    assert again["Authorization"] == authorization
    changed = sign_r2_put(
        host="acc123.r2.cloudflarestorage.com",
        bucket="snapshots",
        key="ritm_latest.json",
        body=body,
        access_key="AKTEST",
        secret_key="secret-test",
        now=now,
        extra_headers={"content-type": "application/json; charset=utf-8", "cache-control": "public, max-age=60"},
    )
    assert changed["Authorization"] != authorization


def r2_settings(**overrides: Any) -> Settings:
    base = dict(
        r2_enabled=True,
        r2_account_id="acc123",
        r2_access_key_id="AKTEST",
        r2_secret_access_key="secret-test",
        r2_bucket="snapshots",
        r2_public_base_url="https://cdn.example.com/snapshots",
    )
    base.update(overrides)
    return make_settings(**base)


async def test_r2_storage_uploads_json_with_sigv4() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = request.content
        return httpx.Response(200)

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    storage = R2Storage(r2_settings(), http_client=http_client, now_fn=lambda: FIXED_NOW)
    url = await storage.put_json("dashboard.json", {"market": "TR", "value": 1.5})
    await storage.aclose()

    assert url == "https://cdn.example.com/snapshots/dashboard.json"
    assert captured["method"] == "PUT"
    assert captured["url"] == "https://acc123.r2.cloudflarestorage.com/snapshots/dashboard.json"
    headers = captured["headers"]
    assert headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKTEST/20261215/auto/s3/aws4_request")
    assert headers["x-amz-content-sha256"] == hashlib.sha256(captured["body"]).hexdigest()
    assert headers["cache-control"] == "public, max-age=60"
    assert headers["content-type"].startswith("application/json")
    assert json.loads(captured["body"]) == {"market": "TR", "value": 1.5}


async def test_r2_storage_rejects_when_disabled_and_on_http_error() -> None:
    disabled = R2Storage(make_settings(r2_enabled=False))
    assert disabled.is_configured is False
    with pytest.raises(R2Error):
        await disabled.put_json("dashboard.json", {"a": 1})
    await disabled.aclose()

    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="SignatureDoesNotMatch")

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(failing_handler))
    storage = R2Storage(r2_settings(), http_client=http_client, now_fn=lambda: FIXED_NOW)
    with pytest.raises(R2Error, match="HTTP 403"):
        await storage.put_json("dashboard.json", {"a": 1})
    await storage.aclose()


async def test_snapshot_builders_on_empty_database(db_engine: AsyncEngine) -> None:
    factory = create_session_factory(db_engine)
    async with factory() as session:
        dashboard = await build_dashboard_snapshot(session, as_of_utc=FIXED_NOW)
        leaderboard = await build_plants_leaderboard_snapshot(session, as_of_utc=FIXED_NOW)
        ritm = await build_ritm_latest_snapshot(session, as_of_utc=FIXED_NOW)

    assert dashboard["current_prices"] is None
    assert dashboard["tomorrow_ptf"]["average_try"] is None
    assert dashboard["generation_mix_realtime"]["items"] == []
    assert dashboard["market_direction_signal"]["signal"] == "balanced"
    assert "resmi bağlantılı değildir" in dashboard["disclaimer"]
    assert any(source["name"] == "EPİAŞ Şeffaflık Platformu" for source in dashboard["sources"])
    assert leaderboard["items"] == []
    assert ritm["items"] == [] and ritm["latest"] is None

    exporter = SnapshotExporter(None)
    result = await exporter.export(session, as_of_utc=FIXED_NOW)
    assert sorted(result.files) == sorted(SNAPSHOT_KEYS)
    assert result.uploaded == []
    assert "R2_ENABLED=false" in (result.upload_skipped_reason or "")


async def test_snapshot_exporter_uploads_to_r2_when_enabled(db_engine: AsyncEngine) -> None:
    uploaded_keys: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        uploaded_keys.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200)

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    r2 = R2Storage(r2_settings(), http_client=http_client, now_fn=lambda: FIXED_NOW)
    exporter = SnapshotExporter(r2)
    factory = create_session_factory(db_engine)
    async with factory() as session:
        result = await exporter.export(session, as_of_utc=FIXED_NOW)
    await r2.aclose()

    assert sorted(result.uploaded) == sorted(SNAPSHOT_KEYS)
    assert sorted(uploaded_keys) == sorted(SNAPSHOT_KEYS)
    assert result.upload_skipped_reason is None


# ===========================================================================
# EPDK importer
# ===========================================================================
def test_parse_epdk_sample_csv_and_mwe_preference() -> None:
    records = parse_epdk_plants_file(DEFAULT_EPDK_SAMPLE_PATH)
    assert len(records) == 13
    first = records[0]
    assert first.license_no == "EPDK-MOCK-1001"
    assert first.plant_name == "Karaburun Rüzgar Enerji Santrali"
    assert first.organization_name == "Ege Rüzgar Enerji A.Ş."
    assert first.eic_code == "TR-MOCK-W-1001"
    assert first.province_name == "İzmir" and first.district_name == "Karaburun"
    assert first.fuel_type == "wind"
    assert first.licensed_mw == pytest.approx(150.0)
    assert first.operational_mw == pytest.approx(120.0)
    assert first.is_hybrid is False
    assert first.is_yekdem is True

    # Gebze row has MWm 850/825 vs MWe 800/800 → MWe must be preferred.
    gebze = next(r for r in records if r.license_no == "EPDK-MOCK-1014")
    assert gebze.licensed_mw == pytest.approx(800.0)
    assert gebze.operational_mw == pytest.approx(800.0)
    assert gebze.fuel_type == "natural_gas"

    karatay = next(r for r in records if r.license_no == "EPDK-MOCK-1009")
    assert karatay.is_hybrid is True
    assert karatay.fuel_type == "solar"

    soma = next(r for r in records if r.license_no == "EPDK-MOCK-1017")
    assert soma.fuel_type == "coal"


def test_parse_epdk_excel_with_title_rows(tmp_path) -> None:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["EPDK EPVYS Elektrik Üretim Lisansları — örnek döküm"])
    sheet.append(["Rapor tarihi: 15.12.2026"])
    sheet.append(
        [
            "Lisans No",
            "Tesis Adı",
            "Lisans Sahibi",
            "EIC Kodu",
            "İl",
            "İlçe",
            "Kaynak Türü",
            "Lisans Gücü (MWm)",
            "Lisans Gücü (MWe)",
            "İşletmedeki Güç (MWm)",
            "İşletmedeki Güç (MWe)",
            "Hibrit",
            "YEKDEM",
        ]
    )
    sheet.append(
        ["EPDK-X-1", "Test Rüzgar Santrali", "Test Enerji A.Ş.", "TR-TEST-1", "İzmir", "Çeşme", "Rüzgar", 60, 55, 45, 45, "Hayır", "Evet"]
    )
    sheet.append(
        ["EPDK-X-2", "Test Hibrit GES", "Test Enerji A.Ş.", None, "Konya", "Karatay", "Güneş", 100, 100, 80, 80, "Evet", "Hayır"]
    )
    path = tmp_path / "epvys.xlsx"
    workbook.save(path)

    records = parse_epdk_plants_file(path)
    assert len(records) == 2
    assert records[0].plant_name == "Test Rüzgar Santrali"
    assert records[0].licensed_mw == pytest.approx(55.0)  # MWe preferred
    assert records[0].operational_mw == pytest.approx(45.0)
    assert records[0].is_yekdem is True
    assert records[1].is_hybrid is True
    assert records[1].eic_code is None


def test_parse_epdk_rows_rejects_missing_header() -> None:
    with pytest.raises(EpdkImportError, match="Başlık satırı"):
        parse_epdk_plants_rows([["Sütun A", "Sütun B"], ["1", "2"]])


def test_name_similarity_and_matching_rules() -> None:
    assert name_similarity("Çeşme Rüzgar Santrali", "Çeşme Rüzgar Santrali") == 1.0
    assert name_similarity("Çeşme Rüzgar Enerji Santrali (RES)", "Çeşme Rüzgar Santrali") >= 0.86
    # Unit letter differences must not be treated as the same plant.
    assert name_similarity("Soma Termik Santrali A", "Soma Termik Santrali B") < 0.86

    plants = [
        PowerPlant(id=1, name="Çeşme Rüzgar Santrali", short_name="Çeşme RES", fuel_type="wind", eic_code="TR-EIC-1"),
        PowerPlant(id=2, name="Soma Termik Santrali A", short_name="Soma A", fuel_type="coal", eic_code="TR-EIC-2"),
        PowerPlant(id=3, name="Karatay Hibrit Güneş Santrali", short_name="Karatay Hibrit", fuel_type="solar", eic_code="TR-EIC-3"),
    ]
    records = [
        EpdkPlantRecord(row_no=2, plant_name="Ege Rüzgar Tesisi", eic_code="TR-EIC-1", fuel_type="wind"),  # EIC match
        EpdkPlantRecord(row_no=3, plant_name="Çeşme Rüzgar Enerji Santrali (RES)", fuel_type="wind"),  # fuzzy
        EpdkPlantRecord(row_no=4, plant_name="Karatay Hibrit Güneş Santrali", fuel_type="solar"),  # exact name
        EpdkPlantRecord(row_no=5, plant_name="Soma Termik Santrali B", fuel_type="coal"),  # different unit → unmatched
        EpdkPlantRecord(row_no=6, plant_name="İzmir Güneş Santrali", eic_code="TR-EIC-3", fuel_type="solar"),  # EIC beats name
        EpdkPlantRecord(row_no=7, plant_name="Bilinmeyen Rüzgar Santrali", eic_code="TR-EIC-999", fuel_type="wind"),
    ]
    results = match_epdk_records(records, plants, threshold=0.86)
    assert results[0].method == "eic" and results[0].plant_id == 1
    assert results[1].method == "fuzzy_name" and results[1].plant_id == 1 and results[1].score >= 0.86
    assert results[2].method == "exact_name" and results[2].plant_id == 3
    assert results[3].plant_id is None and results[3].reason is not None
    assert results[3].best_candidate == "Soma Termik Santrali A"
    assert results[4].method == "eic" and results[4].plant_id == 3
    assert results[5].plant_id is None and results[5].best_candidate == "Çeşme Rüzgar Santrali"


async def test_import_epdk_plants_updates_matches_and_writes_unmatched_report(
    db_engine: AsyncEngine, tmp_path
) -> None:
    await seed_locations(db_engine)
    factory = create_session_factory(db_engine)
    async with factory() as session:
        session.add_all(
            [
                PowerPlant(epias_plant_id="1001", name="Karaburun Rüzgar Santrali", fuel_type="wind", eic_code="TR-MOCK-W-1001", is_active=True),
                PowerPlant(epias_plant_id="1002", name="Çeşme Rüzgar Santrali", short_name="Çeşme RES", fuel_type="wind", is_active=True),
                PowerPlant(epias_plant_id="1009", name="Karatay Hibrit Güneş Santrali", fuel_type="solar", is_active=True),
            ]
        )
        await session.commit()

        records = [
            EpdkPlantRecord(
                row_no=2,
                plant_name="Karaburun Rüzgar Enerji Santrali (EIC)",
                license_no="EPDK-MOCK-1001",
                organization_name="Ege Rüzgar Enerji A.Ş.",
                eic_code="TR-MOCK-W-1001",
                province_name="İzmir",
                district_name="Karaburun",
                fuel_raw="Rüzgar",
                fuel_type="wind",
                licensed_mw=150.0,
                operational_mw=120.0,
                is_hybrid=False,
                is_yekdem=True,
            ),
            EpdkPlantRecord(
                row_no=3,
                plant_name="Çeşme Rüzgar Enerji Santrali (RES)",
                license_no="EPDK-MOCK-1002",
                fuel_type="wind",
                licensed_mw=90.0,
                operational_mw=90.0,
                is_yekdem=True,
            ),
            EpdkPlantRecord(
                row_no=4,
                plant_name="Karatay Hibrit Güneş Santrali",
                license_no="EPDK-MOCK-1009",
                fuel_type="solar",
                licensed_mw=120.0,
                operational_mw=100.0,
                is_hybrid=True,
            ),
            EpdkPlantRecord(
                row_no=5,
                plant_name="Örnek Lisanssız Rüzgar Tesisi",
                license_no="EPDK-MOCK-9001",
                eic_code="TR-MOCK-X-9999",
                fuel_type="wind",
                licensed_mw=40.0,
                operational_mw=40.0,
            ),
        ]
        report_file = tmp_path / "unmatched.csv"
        report = await import_epdk_plants(session, records, report_path=report_file)
        await session.commit()

        assert report.total_records == 4
        assert report.matched == 3
        assert report.unmatched == 1
        assert report.created == 0
        assert report.eic_matches == 1 and report.name_matches == 2
        assert report.report_path == str(report_file)

        plants = {p.epias_plant_id: p for p in (await session.execute(select(PowerPlant))).scalars().all()}
        karaburun = plants["1001"]
        assert karaburun.epdk_license_no == "EPDK-MOCK-1001"
        assert karaburun.licensed_mw == pytest.approx(150.0)
        assert karaburun.operational_mw == pytest.approx(120.0)
        assert karaburun.is_yekdem is True
        assert karaburun.province_id == 35  # İzmir plate code
        assert karaburun.district_id is not None
        assert karaburun.lat is not None and karaburun.lon is not None

        cesme = plants["1002"]
        assert cesme.epdk_license_no == "EPDK-MOCK-1002"
        assert cesme.operational_mw == pytest.approx(90.0)
        assert plants["1009"].is_hybrid is True
        assert len(plants) == 3  # unmatched records are NOT created by default

        content = report_file.read_text(encoding="utf-8-sig")
        lines = [line for line in content.splitlines() if line.strip()]
        assert lines[0].startswith("row_no;license_no;plant_name;")
        assert len(lines) == 2
        assert "Örnek Lisanssız Rüzgar Tesisi" in lines[1]
        assert "EPDK-MOCK-9001" in lines[1]

        # Re-running the importer is idempotent.
        report_again = await import_epdk_plants(session, records, report_path=report_file)
        await session.commit()
        assert report_again.matched == 3 and report_again.unmatched == 1
        assert (await session.execute(select(func.count()).select_from(PowerPlant))).scalar_one() == 3


async def test_import_epdk_dry_run_and_create_unmatched(db_engine: AsyncEngine) -> None:
    await seed_locations(db_engine)
    factory = create_session_factory(db_engine)
    async with factory() as session:
        session.add(PowerPlant(epias_plant_id="1002", name="Çeşme Rüzgar Santrali", short_name="Çeşme RES", fuel_type="wind"))
        await session.commit()
        records = [
            EpdkPlantRecord(row_no=2, plant_name="Çeşme Rüzgar Enerji Santrali", license_no="L-1", fuel_type="wind", operational_mw=88.0),
            EpdkPlantRecord(
                row_no=3,
                plant_name="Yeni Lisanslı Güneş Tesisi",
                license_no="L-2",
                eic_code="TR-NEW-1",
                province_name="Konya",
                district_name="Karapınar",
                fuel_type="solar",
                licensed_mw=50.0,
                operational_mw=45.0,
                is_yekdem=True,
            ),
        ]
        dry = await import_epdk_plants(session, records, dry_run=True, create_unmatched=True)
        await session.commit()
        assert dry.matched == 1 and dry.unmatched == 1 and dry.created == 0
        plants = (await session.execute(select(PowerPlant))).scalars().all()
        assert len(plants) == 1 and plants[0].operational_mw is None

        real = await import_epdk_plants(session, records, create_unmatched=True)
        await session.commit()
        assert real.matched == 1 and real.created == 1
        plants = (await session.execute(select(PowerPlant))).scalars().all()
        assert len(plants) == 2
        created = next(p for p in plants if p.eic_code == "TR-NEW-1")
        assert created.epias_plant_id is None
        assert created.epdk_license_no == "L-2"
        assert created.operational_mw == pytest.approx(45.0)
        assert created.province_id == 42  # Konya
        assert created.lat is not None


def test_tariff_sample_json_and_csv_aliases(tmp_path) -> None:
    records = load_tariff_records(DEFAULT_TARIFF_SAMPLE_PATH)
    assert len(records) == 8
    residential_single = next(r for r in records if r.consumer_group == "residential" and r.time_type == "single")
    assert residential_single.effective_from == date(2026, 10, 1)
    assert residential_single.total_kr_kwh == pytest.approx(3.80)
    assert residential_single.voltage_level == "low"

    csv_path = tmp_path / "tariffs.csv"
    csv_path.write_text(
        "Yürürlük Tarihi;Abone Grubu;Gerilim Seviyesi;Zaman Tipi;Enerji Bedeli;Dağıtım Bedeli;Toplam\n"
        "2026-11-01;Mesken;low;Tek Zamanlı;2,50;1,30;\n"
        "2026-11-01;Sanayi;medium;Üç Zamanlı;2,60;0,70;3,30\n",
        encoding="utf-8",
    )
    csv_records = load_tariff_records(csv_path)
    assert len(csv_records) == 2
    assert csv_records[0].consumer_group == "residential"
    assert csv_records[0].time_type == "single"
    assert csv_records[0].total_kr_kwh == pytest.approx(3.80)  # computed 2.50 + 1.30
    assert csv_records[1].consumer_group == "industrial"
    assert csv_records[1].time_type == "triple"
    assert csv_records[1].total_kr_kwh == pytest.approx(3.30)

    with pytest.raises(EpdkImportError):
        parse_tariff_json(
            {"effective_from": "2026-10-01", "tariffs": [{"consumer_group": "uzaylı", "voltage_level": "low", "time_type": "single", "total_kr_kwh": 1}]}
        )


async def test_import_tariffs_is_idempotent(db_engine: AsyncEngine) -> None:
    factory = create_session_factory(db_engine)
    async with factory() as session:
        loaded, written = await import_tariffs_file(session, DEFAULT_TARIFF_SAMPLE_PATH)
        await session.commit()
        assert loaded == 8 and written == 8
        loaded2, written2 = await import_tariffs_file(session, DEFAULT_TARIFF_SAMPLE_PATH)
        await session.commit()
        assert loaded2 == 8 and written2 == 8
        total = (await session.execute(select(func.count()).select_from(EpdkTariff))).scalar_one()
        assert total == 8
        row = (
            await session.execute(
                select(EpdkTariff).where(
                    EpdkTariff.consumer_group == "industrial",
                    EpdkTariff.time_type == "triple",
                )
            )
        ).scalar_one()
        assert row.total_kr_kwh == pytest.approx(3.32)
        assert row.source_url and "epdk.gov.tr" in row.source_url

        # Direct import of parsed records (dry_run reports count only)
        from app.etl.epdk_importer import load_tariff_records

        records = load_tariff_records(DEFAULT_TARIFF_SAMPLE_PATH)
        assert await import_tariffs(session, records, dry_run=True) == 8


# ===========================================================================
# Partial market sync (15-minute DGP job) & parser edge cases
# ===========================================================================
async def test_partial_dgp_sync_preserves_existing_ptf_and_fx_columns(db_engine: AsyncEngine) -> None:
    from app.etl.jobs import sync_market_prices
    from app.etl.mock_data import MockEpiasSource

    factory = create_session_factory(db_engine)
    reference_now = datetime(2026, 12, 15, 23, 59, tzinfo=TURKEY_TZ)
    context_source = MockEpiasSource(now=reference_now)
    day = date(2026, 12, 15)

    async with factory() as session:
        session.add(
            HourlyMarketPrice(
                timestamp_utc=datetime(2026, 12, 15, 7, 0, tzinfo=UTC),  # 10:00 TRT
                ptf_try=4000.0,
                ptf_usd=91.3242,
                ptf_eur=78.125,
                gip_aof_try=4010.0,
                is_finalized=True,
            )
        )
        await session.commit()

        result = await sync_market_prices(
            session, context_source, day, include_dam=False, include_idm=False, now=reference_now
        )
        await session.commit()
        assert result.rows == 24

        session.expire_all()
        row = (
            await session.execute(
                select(HourlyMarketPrice).where(HourlyMarketPrice.timestamp_utc == datetime(2026, 12, 15, 7, 0, tzinfo=UTC))
            )
        ).scalar_one()
        # Existing DAM/IDM/FX values survive a DGP-only refresh…
        assert row.ptf_try == pytest.approx(4000.0)
        assert row.ptf_usd == pytest.approx(91.3242)
        assert row.ptf_eur == pytest.approx(78.125)
        assert row.gip_aof_try == pytest.approx(4010.0)
        assert row.is_finalized is True
        # …while DGP fields are filled from the source.
        assert row.smf_try is not None and row.smf_try > 0
        assert row.system_direction in ("deficit", "surplus", "balanced")
        assert row.pos_imbalance_try is not None and row.neg_imbalance_try is not None
        assert row.yal_mwh is not None and row.yat_mwh is not None


async def test_sync_entsoe_merges_prices_and_flows_from_dataclass_points(db_engine: AsyncEngine) -> None:
    from app.etl.entsoe_client import EntsoeFlowPoint, EntsoePricePoint

    class FakeEntsoe:
        is_configured = True

        async def fetch_day_ahead_prices(self, country_codes, start_date, end_date):
            return [
                EntsoePricePoint("GR", datetime(2026, 12, 15, 10, 0, tzinfo=UTC), 95.5),
                EntsoePricePoint("DE-LU", datetime(2026, 12, 15, 10, 0, tzinfo=UTC), 84.2),
            ]

        async def fetch_cross_border_flows(self, country_codes, start_date, end_date):
            return [EntsoeFlowPoint("GR", datetime(2026, 12, 15, 10, 0, tzinfo=UTC), 120.0)]

    factory = create_session_factory(db_engine)
    async with factory() as session:
        result = await sync_entsoe(session, FakeEntsoe(), date(2026, 12, 15), date(2026, 12, 15))
        await session.commit()
        assert result.rows == 2
        rows = {
            row.country_code: row
            for row in (await session.execute(select(EntsoeSpotPrice))).scalars().all()
        }
        assert rows["GR"].price_eur_mwh == pytest.approx(95.5)
        assert rows["GR"].cross_border_flow_mw == pytest.approx(120.0)
        assert rows["DE-LU"].price_eur_mwh == pytest.approx(84.2)
        assert rows["DE-LU"].cross_border_flow_mw is None

        # A flow-only refresh must not wipe existing prices.
        class FlowOnlyEntsoe(FakeEntsoe):
            async def fetch_day_ahead_prices(self, country_codes, start_date, end_date):
                return []

        await sync_entsoe(session, FlowOnlyEntsoe(), date(2026, 12, 15), date(2026, 12, 15))
        await session.commit()
        session.expire_all()
        gr = (
            await session.execute(select(EntsoeSpotPrice).where(EntsoeSpotPrice.country_code == "GR"))
        ).scalar_one()
        assert gr.price_eur_mwh == pytest.approx(95.5)
        assert gr.cross_border_flow_mw == pytest.approx(120.0)


# ===========================================================================
# Mock ETL pipeline end-to-end
# ===========================================================================
async def test_full_mock_etl_populates_every_table_and_is_idempotent(db_engine: AsyncEngine) -> None:
    await seed_locations(db_engine)
    reference_now = datetime(2026, 12, 15, 23, 59, tzinfo=TURKEY_TZ)
    context = build_context(mock=True, now=reference_now)

    summary = await run_full_etl(db_engine, context, target_dates=[date(2026, 12, 15)])
    assert summary["status"] == "ok", summary["errors"]
    assert summary["error_count"] == 0
    assert summary["mock"] is True
    assert summary["target_dates"] == ["2026-12-15"]
    assert summary["task_count"] >= 18
    assert context.kgup_wind_avg_mw is not None and context.kgup_wind_avg_mw > 0

    factory = create_session_factory(db_engine)
    async with factory() as session:
        counts = {
            "plants": (await session.execute(select(func.count()).select_from(PowerPlant))).scalar_one(),
            "outages": (await session.execute(select(func.count()).select_from(PlantOutagePMS))).scalar_one(),
            "prices": (await session.execute(select(func.count()).select_from(HourlyMarketPrice))).scalar_one(),
            "gen_source": (await session.execute(select(func.count()).select_from(HourlyGenerationBySource))).scalar_one(),
            "consumption": (await session.execute(select(func.count()).select_from(HourlyConsumption))).scalar_one(),
            "plant_gen": (await session.execute(select(func.count()).select_from(HourlyPlantGeneration))).scalar_one(),
            "ritm": (await session.execute(select(func.count()).select_from(WindRitmForecast))).scalar_one(),
            "gas": (await session.execute(select(func.count()).select_from(NaturalGasDaily))).scalar_one(),
            "dams": (await session.execute(select(func.count()).select_from(DamHydroStat))).scalar_one(),
            "tariffs": (await session.execute(select(func.count()).select_from(EpdkTariff))).scalar_one(),
            "entsoe": (await session.execute(select(func.count()).select_from(EntsoeSpotPrice))).scalar_one(),
            "fx": (await session.execute(select(func.count()).select_from(ExchangeRateDaily))).scalar_one(),
            "yekdem": (await session.execute(select(func.count()).select_from(YekdemUnitCost))).scalar_one(),
        }
    assert counts == {
        "plants": 22,
        "outages": 3,
        "prices": 48,  # 24h reference day + 24h tomorrow PTF (DAM only)
        "gen_source": 24 * 9 + 720 * 7,  # 24h realtime × 9 sources + 720h UEVM × 7 sources
        "consumption": 24,
        "plant_gen": 22 * 24,
        "ritm": 432,  # 3 days × 144 ten-minute points
        "gas": 30,
        "dams": 10,
        "tariffs": 8,
        "entsoe": 7 * 24 * 3,  # 7 days × 24h × (GR, BG, DE-LU)
        "fx": 30,
        "yekdem": 2,
    }

    async with factory() as session:
        # --- Market prices + FX conversion --------------------------------
        price_rows = (
            await session.execute(select(HourlyMarketPrice).order_by(HourlyMarketPrice.timestamp_utc.asc()))
        ).scalars().all()
        ref_hours = [row for row in price_rows if row.smf_try is not None]
        assert len(ref_hours) == 24
        assert len(price_rows) == 48
        sample = ref_hours[10]
        assert sample.ptf_try and sample.ptf_try > 0
        assert sample.ptf_usd and sample.ptf_usd > 0
        assert sample.ptf_eur and sample.ptf_eur > 0
        assert sample.smf_try and sample.smf_try > 0
        assert sample.system_direction in ("deficit", "surplus", "balanced")
        assert sample.gip_aof_try and sample.gip_aof_try > 0
        assert sample.pos_imbalance_try and sample.neg_imbalance_try
        assert sample.yal_mwh is not None and sample.yat_mwh is not None
        assert sample.is_finalized is True  # 10:00 UTC hour is older than 2h before 20:59 UTC
        # FX conversion consistency (PTF USD = PTF TRY / that day's USD/TRY rate)
        local_day = sample.timestamp_utc.replace(tzinfo=TURKEY_TZ) if sample.timestamp_utc.tzinfo is None else sample.timestamp_utc.astimezone(TURKEY_TZ)
        rate = (
            await session.execute(select(ExchangeRateDaily).where(ExchangeRateDaily.rate_date == local_day.date()))
        ).scalar_one()
        assert sample.ptf_usd == pytest.approx(sample.ptf_try / rate.usd_try, rel=1e-4)
        assert sample.ptf_eur == pytest.approx(sample.ptf_try / rate.eur_try, rel=1e-4)
        # Tomorrow PTF only (no SMF/imbalance yet)
        tomorrow_rows = [row for row in price_rows if row.smf_try is None]
        assert len(tomorrow_rows) == 24
        assert all(row.ptf_try is not None for row in tomorrow_rows)

        # --- Plant master + EPDK enrichment --------------------------------
        plants = {p.epias_plant_id: p for p in (await session.execute(select(PowerPlant))).scalars().all()}
        assert len(plants) == 22
        karaburun = plants["1001"]
        assert karaburun.epdk_license_no == "EPDK-MOCK-1001"
        assert karaburun.uevcb_id == "5001"
        assert karaburun.operational_mw == pytest.approx(120.0)
        assert karaburun.province_id == 35 and karaburun.district_id is not None
        assert plants["1009"].is_hybrid is True
        assert plants["1014"].fuel_type == "natural_gas"
        assert plants["1019"].fuel_type == "geothermal"
        assert plants["1021"].fuel_type == "biomass"
        assert all(p.operational_mw is not None for p in plants.values())

        # --- Plant generation metrics --------------------------------------
        gen_rows = (
            await session.execute(select(HourlyPlantGeneration))
        ).scalars().all()
        assert all(row.capacity_factor_pct is not None for row in gen_rows)
        assert all(0.0 <= row.capacity_factor_pct <= 105.0 for row in gen_rows)
        assert all(row.aic_utilization_pct is not None and row.aic_utilization_pct >= 0 for row in gen_rows)
        assert all(row.kgup_deviation_mwh is not None for row in gen_rows)
        assert max(row.capacity_factor_pct for row in gen_rows) > 60.0
        solar_plant = plants["1005"]
        solar_rows = [r for r in gen_rows if r.power_plant_id == solar_plant.id]
        assert min(r.capacity_factor_pct for r in solar_rows) == 0.0  # night hours
        assert max(r.capacity_factor_pct for r in solar_rows) > 40.0
        # Capacity factor denominator is operational MW: verify one row directly.
        sample_gen = next(r for r in solar_rows if r.generation_mwh and r.generation_mwh > 0)
        assert sample_gen.capacity_factor_pct == pytest.approx(
            min(105.0, sample_gen.generation_mwh / solar_plant.operational_mw * 100.0), abs=1e-3
        )

        # --- PMS outages ----------------------------------------------------
        outages = (await session.execute(select(PlantOutagePMS))).scalars().all()
        assert len(outages) == 3
        assert all(outage.power_plant_id is not None for outage in outages)
        assert {outage.fault_type for outage in outages} >= {"Plansız Arıza"}
        assert sum(1 for outage in outages if outage.is_active) == 3

        # --- Generation by source: realtime + UEVM -------------------------
        realtime_sources = set(
            (
                await session.execute(
                    select(HourlyGenerationBySource.source_type)
                    .where(HourlyGenerationBySource.data_type == "realtime")
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        uevm_sources = set(
            (
                await session.execute(
                    select(HourlyGenerationBySource.source_type)
                    .where(HourlyGenerationBySource.data_type == "uevm")
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        assert {"wind", "solar", "hydro", "natural_gas", "coal", "geothermal", "biomass"} <= realtime_sources
        assert {"wind", "solar", "hydro", "natural_gas", "coal", "geothermal", "biomass"} == uevm_sources

        # --- RİTM bands ordering -------------------------------------------
        ritm_rows = (await session.execute(select(WindRitmForecast))).scalars().all()
        for row in ritm_rows:
            assert row.q5_mw <= row.q25_mw <= row.forecast_mw <= row.q75_mw <= row.q95_mw
            assert row.actual_mw is not None and row.actual_mw >= 0

        # --- Consumption ----------------------------------------------------
        consumption = (await session.execute(select(HourlyConsumption))).scalars().all()
        assert len(consumption) == 24
        assert all(row.realtime_mwh and row.load_forecast_mwh and row.uecm_mwh for row in consumption)

        # --- Natural gas aggregation (entry/exit/stock summed per day) ------
        latest_gas = (
            await session.execute(select(NaturalGasDaily).order_by(NaturalGasDaily.gas_date.desc()).limit(1))
        ).scalar_one()
        assert latest_gas.gas_date == date(2026, 12, 15)
        assert latest_gas.grf_try_1000sm3 and latest_gas.grf_try_1000sm3 > 0
        assert latest_gas.grf_usd_1000sm3 and latest_gas.grf_usd_1000sm3 > 0
        assert latest_gas.trade_volume_sm3 and latest_gas.trade_volume_sm3 > 0
        assert latest_gas.total_entry_sm3 and 70_000_000 < latest_gas.total_entry_sm3 < 130_000_000
        assert latest_gas.total_exit_sm3 and 70_000_000 < latest_gas.total_exit_sm3 < 130_000_000
        assert latest_gas.storage_stock_sm3 and latest_gas.storage_stock_sm3 > 4_000_000_000

        # --- Dams -----------------------------------------------------------
        dams = (await session.execute(select(DamHydroStat))).scalars().all()
        assert len(dams) == 10
        assert all(0 <= dam.active_fill_pct <= 100 for dam in dams)
        assert all(dam.inflow_m3s is not None and dam.energy_equivalent_gwh is not None for dam in dams)
        assert all(dam.prev_year_fill_pct is not None for dam in dams)

        # --- ENTSO-E --------------------------------------------------------
        entsoe_rows = (await session.execute(select(EntsoeSpotPrice))).scalars().all()
        assert {row.country_code for row in entsoe_rows} == {"GR", "BG", "DE-LU"}
        assert all(row.price_eur_mwh and row.price_eur_mwh > 0 for row in entsoe_rows)
        gr_rows = [row for row in entsoe_rows if row.country_code == "GR"]
        assert all(row.cross_border_flow_mw is not None for row in gr_rows)
        de_rows = [row for row in entsoe_rows if row.country_code == "DE-LU"]
        assert all(row.cross_border_flow_mw is None for row in de_rows)

        # --- Snapshots on populated data -----------------------------------
        exporter = SnapshotExporter(None)
        files = await exporter.build_all(session, as_of_utc=context.now_utc, kgup_wind_mw=context.kgup_wind_avg_mw)
        dashboard = files["dashboard.json"]
        assert dashboard["current_prices"] is not None
        assert dashboard["tomorrow_ptf"]["hour_count"] == 24
        assert dashboard["tomorrow_ptf"]["average_try"] is not None
        assert dashboard["market_direction_signal"]["signal"] in ("deficit_risk", "surplus_risk", "balanced")
        assert len(dashboard["market_direction_signal"]["drivers"]) == 3
        assert dashboard["generation_mix_realtime"]["total_mw"] > 0
        assert len(dashboard["generation_mix_realtime"]["items"]) >= 5
        assert dashboard["consumption"]["realtime_mwh"] is not None
        leaderboard = files["plants_leaderboard.json"]
        assert len(leaderboard["items"]) == 22
        assert leaderboard["items"][0]["rank"] == 1
        assert leaderboard["items"][0]["generation_mwh"] >= leaderboard["items"][-1]["generation_mwh"]
        assert any(item["has_active_outage"] for item in leaderboard["items"])
        ritm_snapshot = files["ritm_latest.json"]
        assert len(ritm_snapshot["items"]) > 100
        assert ritm_snapshot["latest"] is not None

    # Snapshot results recorded in the summary
    snapshot_items = [item for item in summary["results"] if item["task"] == "snapshots"]
    assert len(snapshot_items) == 1
    assert sorted(snapshot_items[0]["details"]["files"]) == sorted(SNAPSHOT_KEYS)
    assert snapshot_items[0]["details"]["uploaded"] == []

    # --- Idempotency: a second full run must not duplicate rows -------------
    context2 = build_context(mock=True, now=reference_now)
    summary2 = await run_full_etl(db_engine, context2, target_dates=[date(2026, 12, 15)])
    assert summary2["status"] == "ok", summary2["errors"]
    factory = create_session_factory(db_engine)
    async with factory() as session:
        for model, expected in (
            (PowerPlant, 22),
            (PlantOutagePMS, 3),
            (HourlyMarketPrice, 48),
            (HourlyGenerationBySource, 24 * 9 + 720 * 7),
            (HourlyConsumption, 24),
            (HourlyPlantGeneration, 528),
            (WindRitmForecast, 432),
            (NaturalGasDaily, 30),
            (DamHydroStat, 10),
            (EpdkTariff, 8),
            (EntsoeSpotPrice, 504),
            (ExchangeRateDaily, 30),
            (YekdemUnitCost, 2),
        ):
            actual = (await session.execute(select(func.count()).select_from(model))).scalar_one()
            assert actual == expected, f"{model.__name__}: {actual} != {expected}"
