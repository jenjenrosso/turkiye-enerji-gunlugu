"""Firebase Cloud Messaging HTTP v1 sender (optional push notifications)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
ANDROID_CHANNEL_ID = "enerji_radar_alerts"


@dataclass(frozen=True)
class FcmResult:
    ok: bool
    error: str | None = None


class FcmSender(Protocol):
    is_configured: bool

    async def send(self, token: str | None, title: str, body: str, data: dict[str, Any] | None = None) -> FcmResult: ...


class NoopFcmSender:
    """Used when FCM is disabled: reports failure without sending anything."""

    is_configured = False

    async def send(self, token: str | None, title: str, body: str, data: dict[str, Any] | None = None) -> FcmResult:
        return FcmResult(False, "FCM yapılandırılmadı (FCM_ENABLED=false veya kimlik dosyası yok)")


class FirebaseFcmSender:
    """Send push notifications through the FCM HTTP v1 API using a service account."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        access_token_provider: Callable[[], Awaitable[tuple[str, str]]] | None = None,
        credentials_info: dict[str, Any] | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._settings = settings or get_settings()
        self._credentials_file = (self._settings.firebase_credentials_file or "").strip() or None
        self._project_id = (self._settings.firebase_project_id or "").strip() or None
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout_seconds)
        self._access_token_provider = access_token_provider
        self._credentials_info = credentials_info
        self._token_lock = asyncio.Lock()
        self._cached: tuple[str, str] | None = None
        self._credentials: Any = None

    @property
    def is_configured(self) -> bool:
        if self._access_token_provider is not None or self._credentials_info is not None:
            return True
        return bool(
            self._settings.fcm_enabled
            and (self._credentials_file is not None or self._project_id is not None)
            and self._project_id is not None
            and self._credentials_file is not None
            and Path(self._credentials_file).is_file()
        )

    def _load_credentials_info(self) -> dict[str, Any]:
        if self._credentials_info is not None:
            return self._credentials_info
        if not self._credentials_file:
            raise RuntimeError("FIREBASE_CREDENTIALS_FILE tanımlı değil")
        return json.loads(Path(self._credentials_file).read_text(encoding="utf-8"))

    async def _get_access_token(self) -> tuple[str, str]:
        if self._access_token_provider is not None:
            return await self._access_token_provider()
        async with self._token_lock:
            if self._cached is not None:
                return self._cached
            info = self._load_credentials_info()
            project_id = self._project_id or str(info.get("project_id") or "")
            if not project_id:
                raise RuntimeError("Firebase project_id bulunamadı")
            try:
                from google.auth.transport.requests import Request as GoogleAuthRequest
                from google.oauth2 import service_account
            except ImportError as exc:  # pragma: no cover
                raise RuntimeError("google-auth paketi gerekli") from exc

            if self._credentials is None:
                self._credentials = service_account.Credentials.from_service_account_info(info, scopes=[FCM_SCOPE])
            if not self._credentials.valid:
                await asyncio.to_thread(self._credentials.refresh, GoogleAuthRequest())
            self._cached = (str(self._credentials.token), project_id)
            return self._cached

    async def send(self, token: str | None, title: str, body: str, data: dict[str, Any] | None = None) -> FcmResult:
        if not token:
            return FcmResult(False, "Kullanıcının FCM token'ı yok")
        if not self.is_configured:
            return FcmResult(False, "FCM yapılandırılmadı")
        try:
            access_token, project_id = await self._get_access_token()
        except Exception as exc:  # noqa: BLE001
            logger.warning("FCM erişim token'ı alınamadı: %s", type(exc).__name__)
            return FcmResult(False, f"FCM kimlik doğrulama hatası: {type(exc).__name__}")

        url = f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
        message: dict[str, Any] = {
            "message": {
                "token": token,
                "notification": {"title": title[:120], "body": body[:500]},
                "data": {str(k): str(v) for k, v in (data or {}).items()},
                "android": {
                    "priority": "high",
                    "notification": {
                        "channel_id": ANDROID_CHANNEL_ID,
                        "sound": "default",
                        "click_action": "FLUTTER_NOTIFICATION_CLICK",
                    },
                },
                "apns": {"payload": {"aps": {"sound": "default"}}},
            }
        }
        try:
            response = await self._http.post(url, json=message, headers={"Authorization": f"Bearer {access_token}"})
        except httpx.HTTPError as exc:
            return FcmResult(False, f"FCM istek hatası: {type(exc).__name__}")
        if response.status_code == 200:
            return FcmResult(True)
        error_text = ""
        try:
            payload = response.json()
            error_text = str(payload.get("error", {}).get("message") or payload)[:200]
        except ValueError:
            error_text = " ".join(response.text[:200].split())
        return FcmResult(False, f"FCM HTTP {response.status_code}: {error_text}"[:255])

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> "FirebaseFcmSender":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.aclose()


def build_fcm_sender(settings: Settings | None = None) -> FcmSender:
    settings = settings or get_settings()
    if settings.fcm_enabled and settings.firebase_credentials_file:
        sender = FirebaseFcmSender(settings)
        if sender.is_configured:
            return sender
        logger.info("FCM_ENABLED=true ancak kimlik dosyası/ proje kimliği eksik; push gönderimi devre dışı.")
    return NoopFcmSender()


__all__ = ["FcmResult", "FcmSender", "FirebaseFcmSender", "NoopFcmSender", "build_fcm_sender"]
