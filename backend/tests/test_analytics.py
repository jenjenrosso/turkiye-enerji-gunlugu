"""Unit & database tests for capacity factor, EAK utilization and market signal analytics."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models import (
    HourlyConsumption,
    HourlyPlantGeneration,
    PlantOutagePMS,
    PowerPlant,
    WindRitmForecast,
)
from app.services.analytics import (
    DEFAULT_SIGNAL_THRESHOLD_MW,
    MAX_CAPACITY_FACTOR_PCT,
    collect_market_signal,
    compute_aic_utilization_pct,
    compute_capacity_factor_pct,
    compute_hourly_metrics,
    compute_kgup_deviation_mwh,
    compute_market_direction_signal,
    recompute_plant_metrics,
)

UTC = timezone.utc
FIXED_NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Capacity factor / EAK / KGÜP deviation
# ---------------------------------------------------------------------------
def test_capacity_factor_uses_operational_capacity() -> None:
    # Licensed 150 MW, operational 120 MW (partial commissioning), generation 60 MWh
    # → 60 / 120 * 100 = 50% (NOT 60 / 150 = 40%).
    assert compute_capacity_factor_pct(60.0, 120.0) == pytest.approx(50.0)
    assert compute_capacity_factor_pct(60.0, 150.0) == pytest.approx(40.0)


def test_capacity_factor_is_bounded_to_0_105() -> None:
    assert MAX_CAPACITY_FACTOR_PCT == 105.0
    # Over-generation / meter tolerance is capped at 105%.
    assert compute_capacity_factor_pct(200.0, 100.0) == pytest.approx(105.0)
    assert compute_capacity_factor_pct(105.0, 100.0) == pytest.approx(105.0)
    # Negative generation is floored at 0%.
    assert compute_capacity_factor_pct(-5.0, 100.0) == pytest.approx(0.0)
    # Publications rounding to 4 decimals.
    assert compute_capacity_factor_pct(55.5, 120.0) == pytest.approx(46.25)


def test_capacity_factor_returns_none_when_inputs_invalid() -> None:
    assert compute_capacity_factor_pct(None, 100.0) is None
    assert compute_capacity_factor_pct(50.0, None) is None
    assert compute_capacity_factor_pct(50.0, 0.0) is None
    assert compute_capacity_factor_pct(50.0, -10.0) is None


def test_aic_utilization_pct() -> None:
    assert compute_aic_utilization_pct(70.0, 100.0) == pytest.approx(70.0)
    assert compute_aic_utilization_pct(150.0, 100.0) == pytest.approx(150.0)
    assert compute_aic_utilization_pct(-1.0, 100.0) == pytest.approx(0.0)
    assert compute_aic_utilization_pct(70.0, None) is None
    assert compute_aic_utilization_pct(70.0, 0.0) is None
    assert compute_aic_utilization_pct(None, 100.0) is None


def test_kgup_deviation() -> None:
    assert compute_kgup_deviation_mwh(80.0, 100.0) == pytest.approx(-20.0)
    assert compute_kgup_deviation_mwh(120.0, 100.0) == pytest.approx(20.0)
    assert compute_kgup_deviation_mwh(80.0, None) is None
    assert compute_kgup_deviation_mwh(None, 100.0) is None


def test_compute_hourly_metrics_bundle() -> None:
    metrics = compute_hourly_metrics(generation_mwh=72.0, kgup_mwh=75.0, aic_mw=80.0, operational_mw=120.0)
    assert metrics == {
        "capacity_factor_pct": pytest.approx(60.0),
        "aic_utilization_pct": pytest.approx(90.0),
        "kgup_deviation_mwh": pytest.approx(-3.0),
    }


async def test_recompute_plant_metrics_updates_existing_rows(db_engine: AsyncEngine) -> None:
    from app.core.database import create_session_factory

    factory = create_session_factory(db_engine)
    async with factory() as session:
        plant = PowerPlant(
            epias_plant_id="9001",
            name="Test RES",
            fuel_type="wind",
            licensed_mw=150.0,
            operational_mw=120.0,
        )
        other = PowerPlant(epias_plant_id="9002", name="Diğer", fuel_type="solar", operational_mw=50.0)
        session.add_all([plant, other])
        await session.flush()
        rows = [
            HourlyPlantGeneration(
                timestamp_utc=FIXED_NOW,
                power_plant_id=plant.id,
                generation_mwh=60.0,
                kgup_mwh=65.0,
                aic_mw=80.0,
                capacity_factor_pct=None,
                aic_utilization_pct=None,
                kgup_deviation_mwh=None,
            ),
            HourlyPlantGeneration(
                timestamp_utc=FIXED_NOW + timedelta(hours=1),
                power_plant_id=plant.id,
                generation_mwh=150.0,
                kgup_mwh=140.0,
                aic_mw=100.0,
                capacity_factor_pct=None,
                aic_utilization_pct=None,
                kgup_deviation_mwh=None,
            ),
            HourlyPlantGeneration(
                timestamp_utc=FIXED_NOW,
                power_plant_id=other.id,
                generation_mwh=20.0,
                kgup_mwh=None,
                aic_mw=None,
            ),
        ]
        session.add_all(rows)
        await session.commit()

        plant_id, other_id = plant.id, other.id
        updated = await recompute_plant_metrics(session, plant_ids=[plant_id])
        await session.commit()
        assert updated == 2

        session.expire_all()
        refreshed = (
            await session.execute(
                select(HourlyPlantGeneration).order_by(
                    HourlyPlantGeneration.power_plant_id.asc(), HourlyPlantGeneration.timestamp_utc.asc()
                )
            )
        ).scalars().all()
        first, second, untouched = refreshed
        assert first.power_plant_id == plant_id
        assert first.capacity_factor_pct == pytest.approx(50.0)  # 60 / 120
        assert first.aic_utilization_pct == pytest.approx(75.0)  # 60 / 80
        assert first.kgup_deviation_mwh == pytest.approx(-5.0)
        # 150 / 120 → 125% capped to 105%
        assert second.capacity_factor_pct == pytest.approx(105.0)
        assert second.aic_utilization_pct == pytest.approx(150.0)
        assert second.kgup_deviation_mwh == pytest.approx(10.0)
        # Untouched plant keeps null metrics
        assert untouched.power_plant_id == other_id
        assert untouched.capacity_factor_pct is None


# ---------------------------------------------------------------------------
# Market direction signal
# ---------------------------------------------------------------------------
def test_signal_surplus_risk_when_wind_forecast_exceeds_kgup() -> None:
    signal = compute_market_direction_signal(
        ritm_forecast_mw=4200.0,
        kgup_wind_mw=3000.0,
        active_pms_loss_mw=100.0,
        threshold_mw=500.0,
        computed_at_utc=FIXED_NOW,
    )
    assert signal.signal == "surplus_risk"
    assert signal.net_pressure_mw == pytest.approx(1100.0)  # 1200 − 100
    assert 0.55 <= signal.confidence <= 0.95
    assert signal.is_probabilistic is True
    assert "Olasılıksal" in signal.methodology_note
    assert signal.computed_at_utc == FIXED_NOW
    drivers = {driver.code: driver for driver in signal.drivers}
    assert set(drivers) == {"ritm_wind_deviation", "load_forecast_gap", "pms_outage_loss"}
    assert drivers["ritm_wind_deviation"].direction == "surplus"
    assert drivers["ritm_wind_deviation"].impact_mw == pytest.approx(1200.0)
    assert drivers["load_forecast_gap"].direction == "neutral"
    assert drivers["pms_outage_loss"].direction == "deficit"
    assert drivers["pms_outage_loss"].impact_mw == pytest.approx(-100.0)


def test_signal_deficit_risk_when_low_wind_load_bias_and_outages() -> None:
    signal = compute_market_direction_signal(
        ritm_forecast_mw=1200.0,
        kgup_wind_mw=2500.0,  # −1300
        load_forecast_mw=39000.0,
        load_actual_mw=40000.0,  # −1000
        active_pms_loss_mw=800.0,  # −800
        threshold_mw=DEFAULT_SIGNAL_THRESHOLD_MW,
    )
    assert signal.signal == "deficit_risk"
    assert signal.net_pressure_mw == pytest.approx(-3100.0)
    assert all(driver.direction == "deficit" for driver in signal.drivers)
    assert signal.confidence >= 0.90


def test_signal_balanced_within_threshold() -> None:
    signal = compute_market_direction_signal(
        ritm_forecast_mw=3000.0,
        kgup_wind_mw=3100.0,  # −100
        load_forecast_mw=40000.0,
        load_actual_mw=40050.0,  # −50
        active_pms_loss_mw=100.0,  # −100
        threshold_mw=500.0,
    )
    assert signal.signal == "balanced"
    assert signal.net_pressure_mw == pytest.approx(-250.0)
    assert 0.30 <= signal.confidence <= 0.55


def test_signal_confidence_grows_with_pressure_magnitude() -> None:
    small = compute_market_direction_signal(ritm_forecast_mw=1000.0, kgup_wind_mw=1600.0)  # −600
    large = compute_market_direction_signal(ritm_forecast_mw=1000.0, kgup_wind_mw=4000.0)  # −3000
    assert small.signal == "deficit_risk"
    assert large.signal == "deficit_risk"
    assert large.confidence > small.confidence
    assert large.confidence <= 0.95


def test_signal_without_kgup_wind_marks_wind_driver_neutral() -> None:
    signal = compute_market_direction_signal(
        ritm_forecast_mw=3500.0,
        kgup_wind_mw=None,
        load_forecast_mw=40100.0,
        load_actual_mw=40000.0,  # +100
        active_pms_loss_mw=50.0,  # −50
    )
    wind_driver = next(d for d in signal.drivers if d.code == "ritm_wind_deviation")
    assert wind_driver.direction == "neutral"
    assert wind_driver.impact_mw == 0.0
    assert "KGÜP rüzgar planı verisi yok" in wind_driver.label
    assert signal.net_pressure_mw == pytest.approx(50.0)
    assert signal.signal == "balanced"


def test_signal_threshold_must_be_positive() -> None:
    with pytest.raises(ValueError):
        compute_market_direction_signal(ritm_forecast_mw=1000.0, kgup_wind_mw=1000.0, threshold_mw=0.0)


async def test_collect_market_signal_from_database(db_engine: AsyncEngine) -> None:
    from app.core.database import create_session_factory

    factory = create_session_factory(db_engine)
    async with factory() as session:
        session.add_all(
            [
                WindRitmForecast(
                    timestamp_utc=FIXED_NOW + timedelta(hours=1),
                    forecast_mw=3400.0,
                    actual_mw=None,
                    q5_mw=2800.0,
                    q25_mw=3200.0,
                    q75_mw=3700.0,
                    q95_mw=4100.0,
                ),
                WindRitmForecast(
                    timestamp_utc=FIXED_NOW + timedelta(hours=2),
                    forecast_mw=3600.0,
                    q5_mw=3000.0,
                    q25_mw=3400.0,
                    q75_mw=3900.0,
                    q95_mw=4300.0,
                ),
            ]
        )
        # Load bias over the last 24h: forecast averages 500 MW above realized consumption.
        session.add_all(
            [
                HourlyConsumption(
                    timestamp_utc=FIXED_NOW - timedelta(hours=2),
                    realtime_mwh=40000.0,
                    load_forecast_mwh=40500.0,
                ),
                HourlyConsumption(
                    timestamp_utc=FIXED_NOW - timedelta(hours=1),
                    realtime_mwh=40000.0,
                    load_forecast_mwh=40500.0,
                ),
            ]
        )
        session.add(
            PlantOutagePMS(
                epias_message_id="PMS-TEST-1",
                organization_name="Test",
                fault_type="Plansız Arıza",
                unavailable_mw=300.0,
                start_utc=FIXED_NOW - timedelta(hours=1),
                end_utc=FIXED_NOW + timedelta(hours=10),
                is_active=True,
            )
        )
        await session.commit()

        signal = await collect_market_signal(session, as_of_utc=FIXED_NOW, kgup_wind_mw=3000.0)

    # RİTM avg = 3500 − KGÜP 3000 = +500; load bias +500; PMS −300 → net +700 → surplus_risk
    assert signal.signal == "surplus_risk"
    assert signal.net_pressure_mw == pytest.approx(700.0)
    drivers = {driver.code: driver for driver in signal.drivers}
    assert drivers["ritm_wind_deviation"].impact_mw == pytest.approx(500.0)
    assert drivers["load_forecast_gap"].impact_mw == pytest.approx(500.0)
    assert drivers["pms_outage_loss"].impact_mw == pytest.approx(-300.0)
    assert signal.computed_at_utc.replace(tzinfo=None) == FIXED_NOW.replace(tzinfo=None)
