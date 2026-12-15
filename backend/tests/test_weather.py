"""Phase-2 weather tests: wind math, regime classification, licence guard, providers, GRIB & sync."""

from __future__ import annotations

import json
import math
import os
from datetime import datetime, timedelta
from typing import Any

import httpx
import numpy as np
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.database import create_session_factory
from app.etl.seed_locations import seed_locations
from app.etl.time_utils import TURKEY_TZ, UTC
from app.etl.weather import (
    BaseWeatherProvider,
    GeoPoint,
    MetNorwayProvider,
    MockWeatherProvider,
    OpenMeteoFreeProvider,
    WeatherLicenseError,
    WeatherProviderError,
    build_weather_provider,
    classify_wind_regime,
    resolve_weather_provider_name,
    weighted_wind_potential_index,
    wind_direction_from_uv,
    wind_potential_factor,
    wind_speed_from_uv,
)
from app.etl.weather.base import extrapolate_wind_speed
from app.etl.weather.ecmwf_icon_gfs import (
    OpenDataGribProvider as GribProvider,
    bilinear_interpolate,
    bilinear_interpolate_points,
    decode_grib_message,
    make_synthetic_grib_field,
)
from app.etl.weather.sync import ensure_location_forecast, load_weather_locations, sync_weather_forecasts
from app.models import WeatherForecast

FIXED_NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
FIXED_NOW_TR = datetime(2026, 12, 15, 23, 59, tzinfo=TURKEY_TZ)


def make_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "app_env": "test",
        "log_level": "WARNING",
        "database_url": "sqlite+aiosqlite:///:memory:",
        "ads_enabled": False,
        "weather_provider": "open_meteo_free",
        "weather_max_hours": 168,
        "weather_cache_ttl_hours": 6,
        "weather_http_timeout_seconds": 5.0,
        "open_meteo_base_url": "https://open-meteo.test/v1/forecast",
        "met_norway_base_url": "https://met.test/locationforecast/2.0/compact",
        "met_norway_user_agent": "enerji-radar-tr-test/1.0 (test@example.invalid)",
        "ecmwf_open_data_base_url": "https://ecmwf.test/forecasts",
    }
    base.update(overrides)
    return Settings(**base)


def make_provider(provider_cls: type[BaseWeatherProvider], handler: Any, *, settings: Settings | None = None, **kwargs: Any) -> Any:
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return provider_cls(settings or make_settings(), http_client=http_client, now_fn=lambda: FIXED_NOW, **kwargs)


# ===========================================================================
# Wind-energy math & classifications
# ===========================================================================
@pytest.mark.parametrize(
    ("speed", "expected"),
    [
        (None, None),
        (0.0, "below_cut_in"),
        (2.99, "below_cut_in"),
        (3.0, "low_moderate"),
        (6.99, "low_moderate"),
        (7.0, "high_productive"),
        (10.99, "high_productive"),
        (11.0, "rated_peak"),
        (24.99, "rated_peak"),
        (25.0, "storm_cut_out"),
        (38.5, "storm_cut_out"),
    ],
)
def test_wind_regime_classification(speed: float | None, expected: str | None) -> None:
    assert classify_wind_regime(speed) == expected


def test_uv_to_speed_and_direction() -> None:
    assert wind_speed_from_uv(3.0, 4.0) == pytest.approx(5.0)
    # Wind blowing towards the north (v > 0) comes from the south → 180°.
    assert wind_direction_from_uv(0.0, 1.0) == pytest.approx(180.0)
    # Wind blowing towards the east (u > 0) comes from the west → 270°.
    assert wind_direction_from_uv(1.0, 0.0) == pytest.approx(270.0)
    # u = v = 1 → wind from south-west → 225°.
    assert wind_direction_from_uv(1.0, 1.0) == pytest.approx(225.0)
    # Result is always within [0, 360).
    for u, v in [(0, -1), (-1, 0), (-1, -1), (8, 6)]:
        direction = wind_direction_from_uv(float(u), float(v))
        assert 0.0 <= direction < 360.0


