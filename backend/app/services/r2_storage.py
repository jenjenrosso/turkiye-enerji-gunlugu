"""Minimal Cloudflare R2 (S3-compatible) uploader with AWS SigV4 signing.

Only ``PUT`` is needed for publishing public JSON snapshots. Using httpx +
manual SigV4 keeps the dependency footprint small (no boto3) and works with the
R2 path-style endpoint ``https://{account_id}.r2.cloudflarestorage.com/{bucket}/{key}``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

R2_REGION = "auto"
R2_SERVICE = "s3"


class R2Error(RuntimeError):
    """Raised when a snapshot upload to Cloudflare R2 fails."""


def _hmac_sha256(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret_access_key: str, date_stamp: str) -> bytes:
    key_date = _hmac_sha256(("AWS4" + secret_access_key).encode("utf-8"), date_stamp)
    key_region = _hmac_sha256(key_date, R2_REGION)
    key_service = _hmac_sha256(key_region, R2_SERVICE)
    return _hmac_sha256(key_service, "aws4_request")


def sign_r2_put(
    *,
    host: str,
    bucket: str,
    key: str,
    body: bytes,
    access_key: str,
    secret_key: str,
    now: datetime,
    extra_headers: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Return SigV4 headers for ``PUT /{bucket}/{key}``.

    ``host`` participates in the signature but is omitted from the returned
    dict because httpx sets it from the URL automatically.
    """
    now_utc = now.astimezone(timezone.utc)
    amz_date = now_utc.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now_utc.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(body).hexdigest()

    headers_lower: dict[str, str] = {str(k).lower(): str(v).strip() for k, v in (extra_headers or {}).items()}
    headers_lower["host"] = host
    headers_lower["x-amz-content-sha256"] = payload_hash
    headers_lower["x-amz-date"] = amz_date
    sorted_names = sorted(headers_lower)
    canonical_headers = "".join(f"{name}:{headers_lower[name]}\n" for name in sorted_names)
    signed_headers = ";".join(sorted_names)

    canonical_uri = "/" + quote(f"{bucket}/{key}", safe="/-_.~")
    canonical_request = "\n".join(
        ["PUT", canonical_uri, "", canonical_headers, signed_headers, payload_hash]
    )
    scope = f"{date_stamp}/{R2_REGION}/{R2_SERVICE}/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    signature = hmac.new(_signing_key(secret_key, date_stamp), string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    authorization = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    result = {name: value for name, value in headers_lower.items() if name != "host"}
    result["Authorization"] = authorization
    return result


class R2Storage:
    """Cloudflare R2 JSON snapshot uploader."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        now_fn: Callable[[], datetime] | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._settings = settings or get_settings()
        self._account_id = (self._settings.r2_account_id or "").strip() or None
        self._access_key = (self._settings.r2_access_key_id or "").strip() or None
        self._secret_key = (self._settings.r2_secret_access_key or "").strip() or None
        self._bucket = (self._settings.r2_bucket or "").strip() or None
        self._public_base_url = (self._settings.r2_public_base_url or "").strip().rstrip("/") or None
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout_seconds)

    @property
    def is_configured(self) -> bool:
        return bool(
            self._settings.r2_enabled
            and self._account_id
            and self._access_key
            and self._secret_key
            and self._bucket
        )

    def public_url(self, key: str) -> str | None:
        if not self._public_base_url:
            return None
        return f"{self._public_base_url}/{key.lstrip('/')}"

    async def put_bytes(
        self,
        key: str,
        body: bytes,
        *,
        content_type: str = "application/json; charset=utf-8",
        cache_control: str = "public, max-age=60",
    ) -> str:
        """Upload raw bytes to ``key`` and return the object URL (or public CDN URL)."""
        if not self.is_configured:
            raise R2Error("R2 yapılandırılmamış (R2_ENABLED=true ve R2_* kimlik bilgileri gerekli).")
        assert self._account_id and self._access_key and self._secret_key and self._bucket
        host = f"{self._account_id}.r2.cloudflarestorage.com"
        encoded_key = quote(key.lstrip("/"), safe="/-_.~")
        url = f"https://{host}/{self._bucket}/{encoded_key}"
        headers = sign_r2_put(
            host=host,
            bucket=self._bucket,
            key=key.lstrip("/"),
            body=body,
            access_key=self._access_key,
            secret_key=self._secret_key,
            now=self._now_fn(),
            extra_headers={"content-type": content_type, "cache-control": cache_control},
        )
        try:
            response = await self._http.put(url, content=body, headers=headers)
        except httpx.HTTPError as exc:
            raise R2Error(f"R2 yükleme isteği başarısız ({key}): {type(exc).__name__}") from exc
        if response.status_code not in (200, 201):
            excerpt = " ".join(response.text[:200].split())
            raise R2Error(f"R2 yükleme başarısız (HTTP {response.status_code}, {key}): {excerpt}")
        logger.info("R2 snapshot yüklendi: %s (%s bayt)", key, len(body))
        return self.public_url(key) or url

    async def put_json(self, key: str, payload: Any, *, cache_control: str = "public, max-age=60") -> str:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
        return await self.put_bytes(key, body, cache_control=cache_control)

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> "R2Storage":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.aclose()
