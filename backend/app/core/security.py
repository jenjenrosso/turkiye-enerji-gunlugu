"""Firebase ID token verification (optional Google Sign-In).

The verifier validates RS256-signed Firebase ID tokens against Google's public
certificates (cached according to ``Cache-Control: max-age``). Tests inject a
:class:`TokenVerifier` implementation via ``app.state.token_verifier``.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
import jwt

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_MAX_AGE_RE = re.compile(r"max-age=(\d+)")


class AuthError(Exception):
    """Raised when a bearer token is missing, malformed, expired or invalid."""


@dataclass(frozen=True)
class VerifiedIdentity:
    uid: str
    email: str | None = None
    display_name: str | None = None
    picture: str | None = None


class TokenVerifier(Protocol):
    async def verify(self, token: str) -> VerifiedIdentity: ...


async def _resolve(maybe_awaitable: Any) -> Any:
    if asyncio.iscoroutine(maybe_awaitable):
        return await maybe_awaitable
    return maybe_awaitable


class FirebaseTokenVerifier:
    """Verify Firebase ID tokens using Google's securetoken X.509 certificates."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        cert_fetcher: Callable[[str], Any] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._settings = settings or get_settings()
        self._project_id = (self._settings.firebase_project_id or "").strip() or None
        self._owns_http = http_client is None
        self._http = http_client
        self._cert_fetcher = cert_fetcher
        self._clock = clock
        self._certs: dict[str, str] = {}
        self._certs_expire_at = 0.0
        self._lock = asyncio.Lock()

    @property
    def is_configured(self) -> bool:
        return bool(self._project_id)

    async def _fetch_certs(self) -> None:
        if self._cert_fetcher is not None:
            certs = await _resolve(self._cert_fetcher("*"))
            self._certs = {str(k): str(v) for k, v in (certs or {}).items()}
            self._certs_expire_at = self._clock() + 3600
            return
        client = self._http or httpx.AsyncClient(timeout=10.0)
        try:
            response = await client.get(self._settings.firebase_certs_url)
        except httpx.HTTPError as exc:
            raise AuthError(f"Firebase sertifikaları alınamadı: {type(exc).__name__}") from exc
        finally:
            if self._http is None:
                await client.aclose()
        if response.status_code != 200:
            raise AuthError(f"Firebase sertifika servisi HTTP {response.status_code} döndürdü.")
        try:
            payload = response.json()
        except ValueError as exc:
            raise AuthError("Firebase sertifika yanıtı geçersiz.") from exc
        max_age = 3600
        match = _MAX_AGE_RE.search(response.headers.get("Cache-Control", ""))
        if match:
            max_age = max(300, int(match.group(1)))
        self._certs = {str(k): str(v) for k, v in payload.items()}
        self._certs_expire_at = self._clock() + max_age

    async def _get_cert(self, kid: str) -> str:
        if self._cert_fetcher is not None:
            cert = await _resolve(self._cert_fetcher(kid))
            if cert is None:
                raise AuthError("Bilinmeyen Firebase anahtar kimliği (kid).")
            return str(cert)
        if self._clock() < self._certs_expire_at and kid in self._certs:
            return self._certs[kid]
        async with self._lock:
            if self._clock() < self._certs_expire_at and kid in self._certs:
                return self._certs[kid]
            await self._fetch_certs()
            if kid not in self._certs:
                raise AuthError("Bilinmeyen Firebase anahtar kimliği (kid).")
            return self._certs[kid]

    async def verify(self, token: str) -> VerifiedIdentity:
        if not self._project_id:
            raise AuthError("Firebase yapılandırılmadı (FIREBASE_PROJECT_ID tanımlı değil).")
        token = (token or "").strip()
        if not token:
            raise AuthError("Token boş.")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise AuthError("Geçersiz token başlığı.") from exc
        if header.get("alg") != "RS256":
            raise AuthError("Desteklenmeyen token algoritması.")
        kid = header.get("kid")
        if not kid:
            raise AuthError("Token 'kid' başlığı eksik.")
        cert = await self._get_cert(str(kid))
        try:
            claims = jwt.decode(
                token,
                cert,
                algorithms=["RS256"],
                audience=self._project_id,
                issuer=f"https://securetoken.google.com/{self._project_id}",
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
                leeway=30,
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthError("Token süresi dolmuş.") from exc
        except jwt.InvalidAudienceError as exc:
            raise AuthError("Token hedef kitlesi (aud) geçersiz.") from exc
        except jwt.InvalidIssuerError as exc:
            raise AuthError("Token düzenleyicisi (iss) geçersiz.") from exc
        except jwt.PyJWTError as exc:
            raise AuthError("Token doğrulanamadı.") from exc

        uid = str(claims.get("sub") or "").strip()
        if not uid or len(uid) > 128:
            raise AuthError("Token konu (sub) bilgisi geçersiz.")
        email = claims.get("email") if isinstance(claims.get("email"), str) else None
        name = claims.get("name") if isinstance(claims.get("name"), str) else None
        picture = claims.get("picture") if isinstance(claims.get("picture"), str) else None
        return VerifiedIdentity(uid=uid, email=email, display_name=name, picture=picture)

    async def aclose(self) -> None:
        if self._owns_http and self._http is not None:
            await self._http.aclose()


__all__ = ["AuthError", "FirebaseTokenVerifier", "TokenVerifier", "VerifiedIdentity"]