def test_wind_profile_extrapolation() -> None:
    assert extrapolate_wind_speed(10.0, 100.0, 120.0) == pytest.approx(10.0 * (1.2**0.143))
    assert extrapolate_wind_speed(10.0, 100.0, 10.0) == pytest.approx(10.0 * (0.1**0.143))
    assert extrapolate_wind_speed(0.0, 100.0, 120.0) == pytest.approx(0.0)
    assert extrapolate_wind_speed(None, 100.0, 120.0) is None
    assert extrapolate_wind_speed(10.0, 0.0, 120.0) is None
    assert extrapolate_wind_speed(10.0, 100.0, 120.0, alpha=0.2) == pytest.approx(10.0 * (1.2**0.2))


def test_wind_potential_factor_and_weighted_index() -> None:
    assert wind_potential_factor(None) == 0.0
    assert wind_potential_factor(0.0) == 0.0
    assert wind_potential_factor(2.9) == 0.0
    assert wind_potential_factor(11.0) == 1.0
    assert wind_potential_factor(18.0) == 1.0
    assert wind_potential_factor(24.9) == 1.0
    assert wind_potential_factor(25.0) == 0.0  # storm cut-out
    mid = wind_potential_factor(7.0)
    assert mid == pytest.approx((7.0**3 - 3.0**3) / (11.0**3 - 3.0**3))
    # 1 hour below cut-in, 1 hour rated, 1 hour storm, 1 missing → 100/3
    index = weighted_wind_potential_index([2.0, 15.0, 27.0, None])
    assert index == pytest.approx(33.3)
    assert weighted_wind_potential_index([]) == 0.0
    assert weighted_wind_potential_index([None, None]) == 0.0


# ===========================================================================
# Licence guard
# ===========================================================================
def test_open_meteo_free_blocked_when_ads_enabled(caplog) -> None:
    settings = make_settings(ads_enabled=True, weather_provider="open_meteo_free")
    with pytest.raises(WeatherLicenseError, match="ADS_ENABLED=true"):
        OpenMeteoFreeProvider(settings)

    with caplog.at_level("ERROR"):
        effective = resolve_weather_provider_name(settings)
    assert effective == "met_norway"
    assert any("LİSANS KORUMASI" in record.message for record in caplog.records)

    provider = build_weather_provider(settings)
    assert isinstance(provider, MetNorwayProvider)


def test_provider_factory_selects_requested_provider_and_allows_non_commercial_open_meteo() -> None:
    open_meteo = build_weather_provider(make_settings(ads_enabled=False, weather_provider="open_meteo_free"))
    assert isinstance(open_meteo, OpenMeteoFreeProvider)

    grib = build_weather_provider(make_settings(ads_enabled=True, weather_provider="open_data_grib"))
    assert isinstance(grib, GribProvider)

    norway = build_weather_provider(make_settings(ads_enabled=True, weather_provider="met_norway"))
    assert isinstance(norway, MetNorwayProvider)
    assert resolve_weather_provider_name(make_settings(ads_enabled=False, weather_provider="open_meteo_free")) == "open_meteo_free"


