"""Phase-3 tests: Firebase token verification, FCM sender and the push alert engine."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.database import create_session_factory
from app.core.security import AuthError, FirebaseTokenVerifier, VerifiedIdentity
from app.etl.seed_locations import seed_locations
from app.etl.time_utils import TURKEY_TZ, turkey_day_utc_bounds
from app.models import (
    AlertLog,
    HourlyMarketPrice,
    PlantOutagePMS,
    PowerPlant,
    User,
    UserAlert,
    WeatherForecast,
)
from app.services.alert_engine import evaluate_alerts
from app.services.fcm import FcmResult, FirebaseFcmSender, NoopFcmSender, build_fcm_sender

UTC = timezone.utc
NOW = datetime(2026, 12, 15, 20, 0, tzinfo=UTC)  # 23:00 Europe/Istanbul


def make_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "app_env": "test",
        "log_level": "WARNING",
        "database_url": "sqlite+aiosqlite:///:memory:",
        "firebase_project_id": "proj-test",
        "fcm_enabled": False,
        "alerts_cooldown_hours": 6,
        "cors_origins": "",
        "rate_limit_enabled": False,
    }
    base.update(overrides)
    return Settings(**base)


class FakeFcmSender:
    is_configured = True

    def __init__(self, *, ok: bool = True, error: str | None = None) -> None:
        self.ok = ok
        self.error = error
        self.sent: list[dict[str, Any]] = []

    async def send(self, token: str | None, title: str, body: str, data: dict[str, Any] | None = None) -> FcmResult:
        self.sent.append({"token": token, "title": title, "body": body, "data": data or {}})
        if not token:
            return FcmResult(False, "Kullanıcının FCM token'ı yok")
        if not self.ok:
            return FcmResult(False, self.error or "gönderilemedi")
        return FcmResult(True)


# ===========================================================================
# Firebase token verification
# ===========================================================================
@pytest.fixture(scope="module")
def rsa_keys() -> tuple[str, str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    return private_pem, public_pem


def _make_token(private_pem: str, *, kid: str = "kid-1", aud: str = "proj-test", iss: str | None = None, uid: str = "uid-123", exp_offset: int = 3600, alg: str = "RS256") -> str:
    import jwt

    now_ts = int(datetime.now(UTC).timestamp())
    payload = {
        "iss": iss or f"https://securetoken.google.com/{aud}",
        "aud": aud,
        "auth_time": now_ts - 10,
        "user_id": uid,
        "sub": uid,
        "iat": now_ts - 10,
        "exp": now_ts + exp_offset,
        "email": "user@example.com",
        "name": "Test Kullanıcı",
        "picture": "https://example.com/p.png",
    }
    signing_key = private_pem if alg == "RS256" else "symmetric-secret"
    return jwt.encode(payload, signing_key, algorithm=alg, headers={"kid": kid})


async def test_firebase_token_verifier_accepts_valid_token(rsa_keys) -> None:
    private_pem, public_pem = rsa_keys

    async def cert_fetcher(kid: str) -> str | None:
        return public_pem if kid == "kid-1" else None

    verifier = FirebaseTokenVerifier(make_settings(), cert_fetcher=cert_fetcher)
    identity = await verifier.verify(_make_token(private_pem))
    assert identity == VerifiedIdentity(
        uid="uid-123", email="user@example.com", display_name="Test Kullanıcı", picture="https://example.com/p.png"
    )


async def test_firebase_token_verifier_rejects_invalid_tokens(rsa_keys) -> None:
    private_pem, public_pem = rsa_keys

    async def cert_fetcher(kid: str) -> str | None:
        return public_pem if kid == "kid-1" else None

    verifier = FirebaseTokenVerifier(make_settings(), cert_fetcher=cert_fetcher)

    with pytest.raises(AuthError, match="süresi dolmuş"):
        await verifier.verify(_make_token(private_pem, exp_offset=-300))
    with pytest.raises(AuthError, match="hedef kitlesi"):
        await verifier.verify(_make_token(private_pem, aud="other-project", iss="https://securetoken.google.com/proj-test"))
    with pytest.raises(AuthError, match="kid"):
        await verifier.verify(_make_token(private_pem, kid="unknown-kid"))
    with pytest.raises(AuthError, match="Geçersiz token başlığı"):
        await verifier.verify("not-a-jwt")
    with pytest.raises(AuthError, match="Desteklenmeyen"):
        await verifier.verify(_make_token(private_pem, alg="HS256"))
    with pytest.raises(AuthError, match="doğrulanamadı"):
        tampered = _make_token(private_pem)[:-4] + "AAAA"
        await verifier.verify(tampered)


async def test_firebase_token_verifier_requires_project_id() -> None:
    verifier = FirebaseTokenVerifier(make_settings(firebase_project_id=None))
    assert verifier.is_configured is False
    with pytest.raises(AuthError, match="FIREBASE_PROJECT_ID"):
        await verifier.verify("any-token")


# ===========================================================================
# FCM sender
# ===========================================================================
async def test_firebase_fcm_sender_sends_http_v1_payload() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["json"] = json.loads(request.content)
        return httpx.Response(200, json={"name": "projects/proj-x/messages/abc"})

    async def token_provider() -> tuple[str, str]:
        return "ya29.test-token", "proj-x"

    sender = FirebaseFcmSender(
        make_settings(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        access_token_provider=token_provider,
    )
    assert sender.is_configured is True
    result = await sender.send("device-token-1", "Yarınki PTF Açıklandı", "Ortalama 3120 TL/MWh", {"route": "/markets", "type": "ptf_tomorrow_published"})
    await sender.aclose()

    assert result.ok is True and result.error is None
    assert captured["url"] == "https://fcm.googleapis.com/v1/projects/proj-x/messages:send"
    assert captured["auth"] == "Bearer ya29.test-token"
    message = captured["json"]["message"]
    assert message["token"] == "device-token-1"
    assert message["notification"] == {"title": "Yarınki PTF Açıklandı", "body": "Ortalama 3120 TL/MWh"}
    assert message["data"] == {"route": "/markets", "type": "ptf_tomorrow_published"}
    assert message["android"]["priority"] == "high"
    assert message["android"]["notification"]["channel_id"] == "enerji_radar_alerts"


async def test_firebase_fcm_sender_error_paths() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "Requested entity was not found."}})

    async def token_provider() -> tuple[str, str]:
        return "tok", "proj-x"

    sender = FirebaseFcmSender(
        make_settings(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        access_token_provider=token_provider,
    )
    failed = await sender.send("bad-device", "T", "B")
    assert failed.ok is False and "HTTP 404" in (failed.error or "") and "not found" in (failed.error or "")
    no_token = await sender.send(None, "T", "B")
    assert no_token.ok is False and "FCM token" in (no_token.error or "")
    await sender.aclose()

    unconfigured = FirebaseFcmSender(make_settings(fcm_enabled=False))
    assert unconfigured.is_configured is False
    res = await unconfigured.send("device", "T", "B")
    assert res.ok is False and "yapılandırılmadı" in (res.error or "")
    await unconfigured.aclose()


async def test_noop_and_factory_fcm_sender() -> None:
    noop = NoopFcmSender()
    assert noop.is_configured is False
    res = await noop.send("token", "t", "b")
    assert res.ok is False
    assert isinstance(build_fcm_sender(make_settings(fcm_enabled=False)), NoopFcmSender)
    assert isinstance(build_fcm_sender(make_settings(fcm_enabled=True, firebase_credentials_file="C:/yok/dosya.json")), NoopFcmSender)


# ===========================================================================
# Alert engine
# ===========================================================================
async def _seed_user(session, uid: str = "fb-user-1", fcm_token: str | None = "fcm-token-1") -> User:
    user = User(firebase_uid=uid, email=f"{uid}@example.com", display_name="Test", fcm_token=fcm_token)
    session.add(user)
    await session.flush()
    return user


async def test_alert_engine_returns_zeros_without_rules(db_engine: AsyncEngine) -> None:
    factory = create_session_factory(db_engine)
    async with factory() as session:
        result = await evaluate_alerts(session, fcm_sender=FakeFcmSender(), now=NOW)
        assert result.evaluated_rules == 0 and result.to_dict()["triggered"] == 0
        assert set(result.to_dict()) >= {"evaluated_rules", "triggered", "sent", "skipped_cooldown", "skipped_duplicate"}


async def test_ptf_tomorrow_published_alert_deduplicates(db_engine: AsyncEngine) -> None:
    factory = create_session_factory(db_engine)
    tomorrow = datetime(2026, 12, 16, tzinfo=TURKEY_TZ).date()
    start, _ = turkey_day_utc_bounds(tomorrow)
    async with factory() as session:
        user = await _seed_user(session)
        session.add(UserAlert(user_id=user.id, alert_type="ptf_tomorrow_published", is_enabled=True))
        for hour in range(24):
            session.add(HourlyMarketPrice(timestamp_utc=start + timedelta(hours=hour), ptf_try=3000.0 + hour))
        await session.commit()

        sender = FakeFcmSender()
        first = await evaluate_alerts(session, fcm_sender=sender, now=NOW)
        await session.commit()
        assert first.triggered == 1 and first.sent == 1 and first.logged == 1
        assert len(sender.sent) == 1
        sent = sender.sent[0]
        assert sent["token"] == "fcm-token-1"
        assert sent["title"] == "Yarınki PTF Açıklandı"
        assert "16.12.2026" in sent["body"] and "24 saat" in sent["body"]
        assert sent["data"]["type"] == "ptf_tomorrow_published" and sent["data"]["date"] == "2026-12-16"

        logs = (await session.execute(select(AlertLog))).scalars().all()
        assert len(logs) == 1 and logs[0].sent_ok is True
        assert logs[0].dedupe_key == "ptf_tomorrow:2026-12-16"
        rule = (await session.execute(select(UserAlert))).scalar_one()
        assert rule.last_triggered_at is not None

        second = await evaluate_alerts(session, fcm_sender=sender, now=NOW + timedelta(minutes=5))
        await session.commit()
        assert second.triggered == 0 and second.skipped_duplicate == 1
        assert len(sender.sent) == 1
        assert (await session.execute(select(func.count()).select_from(AlertLog))).scalar_one() == 1


async def test_threshold_alert_conditions_duplicate_and_cooldown(db_engine: AsyncEngine) -> None:
    factory = create_session_factory(db_engine)
    async with factory() as session:
        user = await _seed_user(session)
        session.add_all(
            [
                UserAlert(user_id=user.id, alert_type="ptf_threshold", threshold_value=3000.0, operator="gte", is_enabled=True),
                UserAlert(user_id=user.id, alert_type="ptf_threshold", threshold_value=5000.0, operator="gt", is_enabled=True),
                UserAlert(user_id=user.id, alert_type="smf_threshold", threshold_value=1000.0, operator="lt", is_enabled=True),
                UserAlert(user_id=user.id, alert_type="ptf_threshold", threshold_value=100.0, operator="gt", is_enabled=False),
            ]
        )
        session.add(HourlyMarketPrice(timestamp_utc=NOW - timedelta(hours=1), ptf_try=3500.0, smf_try=2800.0))
        await session.commit()

        sender = FakeFcmSender()
        result = await evaluate_alerts(session, fcm_sender=sender, now=NOW)
        await session.commit()
        assert result.evaluated_rules == 3  # disabled rule is skipped
        assert result.triggered == 1 and result.sent == 1
        assert result.skipped_no_condition == 2
        assert sender.sent[0]["title"] == "PTF Eşik Alarmı"
        assert "3,500.00" in sender.sent[0]["body"] and "≥ 3,000.00" in sender.sent[0]["body"]

        # Same hour → duplicate
        again = await evaluate_alerts(session, fcm_sender=sender, now=NOW + timedelta(minutes=10))
        assert again.skipped_duplicate == 1 and again.triggered == 0

        # New hour with a new crossing within the cooldown window → suppressed by cooldown
        session.add(HourlyMarketPrice(timestamp_utc=NOW, ptf_try=3800.0, smf_try=2800.0))
        await session.commit()
        during = await evaluate_alerts(session, fcm_sender=sender, now=NOW + timedelta(hours=1))
        assert during.skipped_cooldown == 1 and during.triggered == 0
        assert len(sender.sent) == 1

        # After the cooldown the new event is delivered
        after = await evaluate_alerts(session, fcm_sender=sender, now=NOW + timedelta(hours=7))
        await session.commit()
        assert after.triggered == 1 and after.sent == 1
        assert len(sender.sent) == 2
        logs = (await session.execute(select(AlertLog).order_by(AlertLog.id.asc()))).scalars().all()
        assert len(logs) == 2 and logs[1].dedupe_key != logs[0].dedupe_key


async def test_pms_outage_alert_new_message_and_no_token(db_engine: AsyncEngine) -> None:
    factory = create_session_factory(db_engine)
    async with factory() as session:
        user = await _seed_user(session, fcm_token=None)
        plant = PowerPlant(name="Test Termik", fuel_type="coal", operational_mw=500.0)
        session.add(plant)
        await session.flush()
        session.add(UserAlert(user_id=user.id, alert_type="plant_pms_outage", target_id=plant.id, target_type="plant", is_enabled=True))
        session.add(
            PlantOutagePMS(
                epias_message_id="PMS-E1",
                power_plant_id=plant.id,
                organization_name="Test A.Ş.",
                fault_type="Plansız Arıza",
                unavailable_mw=85.0,
                start_utc=NOW - timedelta(hours=1),
                end_utc=NOW + timedelta(hours=10),
                is_active=True,
            )
        )
        await session.commit()

        sender = FakeFcmSender()
        result = await evaluate_alerts(session, fcm_sender=sender, now=NOW)
        await session.commit()
        # Triggered & logged, but the user has no FCM token → not sent.
        assert result.triggered == 1 and result.logged == 1 and result.sent == 0
        log = (await session.execute(select(AlertLog))).scalar_one()
        assert log.sent_ok is False and "FCM token" in (log.error or "")
        assert "Test Termik" in log.body and "85 MW" in log.body
        assert log.payload_json and json.loads(log.payload_json)["plant_id"] == plant.id

        # Give the user a token; a second outage for the same plant after cooldown is delivered.
        user_db = await session.get(User, user.id)
        assert user_db is not None
        user_db.fcm_token = "fcm-token-new"
        session.add(
            PlantOutagePMS(
                epias_message_id="PMS-E2",
                power_plant_id=plant.id,
                fault_type="Planlı Bakım",
                unavailable_mw=40.0,
                start_utc=NOW + timedelta(hours=8),
                end_utc=NOW + timedelta(hours=16),
                is_active=True,
            )
        )
        await session.commit()
        later = await evaluate_alerts(session, fcm_sender=sender, now=NOW + timedelta(hours=7))
        await session.commit()
        assert later.triggered == 1 and later.sent == 1
        assert "PMS-E2" not in json.dumps(sender.sent[0])  # message id is internal, not leaked
        assert "Test Termik" in sender.sent[0]["body"]
        logs = (await session.execute(select(AlertLog).order_by(AlertLog.id.asc()))).scalars().all()
        assert [entry.dedupe_key for entry in logs] == ["pms:PMS-E1", "pms:PMS-E2"]


async def test_wind_threshold_and_storm_alert(db_engine: AsyncEngine) -> None:
    await seed_locations(db_engine)
    factory = create_session_factory(db_engine)
    run = NOW.replace(hour=18, minute=0)
    async with factory() as session:
        user = await _seed_user(session)
        session.add_all(
            [
                UserAlert(user_id=user.id, alert_type="wind_threshold", target_id=6, target_type="province", threshold_value=20.0, is_enabled=True),
                UserAlert(user_id=user.id, alert_type="wind_threshold", target_id=7, target_type="province", threshold_value=35.0, is_enabled=True),
            ]
        )
        session.add_all(
            [
                WeatherForecast(
                    forecast_for_utc=NOW + timedelta(hours=2),
                    location_type="province",
                    location_id=6,
                    provider="open_data_grib",
                    model_run_utc=run,
                    wind_100m_ms=12.0,
                    wind_dir_100m_deg=200.0,
                    wind_regime="rated_peak",
                ),
                WeatherForecast(
                    forecast_for_utc=NOW + timedelta(hours=5),
                    location_type="province",
                    location_id=6,
                    provider="open_data_grib",
                    model_run_utc=run,
                    wind_100m_ms=27.4,
                    wind_dir_100m_deg=210.0,
                    wind_gust_ms=36.0,
                    wind_regime="storm_cut_out",
                ),
                # Past row must be ignored
                WeatherForecast(
                    forecast_for_utc=NOW - timedelta(hours=3),
                    location_type="province",
                    location_id=6,
                    provider="open_data_grib",
                    model_run_utc=run,
                    wind_100m_ms=30.0,
                    wind_regime="storm_cut_out",
                ),
            ]
        )
        await session.commit()

        sender = FakeFcmSender()
        result = await evaluate_alerts(session, fcm_sender=sender, now=NOW)
        await session.commit()
        assert result.evaluated_rules == 2
        assert result.triggered == 1 and result.sent == 1
        assert result.skipped_no_condition == 1
        sent = sender.sent[0]
        assert sent["title"] == "Rüzgar Fırtına Uyarısı (Cut-Out)"
        assert "Ankara" in sent["body"] and "27.4 m/s" in sent["body"]
        assert sent["data"]["location_type"] == "province" and sent["data"]["location_id"] == 6


async def test_alert_engine_failed_delivery_is_logged_and_does_not_crash(db_engine: AsyncEngine) -> None:
    factory = create_session_factory(db_engine)
    async with factory() as session:
        user = await _seed_user(session)
        session.add(UserAlert(user_id=user.id, alert_type="ptf_tomorrow_published", is_enabled=True))
        start, _ = turkey_day_utc_bounds(datetime(2026, 12, 16, tzinfo=TURKEY_TZ).date())
        for hour in range(24):
            session.add(HourlyMarketPrice(timestamp_utc=start + timedelta(hours=hour), ptf_try=3100.0))
        await session.commit()

        failing = FakeFcmSender(ok=False, error="FCM HTTP 500: internal")
        result = await evaluate_alerts(session, fcm_sender=failing, now=NOW)
        await session.commit()
        assert result.triggered == 1 and result.sent == 0 and result.logged == 1
        log = (await session.execute(select(AlertLog))).scalar_one()
        assert log.sent_ok is False and log.error == "FCM HTTP 500: internal"
