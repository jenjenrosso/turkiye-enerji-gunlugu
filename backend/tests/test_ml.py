"""Phase-7 (v2.0) tests: ML dataset/model, PVGIS client and portfolio simulator."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import httpx
import numpy as np
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.database import create_session_factory
from app.etl.pvgis_client import PvgisClient, PvgisError, parse_pvgis_payload
from app.etl.seed_locations import seed_locations
from app.etl.time_utils import TURKEY_TZ, UTC
from app.ml.dataset import FEATURE_NAMES, TrainingRow, featurize_rows, load_training_rows
from app.ml.wind_model import ModelNotFittedError, WindPowerModel, walk_forward_validate
from app.models import HourlyPlantGeneration, PowerPlant, WeatherForecast
from app.services.portfolio import simulate_portfolio

NOW = datetime(2026, 12, 15, 21, 0, tzinfo=UTC)


# ===========================================================================
# Dataset
# ===========================================================================
def test_featurize_rows_builds_expected_features() -> None:
    rows = [
        TrainingRow(
            timestamp_utc=datetime(2026, 12, 15, 21, 0, tzinfo=UTC),  # 16 Dec 00:00 TRT
            plant_id=1,
            generation_mwh=42.5,
            wind_100m_ms=9.5,
            wind_dir_100m_deg=90.0,
            temp_c=None,
            aic_mw=None,
            operational_mw=100.0,
        ),
        TrainingRow(
            timestamp_utc=datetime(2026, 7, 1, 9, 0, tzinfo=UTC),  # 12:00 TRT
            plant_id=1,
            generation_mwh=-3.0,  # clamped to 0
            wind_100m_ms=12.0,
            wind_dir_100m_deg=None,
            temp_c=28.0,
            aic_mw=95.0,
            operational_mw=100.0,
        ),
    ]
    X, y, epochs = featurize_rows(rows)
    assert X.shape == (2, len(FEATURE_NAMES)) == (2, 9)
    assert list(y) == [42.5, 0.0]
    assert epochs[0] == rows[0].timestamp_utc.timestamp()

    first = dict(zip(FEATURE_NAMES, X[0]))
    assert first["wind_100m_ms"] == pytest.approx(9.5)
    assert first["wind_dir_sin"] == pytest.approx(1.0) and first["wind_dir_cos"] == pytest.approx(0.0, abs=1e-9)
    assert first["temp_c"] == pytest.approx(15.0)  # missing temp default
    assert first["aic_mw"] == pytest.approx(100.0)  # falls back to operational MW
    # 21:00 UTC = 00:00 Istanbul → hour angle 0 → sin 0, cos 1
    assert first["hour_sin"] == pytest.approx(0.0, abs=1e-9) and first["hour_cos"] == pytest.approx(1.0)
    assert first["month_sin"] == pytest.approx(math.sin(2 * math.pi * 11 / 12))
    assert first["month_cos"] == pytest.approx(math.cos(2 * math.pi * 11 / 12))

    second = dict(zip(FEATURE_NAMES, X[1]))
    assert second["wind_dir_sin"] == pytest.approx(0.0) and second["wind_dir_cos"] == pytest.approx(1.0)
    assert second["aic_mw"] == pytest.approx(95.0)
    # 09:00 UTC = 12:00 TRT → sin(π) = 0, cos(π) = -1
    assert second["hour_sin"] == pytest.approx(0.0, abs=1e-9) and second["hour_cos"] == pytest.approx(-1.0)


async def test_load_training_rows_joins_latest_weather_and_filters_fuel(db_engine: AsyncEngine) -> None:
    await seed_locations(db_engine)
    factory = create_session_factory(db_engine)
    t1, t2, t3 = NOW - timedelta(hours=3), NOW - timedelta(hours=2), NOW - timedelta(hours=1)
    run_old, run_new = NOW - timedelta(hours=12), NOW - timedelta(hours=6)
    async with factory() as session:
        wind_plant = PowerPlant(epias_plant_id="w1", name="Rüzgar A", fuel_type="wind", province_id=6, operational_mw=100.0)
        solar_plant = PowerPlant(epias_plant_id="s1", name="Güneş B", fuel_type="solar", province_id=6, operational_mw=50.0)
        session.add_all([wind_plant, solar_plant])
        await session.flush()
        session.add_all(
            [
                HourlyPlantGeneration(timestamp_utc=t1, power_plant_id=wind_plant.id, generation_mwh=30.0, aic_mw=90.0),
                HourlyPlantGeneration(timestamp_utc=t2, power_plant_id=wind_plant.id, generation_mwh=35.0, aic_mw=88.0),
                HourlyPlantGeneration(timestamp_utc=t3, power_plant_id=wind_plant.id, generation_mwh=40.0, aic_mw=86.0),
                HourlyPlantGeneration(timestamp_utc=t1, power_plant_id=solar_plant.id, generation_mwh=20.0),
            ]
        )
        # Weather: two model runs for t1/t2 (latest run must win); t3 has no weather row.
        for ts, wind in ((t1, 8.0), (t2, 9.0)):
            session.add_all(
                [
                    WeatherForecast(
                        forecast_for_utc=ts, location_type="province", location_id=6, provider="open_meteo_free",
                        model_run_utc=run_old, wind_100m_ms=wind * 2, wind_dir_100m_deg=100.0, temp_c=10.0,
                    ),
                    WeatherForecast(
                        forecast_for_utc=ts, location_type="province", location_id=6, provider="open_meteo_free",
                        model_run_utc=run_new, wind_100m_ms=wind, wind_dir_100m_deg=200.0, temp_c=12.0,
                    ),
                ]
            )
        await session.commit()

        rows = await load_training_rows(session)
        assert len(rows) == 2  # only t1 & t2; solar excluded; t3 has no weather; old model run ignored
        assert [row.wind_100m_ms for row in rows] == [8.0, 9.0]
        assert [row.generation_mwh for row in rows] == [30.0, 35.0]
        assert rows[0].temp_c == 12.0 and rows[0].wind_dir_100m_deg == 200.0
        assert rows[0].aic_mw == 90.0 and rows[0].operational_mw == 100.0
        assert {row.plant_id for row in rows} == {wind_plant.id}

        filtered = await load_training_rows(session, plant_ids=[999999])
        assert filtered == []


# ===========================================================================
# LightGBM model & walk-forward validation
# ===========================================================================
def _synthetic_wind_dataset(n: int = 240) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[TrainingRow]]:
    rng = np.random.default_rng(7)
    start = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    rows: list[TrainingRow] = []
    for index in range(n):
        ts = start + timedelta(hours=index)
        local_hour = ts.astimezone(TURKEY_TZ).hour
        wind = max(0.0, 7.5 + 4.0 * math.sin(2 * math.pi * (index - 6) / 48.0) + rng.normal(0.0, 1.3))
        if wind < 3.0:
            cf = 0.0
        elif wind < 11.0:
            cf = (wind**3 - 3.0**3) / (11.0**3 - 3.0**3)
        elif wind < 25.0:
            cf = 1.0
        else:
            cf = 0.0
        generation = 100.0 * cf * rng.uniform(0.9, 1.05) + rng.normal(0.0, 0.8)
        rows.append(
            TrainingRow(
                timestamp_utc=ts,
                plant_id=1,
                generation_mwh=max(0.0, generation),
                wind_100m_ms=wind,
                wind_dir_100m_deg=float(rng.uniform(0, 360)),
                temp_c=10.0 + 6.0 * math.sin(2 * math.pi * local_hour / 24.0),
                aic_mw=95.0,
                operational_mw=100.0,
            )
        )
    X, y, epochs = featurize_rows(rows)
    return X, y, epochs, rows


def test_wind_power_model_requires_fit_and_valid_inputs() -> None:
    model = WindPowerModel()
    assert model.is_fitted is False
    X, y, _, _ = _synthetic_wind_dataset(30)
    with pytest.raises(ModelNotFittedError):
        model.predict(X)
    with pytest.raises(ModelNotFittedError):
        model.feature_importance()
    with pytest.raises(ValueError, match="en az 10"):
        model.fit(X[:5], y[:5])
    with pytest.raises(ValueError, match="uyuşmuyor"):
        model.fit(X, y[:-1])


def test_wind_power_model_fit_predict_interval_and_importance() -> None:
    X, y, epochs, _ = _synthetic_wind_dataset(240)
    split = 180
    model = WindPowerModel(n_estimators=120, learning_rate=0.1, num_leaves=15, min_child_samples=5, random_state=7)
    model.fit(X[:split], y[:split])
    assert model.is_fitted is True
    assert model.train_mae is not None

    point = model.predict(X[split:])
    assert point.shape == (60,)
    assert np.all(point >= 0.0)
    mae = float(np.mean(np.abs(point - y[split:])))
    assert mae < 8.0  # synthetic curve is learnable to within a few MWh

    lower, upper = model.predict_interval(X[split:])[1:]
    assert np.all(lower <= point + 1e-9) and np.all(point <= upper + 1e-9)
    assert np.all(lower >= 0.0)
    assert float(np.mean((y[split:] >= lower) & (y[split:] <= upper))) > 0.6

    # 1-D input is treated as one sample
    single = model.predict(X[split])
    assert single.shape == (1,) and single[0] == pytest.approx(point[0])

    importance = model.feature_importance()
    assert set(importance) == set(FEATURE_NAMES)
    assert sum(importance.values()) == pytest.approx(1.0, abs=0.01)
    assert importance["wind_100m_ms"] > 0.2  # wind speed dominates the synthetic curve


def test_walk_forward_validation_reports_metrics_and_interval_coverage() -> None:
    X, y, epochs, _ = _synthetic_wind_dataset(220)
    result = walk_forward_validate(
        X, y, epochs, n_splits=3, min_train_fraction=0.5,
        model_params={"n_estimators": 80, "learning_rate": 0.1, "num_leaves": 15, "min_child_samples": 5},
    )
    payload = result.to_dict()
    assert len(payload["folds"]) == 3
    train_sizes = [fold["train_size"] for fold in payload["folds"]]
    assert train_sizes == sorted(train_sizes) and train_sizes[0] >= 110
    for fold in payload["folds"]:
        assert fold["mae"] > 0 and fold["rmse"] >= fold["mae"] - 1e-6
        assert fold["mape_pct"] is None or fold["mape_pct"] >= 0
        assert 0.0 <= fold["coverage_80_pct"] <= 100.0
        assert fold["train_end_utc"] <= fold["test_start_utc"] <= fold["test_end_utc"]
    aggregate = payload["aggregate"]
    assert aggregate["n_folds"] == 3 and aggregate["total_test_samples"] == sum(f["test_size"] for f in payload["folds"])
    assert aggregate["mae"] < 8.0
    assert aggregate["model"].startswith("LightGBM")
    assert aggregate["features"] == list(FEATURE_NAMES)

    # Inputs are sorted chronologically before splitting even if shuffled
    order = np.random.default_rng(1).permutation(len(y))
    shuffled = walk_forward_validate(
        X[order], y[order], epochs[order], n_splits=2, model_params={"n_estimators": 30, "num_leaves": 7, "min_child_samples": 5},
    )
    assert len(shuffled.folds) == 2
    assert shuffled.folds[0].train_start_utc <= shuffled.folds[0].train_end_utc < shuffled.folds[0].test_end_utc

    with pytest.raises(ValueError, match="en az 20"):
        walk_forward_validate(X[:10], y[:10], epochs[:10])
    with pytest.raises(ValueError, match="n_splits"):
        walk_forward_validate(X, y, epochs, n_splits=0)


# ===========================================================================
# PVGIS client
# ===========================================================================
def _pvgis_payload() -> dict:
    return {
        "inputs": {"location": {"latitude": 37.87, "longitude": 32.48}},
        "outputs": {
            "mounting_system": {"fixed": {"slope": {"value": 35.0}, "azimuth": {"value": 0.0}}},
            "totals": {
                "fixed": {
                    "E_y": 1650000.0,
                    "E_m": [{"month": month, "E_m": 1650000.0 / 12} for month in range(1, 13)],
                }
            },
        },
    }


def test_parse_pvgis_payload_and_errors() -> None:
    result = parse_pvgis_payload(_pvgis_payload(), latitude=37.87, longitude=32.48, peak_power_kwp=1000.0, loss_pct=14.0)
    assert result.annual_kwh_total == pytest.approx(1_650_000.0)
    assert result.annual_kwh_per_kwp == pytest.approx(1650.0)
    assert len(result.monthly_kwh_per_kwp) == 12 and result.monthly_kwh_per_kwp[0] == pytest.approx(137.5)
    assert result.optimal_angle_deg == pytest.approx(35.0) and result.optimal_azimuth_deg == pytest.approx(0.0)
    assert "PVGIS" in result.source
    with pytest.raises(PvgisError):
        parse_pvgis_payload({"outputs": {}}, latitude=0, longitude=0, peak_power_kwp=1.0, loss_pct=14.0)


async def test_pvgis_client_request_shape_and_errors() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        assert request.url.path.endswith("/PVcalc")
        return httpx.Response(200, json=_pvgis_payload())

    client = PvgisClient(http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    result = await client.estimate_yield(37.87, 32.48, peak_power_kwp=1000.0, loss_pct=14.0)
    await client.aclose()
    assert result.annual_kwh_per_kwp == pytest.approx(1650.0)
    assert seen["lat"] == "37.8700" and seen["lon"] == "32.4800"
    assert seen["peakpower"] == "1000" and seen["loss"] == "14"
    assert seen["outputformat"] == "json" and seen["mountingplace"] == "free" and seen["optimalangles"] == "1"

    def bad_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="Invalid latitude")

    bad_client = PvgisClient(http_client=httpx.AsyncClient(transport=httpx.MockTransport(bad_handler)), max_retries=0)
    with pytest.raises(PvgisError, match="HTTP 400"):
        await bad_client.estimate_yield(999, 0)
    await bad_client.aclose()


# ===========================================================================
# Portfolio simulator
# ===========================================================================
def test_simulate_portfolio_revenue_and_imbalance_costs() -> None:
    prices = [{"ptf_try": 3000.0, "smf_try": 3500.0}, {"ptf_try": 3200.0, "smf_try": 3700.0}]
    positions = [
        {"name": "Karaburun RES", "fuel_type": "wind", "capacity_mw": 120.0, "forecast_generation_mwh": 240.0, "actual_generation_mwh": 220.0, "is_yekdem": False},
        {"name": "Karapınar GES", "fuel_type": "solar", "capacity_mw": 1000.0, "forecast_generation_mwh": 150.0, "actual_generation_mwh": 160.0, "is_yekdem": True},
        {"name": "Plan = Gerçekleşen", "fuel_type": "hydro", "capacity_mw": 50.0, "forecast_generation_mwh": 80.0, "is_yekdem": False},
    ]
    result = simulate_portfolio(positions, prices, yekbed_try_mwh=2800.0, imbalance_penalty_factor=1.0)
    assert result["ptf_avg_try"] == pytest.approx(3100.0)
    assert result["smf_avg_try"] == pytest.approx(3600.0)
    assert result["yekbed_try_mwh"] == pytest.approx(2800.0)

    wind, solar, hydro = result["positions"]
    # Wind: shortfall 20 MWh charged at SMF 3600 → 72,000 TL
    assert wind["applied_price_try_mwh"] == pytest.approx(3100.0)
    assert wind["energy_revenue_try"] == pytest.approx(220 * 3100.0)
    assert wind["imbalance_cost_try"] == pytest.approx(20 * 3600.0)
    assert wind["net_revenue_try"] == pytest.approx(682000.0 - 72000.0)
    assert wind["deviation_mwh"] == pytest.approx(-20.0)
    # Solar (YEKDEM): revenue at YEKBED 2800, surplus 10 MWh charged 10% PTF spread
    assert solar["price_source"] == "YEKBED" and solar["applied_price_try_mwh"] == pytest.approx(2800.0)
    assert solar["energy_revenue_try"] == pytest.approx(160 * 2800.0)
    assert solar["imbalance_cost_try"] == pytest.approx(10 * 3100.0 * 0.10)
    # Hydro: actual defaults to forecast → no imbalance
    assert hydro["actual_generation_mwh"] == pytest.approx(80.0) and hydro["imbalance_cost_try"] == 0.0
    assert result["total_energy_revenue_try"] == pytest.approx(682000.0 + 448000.0 + 248000.0)
    assert result["total_imbalance_cost_try"] == pytest.approx(72000.0 + 3100.0)
    assert result["total_net_revenue_try"] == pytest.approx(result["total_energy_revenue_try"] - result["total_imbalance_cost_try"])
    assert "tahmini" in result["notes"].lower() or "tahmini" in result["notes"]

    # Penalty factor scales the shortfall charge; missing YEKBED falls back to PTF for YEKDEM plants.
    stricter = simulate_portfolio(positions, prices, yekbed_try_mwh=None, imbalance_penalty_factor=2.0)
    assert stricter["positions"][1]["price_source"] == "PTF" and stricter["positions"][1]["applied_price_try_mwh"] == pytest.approx(3100.0)
    assert stricter["positions"][0]["imbalance_cost_try"] == pytest.approx(20 * 3600.0 * 2.0)

    with pytest.raises(ValueError):
        simulate_portfolio([], prices)
    with pytest.raises(ValueError, match="Fiyat verisi"):
        simulate_portfolio(positions, [{"ptf_try": None, "smf_try": None}])
    with pytest.raises(ValueError):
        simulate_portfolio(positions, prices, imbalance_penalty_factor=0.0)