# ===========================================================================
# Open-Meteo free provider
# ===========================================================================
async def test_open_meteo_provider_batches_locations_and_parses_fields() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["params"] = dict(request.url.params)
        # Two locations requested → Open-Meteo returns a JSON array in the same order.
        times = [
            "2026-12-15T09:00",
            "2026-12-15T10:00",
            "2026-12-15T11:00",
            "2026-12-15T12:00",
        ]
        hourly_a = {
            "time": times,
            "temperature_2m": [2.0, 2.5, 3.0, 12.0],
            "wind_speed_10m": [2.0, 2.5, 3.0, 4.0],
            "wind_speed_80m": [5.0, 5.5, 6.0, 7.0],
            "wind_speed_100m": [5.5, 6.0, 6.5, 7.5],
            "wind_speed_120m": [5.9, 6.4, 6.9, 8.0],
            "wind_direction_100m": [350.0, 360.0, 45.0, 200.0],
            "wind_gusts_10m": [4.0, 5.0, 6.0, 11.0],
            "shortwave_radiation": [0.0, 0.0, 10.0, 420.0],
        }
        hourly_b = {
            "time": times,
            "temperature_2m": [5.0, 5.5, 6.0, 15.0],
            "wind_speed_10m": [3.0, 3.5, 4.0, 5.0],
            "wind_speed_80m": [8.0, 8.5, 9.0, 10.0],
            "wind_speed_100m": [9.0, 9.5, 10.0, 24.0],
            "wind_speed_120m": [9.5, 10.0, 10.5, 25.0],
            "wind_direction_100m": [10.0, 20.0, 30.0, 40.0],
            "wind_gusts_10m": [6.0, 6.5, 7.0, 30.0],
            "shortwave_radiation": [0.0, 0.0, 20.0, 500.0],
        }
        return httpx.Response(200, json=[{"hourly": hourly_a}, {"hourly": hourly_b}])

    provider = make_provider(OpenMeteoFreeProvider, handler)
    locations = [
        GeoPoint("province", 1, "Ankara", 39.93, 32.85),
        GeoPoint("province", 2, "İzmir", 38.42, 27.13),
    ]
    records = await provider.fetch_forecasts(locations, hours=3)

    params = captured["params"]
    assert captured["url"].startswith("https://open-meteo.test/v1/forecast")
    assert params["windspeed_unit"] == "ms"
    assert params["timezone"] == "GMT"
    assert params["latitude"].count(",") == 1 and params["longitude"].count(",") == 1
    for variable in ("wind_speed_100m", "wind_speed_120m", "wind_direction_100m", "shortwave_radiation", "wind_gusts_10m"):
        assert variable in params["hourly"]

    # Only the next 3 hours from 10:00 UTC (10:00 is the current hour, 11:00–13:00 kept).
    assert len(records) == 6
    first = next(r for r in records if r.location_id == 1 and r.forecast_for_utc == datetime(2026, 12, 15, 10, 0, tzinfo=UTC))
    assert first.provider == "open_meteo_free"
    assert first.model_run_utc == datetime(2026, 12, 15, 6, 0, tzinfo=UTC)  # 6-hourly run bucket
    assert first.wind_100m_ms == pytest.approx(6.0)
    assert first.wind_120m_ms == pytest.approx(6.4)
    assert first.wind_10m_ms == pytest.approx(2.5)
    assert first.wind_dir_100m_deg == pytest.approx(0.0)  # 360° normalised to 0°
    assert first.wind_regime == "low_moderate"
    assert first.ghi_wm2 == pytest.approx(0.0)
    assert first.temp_c == pytest.approx(2.5)

    last_b = next(r for r in records if r.location_id == 2 and r.forecast_for_utc == datetime(2026, 12, 15, 12, 0, tzinfo=UTC))
    assert last_b.wind_100m_ms == pytest.approx(24.0)
    assert last_b.wind_120m_ms == pytest.approx(25.0)
    assert last_b.wind_regime == "rated_peak"
    assert last_b.ghi_wm2 == pytest.approx(500.0)
    assert last_b.temp_c == pytest.approx(15.0)


async def test_open_meteo_provider_raises_on_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="Latitude must be in range of -90 to 90")

    provider = make_provider(OpenMeteoFreeProvider, handler, max_retries=0)
    with pytest.raises(WeatherProviderError, match="HTTP 400"):
        await provider.fetch_forecasts([GeoPoint("province", 1, "Ankara", 39.93, 32.85)], hours=3)


# ===========================================================================
# MET Norway provider
# ===========================================================================
def _met_norway_payload() -> dict[str, Any]:
    base = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
    timeseries = []
    for offset in (-2, 1, 2, 3):
        timestamp = base + timedelta(hours=offset)
        timeseries.append(
            {
                "time": timestamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "data": {
                    "instant": {
                        "details": {
                            "air_temperature": 6.5 + offset,
                            "wind_speed": 5.0,
                            "wind_from_direction": 350.0,
                            "wind_speed_of_gust": 8.0,
                        }
                    }
                },
            }
        )
    return {
        "properties": {
            "meta": {"updated_at": "2026-12-15T09:30:00Z"},
            "timeseries": timeseries,
        }
    }


async def test_met_norway_provider_extrapolates_profile_and_uses_if_modified_since() -> None:
    calls: list[dict[str, Any]] = []
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        calls.append({key.lower(): value for key, value in request.headers.items()})
        if state["calls"] == 1:
            assert "if-modified-since" not in {k.lower() for k in request.headers}
            return httpx.Response(200, json=_met_norway_payload(), headers={"Last-Modified": "Tue, 15 Dec 2026 09:35:00 GMT"})
        assert request.headers.get("If-Modified-Since") == "Tue, 15 Dec 2026 09:35:00 GMT"
        return httpx.Response(304)

    provider = make_provider(MetNorwayProvider, handler)
    location = GeoPoint("province", 6, "Ankara", 39.9334, 32.8597)
    first = await provider.fetch_forecasts([location], hours=4)
    second = await provider.fetch_forecasts([location], hours=4)

    assert len(first) == 3  # offsets +1, +2, +3 (past entry filtered out)
    assert len(second) == 3  # served from cache after 304
    assert state["calls"] == 2
    assert calls[0]["user-agent"] == "enerji-radar-tr-test/1.0 (test@example.invalid)"
    record = first[0]
    assert record.provider == "met_norway"
    assert record.model_run_utc == datetime(2026, 12, 15, 9, 30, tzinfo=UTC)
    assert record.forecast_for_utc == datetime(2026, 12, 15, 11, 0, tzinfo=UTC)
    assert record.wind_10m_ms == pytest.approx(5.0)
    assert record.wind_100m_ms == pytest.approx(round(5.0 * (10.0**0.143), 3))
    assert record.wind_120m_ms == pytest.approx(round(5.0 * (12.0**0.143), 3))
    assert record.wind_dir_100m_deg == pytest.approx(350.0)
    assert record.wind_gust_ms == pytest.approx(8.0)
    assert record.ghi_wm2 is None
    assert record.temp_c == pytest.approx(7.5)
    assert record.wind_regime == "low_moderate"
    assert second[0].wind_100m_ms == pytest.approx(record.wind_100m_ms)


# ===========================================================================
# GRIB: schedules, runs, interpolation, decoding & provider
# ===========================================================================
def _make_grib2(
    values: np.ndarray,
    *,
    discipline: int = 0,
    category: int = 2,
    number: int = 2,
    level_type: str = "heightAboveGround",
    level: int = 100,
    step: int = 0,
    lat_first: float = 42.0,
    lon_first: float = 26.0,
    d_lat: float = -1.0,
    d_lon: float = 1.0,
    short_name: str | None = None,
) -> bytes:
    eccodes = pytest.importorskip("eccodes")
    array = np.asarray(values, dtype=np.float64)
    nj, ni = array.shape
    gid = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    try:
        eccodes.codes_set(gid, "discipline", discipline)
        if short_name:
            eccodes.codes_set(gid, "shortName", short_name)
        else:
            eccodes.codes_set(gid, "parameterCategory", category)
            eccodes.codes_set(gid, "parameterNumber", number)
        eccodes.codes_set(gid, "typeOfLevel", level_type)
        eccodes.codes_set(gid, "level", level)
        eccodes.codes_set(gid, "Ni", ni)
        eccodes.codes_set(gid, "Nj", nj)
        eccodes.codes_set(gid, "iDirectionIncrementInDegrees", abs(d_lon))
        eccodes.codes_set(gid, "jDirectionIncrementInDegrees", abs(d_lat))
        eccodes.codes_set(gid, "latitudeOfFirstGridPointInDegrees", lat_first)
        eccodes.codes_set(gid, "longitudeOfFirstGridPointInDegrees", lon_first)
        eccodes.codes_set(gid, "latitudeOfLastGridPointInDegrees", lat_first + d_lat * (nj - 1))
        eccodes.codes_set(gid, "longitudeOfLastGridPointInDegrees", lon_first + d_lon * (ni - 1))
        eccodes.codes_set(gid, "dataDate", 20261215)
        eccodes.codes_set(gid, "dataTime", 0)
        eccodes.codes_set(gid, "step", step)
        eccodes.codes_set(gid, "packingType", "grid_simple")
        eccodes.codes_set_values(gid, array.ravel())
        return bytes(eccodes.codes_get_message(gid))
    finally:
        eccodes.codes_release(gid)


_PARAM_SPECS: dict[str, dict[str, Any]] = {
    "100u": {"category": 2, "number": 2, "level_type": "heightAboveGround", "level": 100},
    "100v": {"category": 2, "number": 3, "level_type": "heightAboveGround", "level": 100},
    "2t": {"category": 0, "number": 0, "level_type": "heightAboveGround", "level": 2},
    "ssrd": {"category": 4, "number": 7, "level_type": "surface", "level": 0},
    "10fg": {"short_name": "10fg", "level_type": "heightAboveGround", "level": 10},
}


def test_grib_step_schedule_and_candidate_runs() -> None:
    schedule_168 = GribProvider.step_schedule(168)
    steps = [item["step"] for item in schedule_168]
    assert steps[:4] == [0, 3, 6, 9]
    assert steps[48] == 144  # 3-hourly up to 144 h (49 items)
    assert steps[49:] == [150, 156, 162, 168]
    assert all(item["interval_hours"] == 3 for item in schedule_168[:49])
    assert all(item["interval_hours"] == 6 for item in schedule_168[49:])
    assert [item["step"] for item in GribProvider.step_schedule(7)] == [0, 3, 6]
    assert [item["step"] for item in GribProvider.step_schedule(1)] == [0]

    runs = GribProvider.candidate_runs(FIXED_NOW)  # 10:00 UTC → 00Z run is available
    assert runs[0] == datetime(2026, 12, 15, 0, 0, tzinfo=UTC)
    assert runs[1] == datetime(2026, 12, 14, 18, 0, tzinfo=UTC)
    assert len(runs) == 4
    early = GribProvider.candidate_runs(datetime(2026, 12, 15, 5, 0, tzinfo=UTC))  # 00Z not yet ready
    assert early[0] == datetime(2026, 12, 14, 18, 0, tzinfo=UTC)


def test_grib_index_parsing_and_entry_selection() -> None:
    text = "\n".join(
        [
            json.dumps({"param": "100u", "step": "0", "levtype": "sfc", "_offset": 0, "_length": 100}),
            json.dumps({"param": "100u", "step": "0", "levtype": "pl", "_offset": 200, "_length": 50}),
            json.dumps({"param": "2t", "step": "3", "levtype": "sfc", "_offset": 300, "_length": 80}),
            "not-json",
        ]
    )
    entries = GribProvider.parse_index(text)
    assert len(entries) == 3
    chosen = GribProvider.find_entry(entries, "100u", 0)
    assert chosen is not None and chosen["levtype"] == "sfc" and chosen["_offset"] == 0
    assert GribProvider.find_entry(entries, "2t", 3)["_length"] == 80
    assert GribProvider.find_entry(entries, "100v", 0) is None


def test_grib_bilinear_interpolation_descending_lat_and_longitude_wrap() -> None:
    values = np.array(
        [
            [10.0, 20.0, 30.0, 40.0],  # lat 42, lon 26..29
            [5.0, 15.0, 25.0, 35.0],  # lat 41
            [0.0, 10.0, 20.0, 30.0],  # lat 40
        ]
    )
    field = make_synthetic_grib_field(short_name="100u", values=values, lat_first=42.0, lon_first=26.0, di=1.0, dj=-1.0)
    result = bilinear_interpolate_points(field, [41.5, 42.0, 40.0, 41.0], [27.5, 26.0, 29.0, 27.5])
    assert result[0] == pytest.approx(22.5)  # centre between 15, 25, 10, 20
    assert result[1] == pytest.approx(10.0)
    assert result[2] == pytest.approx(30.0)
    assert result[3] == pytest.approx(20.0)
    assert bilinear_interpolate(field, 41.5, 27.5) == pytest.approx(22.5)

    # Longitude wrap: grid 0..3°E, query 359.5°E is halfway between 3° (30) and 0° (0).
    wrap_values = np.array([[0.0, 10.0, 20.0, 30.0], [0.0, 10.0, 20.0, 30.0]])
    wrap_field = make_synthetic_grib_field(short_name="t", values=wrap_values, lat_first=40.0, lon_first=0.0, di=1.0, dj=1.0)
    assert bilinear_interpolate(wrap_field, 40.5, 359.5) == pytest.approx(15.0)
    assert bilinear_interpolate(wrap_field, 40.5, 1.25) == pytest.approx(12.5)

    # NaN corners propagate to NaN → scalar helper returns None.
    nan_values = values.copy()
    nan_values[0, 0] = np.nan
    nan_field = make_synthetic_grib_field(short_name="100u", values=nan_values, lat_first=42.0, lon_first=26.0, di=1.0, dj=-1.0)
    assert bilinear_interpolate(nan_field, 41.9, 26.1) is None
    assert bilinear_interpolate(nan_field, 41.5, 27.5) == pytest.approx(22.5)  # unaffected cell


def test_ecmwf_style_grid_layout_with_lon_180_start() -> None:
    # ECMWF IFS 0.25° grid starts at lat=+90 (descending) and lon=180 going east (wraps at 360).
    lats = [90.0 - 0.25 * i for i in range(721)]
    lons = [(180.0 + 0.25 * j) % 360.0 for j in range(1440)]
    values = np.zeros((721, 1440), dtype=np.float64)
    # Fill with a smooth test pattern: value = lat + (lon/100)
    values[:] = np.array(lats)[:, None] + np.array(lons)[None, :] / 100.0
    field = make_synthetic_grib_field(short_name="100u", values=values, lat_first=90.0, lon_first=180.0, di=0.25, dj=-0.25)
    # Ankara (39.93, 32.85) and a point just west of Greenwich (51.5, -0.1 → 359.9E)
    result = bilinear_interpolate_points(field, [39.93, 51.5], [32.85, -0.1])
    assert result[0] == pytest.approx(39.93 + 32.85 / 100.0, abs=0.01)
    # Longitude wraps from 359.75°E (value 3.5975) to 0° (value 0) with fraction 0.6.
    assert result[1] == pytest.approx(51.5 + (0.4 * 3.5975 + 0.6 * 0.0), abs=0.01)


def test_decode_real_grib2_message_with_eccodes_and_interpolate() -> None:
    pytest.importorskip("eccodes")
    values = np.array(
        [
            [10.0, 20.0, 30.0, 40.0],
            [5.0, 15.0, 25.0, 35.0],
            [0.0, 10.0, 20.0, 30.0],
        ]
    )
    message = _make_grib2(values, step=3)
    field = decode_grib_message(message)
    assert field.short_name == "100u"
    assert (field.ni, field.nj) == (4, 3)
    assert field.lat_first == pytest.approx(42.0)
    assert field.lat_last == pytest.approx(40.0)
    assert field.lon_first == pytest.approx(26.0)
    assert field.step == 3
    assert field.level == pytest.approx(100.0)
    assert field.values.shape == (3, 4)
    assert bilinear_interpolate(field, 41.5, 27.5) == pytest.approx(22.5)

    with pytest.raises(WeatherProviderError):
        decode_grib_message(b"not a grib message")


async def test_open_data_grib_provider_range_fetch_decode_and_derive_records() -> None:
    pytest.importorskip("eccodes")
    hours_requested = 6
    shape = (3, 4)  # lat 42,41,40 × lon 26,27,28,29
    fields_by_step: dict[int, dict[str, np.ndarray]] = {
        0: {
            "100u": np.full(shape, 8.0),
            "100v": np.full(shape, 6.0),
            "2t": np.full(shape, 290.15),
            "10fg": np.full(shape, 15.0),
        },
        3: {
            "100u": np.full(shape, 8.0),
            "100v": np.full(shape, 6.0),
            "2t": np.full(shape, 290.15),
            "ssrd": np.full(shape, 500.0 * 3 * 3600),  # 500 W/m² over 3 hours
            "10fg": np.full(shape, 15.0),
        },
    }

    blobs: dict[int, bytes] = {}
    indexes: dict[int, str] = {}
    for step, param_values in fields_by_step.items():
        blob = b""
        lines = []
        for param, values in param_values.items():
            spec = _PARAM_SPECS[param]
            message = _make_grib2(
                values,
                category=spec.get("category", 0),
                number=spec.get("number", 0),
                level_type=spec["level_type"],
                level=spec["level"],
                short_name=spec.get("short_name"),
                step=step,
            )
            lines.append(
                json.dumps(
                    {
                        "param": param,
                        "step": str(step),
                        "levtype": "sfc",
                        "_offset": len(blob),
                        "_length": len(message),
                    }
                )
            )
            blob += message
        blobs[step] = blob
        indexes[step] = "\n".join(lines) + "\n"

    requests_log: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        requests_log.append(path)
        if path.endswith(".index"):
            filename = path.rsplit("/", 1)[-1]
            step = int(filename.split("-")[1].rstrip("h"))
            if step not in indexes:
                return httpx.Response(404, text="not found")
            return httpx.Response(200, text=indexes[step])
        if path.endswith(".grib2"):
            filename = path.rsplit("/", 1)[-1]
            step = int(filename.split("-")[1].rstrip("h"))
            range_header = request.headers.get("Range", "")
            start_text, end_text = range_header.replace("bytes=", "").split("-")
            start, end = int(start_text), int(end_text)
            return httpx.Response(206, content=blobs[step][start : end + 1])
        return httpx.Response(404)

    provider = make_provider(GribProvider, handler, max_retries=0)
    locations = [
        GeoPoint("province", 1, "Ankara", 41.5, 27.5),
        GeoPoint("district", 2, "Test İlçe", 40.5, 28.0),
    ]
    records = await provider.fetch_forecasts(locations, hours=hours_requested)

    # steps 0 and 3 succeed; step 6 index → 404 → skipped. 2 locations × 2 steps = 4 records.
    assert len(records) == 4
    run = datetime(2026, 12, 15, 0, 0, tzinfo=UTC)
    assert all(record.provider == "open_data_grib" for record in records)
    assert all(record.model_run_utc == run for record in records)
    assert all(record.model_name == "ecmwf_ifs_0p25_oper" for record in records)

    # Index URLs follow the ECMWF Open Data layout and 00Z run selected for 10:00 UTC.
    index_paths = [p for p in requests_log if p.endswith(".index")]
    assert index_paths[0] == "/forecasts/20261215/00z/ifs/0p25/oper/20261215000000-0h-oper-fc.index"
    assert any(p.endswith("20261215000000-3h-oper-fc.index") for p in index_paths)
    assert any(p.endswith("20261215000000-6h-oper-fc.index") for p in index_paths)  # probed, 404
    grib_paths = [p for p in requests_log if p.endswith(".grib2")]
    assert grib_paths and all("/20261215/00z/ifs/0p25/oper/" in p for p in grib_paths)

    step0 = next(r for r in records if r.location_id == 1 and r.forecast_for_utc == run)
    step3 = next(r for r in records if r.location_id == 1 and r.forecast_for_utc == run + timedelta(hours=3))
    expected_speed = 10.0  # hypot(8, 6)
    expected_direction = (270.0 - math.degrees(math.atan2(6.0, 8.0))) % 360.0
    for record in (step0, step3):
        assert record.wind_100m_ms == pytest.approx(expected_speed)
        assert record.wind_10m_ms == pytest.approx(round(10.0 * (0.1**0.143), 2))
        assert record.wind_80m_ms == pytest.approx(round(10.0 * (0.8**0.143), 2))
        assert record.wind_120m_ms == pytest.approx(round(10.0 * (1.2**0.143), 2))
        assert record.wind_dir_100m_deg == pytest.approx(round(expected_direction, 2), abs=0.01)
        assert record.wind_gust_ms == pytest.approx(15.0)
        assert record.temp_c == pytest.approx(17.0)
        assert record.wind_regime == "high_productive"
    assert step0.ghi_wm2 is None  # step 0 has no accumulation interval
    assert step3.ghi_wm2 == pytest.approx(500.0)

    # Second call reuses the cached model run (no new index probes for candidate runs).
    step0_index_count = sum(1 for p in requests_log if p.endswith("20261215000000-0h-oper-fc.index"))
    records_again = await provider.fetch_forecasts([locations[0]], hours=3)
    assert len(records_again) == 2
    assert sum(1 for p in requests_log if p.endswith("20261215000000-0h-oper-fc.index")) == step0_index_count


# ===========================================================================
# Database sync, on-demand cache & mock provider scope
# ===========================================================================
async def test_load_weather_locations_scopes(db_engine: AsyncEngine) -> None:
    await seed_locations(db_engine)
    factory = create_session_factory(db_engine)
    async with factory() as session:
        all_locations = await load_weather_locations(session, provider_name="open_data_grib")
        assert len(all_locations) == 81 + 973
        assert sum(1 for loc in all_locations if loc.location_type == "province") == 81
        assert sum(1 for loc in all_locations if loc.location_type == "district") == 973

        priority_locations = await load_weather_locations(session, provider_name="open_meteo_free")
        assert len(priority_locations) == 81 + 230
        assert all(loc.location_type in ("province", "district") for loc in priority_locations)

        province_only = await load_weather_locations(session, provider_name="met_norway", scope="provinces")
        assert len(province_only) == 81


async def test_sync_weather_forecasts_mock_provider_and_on_demand_cache(db_engine: AsyncEngine) -> None:
    await seed_locations(db_engine)
    factory = create_session_factory(db_engine)
    settings = make_settings()
    provider = MockWeatherProvider(settings, now_fn=lambda: FIXED_NOW_TR, provider_name="open_meteo_free")
    assert isinstance(provider, BaseWeatherProvider)

    async with factory() as session:
        result = await sync_weather_forecasts(session, provider, scope="provinces", hours=6)
        await session.commit()
        assert result.rows == 81 * 6
        assert result.locations == 81
        assert result.provider == "open_meteo_free"
        assert result.model_run_utc is not None

        total = (await session.execute(select(func.count()).select_from(WeatherForecast))).scalar_one()
        assert total == 81 * 6

        sample = (
            await session.execute(select(WeatherForecast).where(WeatherForecast.location_type == "province").limit(1))
        ).scalar_one()
        assert sample.provider == "open_meteo_free"
        assert sample.wind_100m_ms is not None and sample.wind_100m_ms >= 0
        assert sample.wind_regime in (
            "below_cut_in",
            "low_moderate",
            "high_productive",
            "rated_peak",
            "storm_cut_out",
        )
        # Extrapolated hub heights are consistent with the power law.
        assert sample.wind_120m_ms >= sample.wind_100m_ms >= sample.wind_80m_ms >= sample.wind_10m_ms
        assert 0.0 <= sample.wind_dir_100m_deg < 360.0
        assert 0.0 <= sample.ghi_wm2 <= 1000.0

        # Re-running the same sync is idempotent.
        again = await sync_weather_forecasts(session, provider, scope="provinces", hours=6)
        await session.commit()
        assert again.rows == 81 * 6
        assert (await session.execute(select(func.count()).select_from(WeatherForecast))).scalar_one() == 81 * 6

        # On-demand cache: province with fresh rows → 0 rows written.
        province_location = GeoPoint("province", 1, "Adana", 37.0, 35.33)
        cached = await ensure_location_forecast(session, provider, province_location, hours=6, now=FIXED_NOW_TR)
        assert cached == 0

    # A brand-new location (district not synced yet) is fetched on demand and then cached.
    provider_b = MockWeatherProvider(make_settings(), now_fn=lambda: FIXED_NOW_TR, provider_name="open_meteo_free")
    async with factory() as session:
        district_location = GeoPoint("district", 1757, "Aladağ", 37.534, 35.309)
        written = await ensure_location_forecast(session, provider_b, district_location, hours=6, now=FIXED_NOW_TR)
        await session.commit()
        assert written == 6
        cached_again = await ensure_location_forecast(session, provider_b, district_location, hours=6, now=FIXED_NOW_TR)
        assert cached_again == 0


@pytest.mark.live
@pytest.mark.skipif(os.environ.get("RUN_LIVE_WEATHER_TESTS") != "1", reason="canlı servis testi (RUN_LIVE_WEATHER_TESTS=1)")
async def test_live_open_meteo_integration() -> None:
    settings = make_settings(open_meteo_base_url="https://api.open-meteo.com/v1/forecast", ads_enabled=False)
    provider = OpenMeteoFreeProvider(settings)
    try:
        records = await provider.fetch_forecasts([GeoPoint("province", 6, "Ankara", 39.93, 32.85)], hours=6)
    finally:
        await provider.aclose()
    assert len(records) >= 3
    assert all(record.wind_100m_ms is not None for record in records)
    assert len({record.forecast_for_utc for record in records}) == len(records)
