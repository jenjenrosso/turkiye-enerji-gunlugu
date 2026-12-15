"""Central EPİAŞ Transparency Platform v2 client.

Responsibilities
----------------
* **CAS TGT management** — ``POST {cas_url}`` with form-urlencoded credentials
  returns a plain-text ``TGT-...`` ticket. Tickets are cached in Redis (and in
  memory) and refreshed automatically before they expire. A ``401/403`` from a
  data endpoint triggers exactly one automatic re-login per request.
* **Rate limiting** — an ``asyncio.Semaphore`` bounds in-flight requests and a
  token bucket limits the request rate. HTTP 429 responses are retried with
  exponential backoff (honouring ``Retry-After`` when present).
* **Endpoint wrappers** — typed helpers for the electricity, natural gas,
  renewables, dams and reporting services used by the Phase-1 ETL jobs. Every
  helper returns the raw ``items`` list (list of dicts) so the ETL layer can
  parse EPİAŞ's mixed Turkish/English field names.

Reference payload conventions (verified against EPİAŞ v2 responses):
``mcp`` → ``{date, hour, price, priceUsd, priceEur}``; ``smp`` →
``{date, hour, systemMarginalPrice}``; ``wap`` → ``{date, hour, wap}``;
``rt-gen`` → ``{date, hour, total, wind, sun, naturalGas, ...}``; ``dpp-bulk``
→ ``{date, time, toplam, ruzgar, ..., uevcbId, uevcbName}``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Protocol

import httpx
from redis.asyncio import Redis

from app.core.config import Settings, get_settings
from app.etl.time_utils import epias_date_param

logger = logging.getLogger(__name__)

TGT_CACHE_KEY_PREFIX = "epias:cas:tgt:"
TGT_REFRESH_MARGIN_SECONDS = 60.0
DEFAULT_TGT_TTL_SECONDS = 6000
DEFAULT_BACKOFF_BASE = 0.5
DEFAULT_BACKOFF_MAX = 8.0
MAX_BULK_IDS = 1000


class EpiasError(RuntimeError):
    """Base error for EPİAŞ client failures."""


class EpiasConfigError(EpiasError):
    """Raised when live EPİAŞ access is attempted without credentials."""


class EpiasAuthError(EpiasError):
    """Raised when CAS login or an authenticated request is rejected."""


class EpiasRateLimitError(EpiasError):
    """Raised when HTTP 429 persists after all retries."""


class TokenBucket:
    """Async token-bucket rate limiter.

    ``clock`` and ``sleep`` can be injected for deterministic unit tests.
    ``acquire`` returns the total number of seconds it waited.
    """

    def __init__(
        self,
        rate_per_second: float,
        burst: float | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        if rate_per_second <= 0:
            raise ValueError("rate_per_second must be > 0")
        self.rate = float(rate_per_second)
        self.capacity = float(burst if burst is not None else max(1.0, float(int(rate_per_second) or 1)))
        if self.capacity <= 0:
            raise ValueError("burst must be > 0")
        self._tokens = self.capacity
        self._clock = clock
        self._sleep = sleep
        self._updated = clock()
        self._lock = asyncio.Lock()

    @property
    def tokens(self) -> float:
        return self._tokens

    def _refill(self) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._updated)
        if elapsed > 0:
            self._tokens = min(self.capacity, self._tokens + elapsed * self.rate)
            self._updated = now

    async def acquire(self, tokens: float = 1.0) -> float:
        if tokens > self.capacity:
            raise ValueError("requested tokens exceed bucket capacity")
        waited = 0.0
        while True:
            async with self._lock:
                self._refill()
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    return waited
                delay = (tokens - self._tokens) / self.rate
            await self._sleep(delay)
            waited += delay


class EpiasSource(Protocol):
    """Interface implemented by both :class:`EpiasClient` and the mock source."""

    async def fetch_mcp(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_wap(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_smp(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_system_direction(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_bpm_up(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_bpm_down(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_ptf_smf_imbalance(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_generation_realtime(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_plant_list(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_organization_list(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_realtime_generation_bulk(self, day: Any, pp_ids: Sequence[Any]) -> list[dict[str, Any]]: ...

    async def fetch_kgup_bulk(self, day: Any, uevcb_ids: Sequence[Any], region: str = "TR1") -> list[dict[str, Any]]: ...

    async def fetch_aic(
        self,
        start_date: Any,
        end_date: Any,
        region: str = "TR1",
        org_id: Any = None,
        uevcb_id: Any = None,
    ) -> list[dict[str, Any]]: ...

    async def fetch_uevm(self, start_date: Any, end_date: Any, pp_id: Any = None) -> list[dict[str, Any]]: ...

    async def fetch_pms_messages(
        self,
        start_date: Any,
        end_date: Any,
        region_id: Any = "1",
        org_id: Any = None,
        uevcb_id: Any = None,
        pp_id: Any = None,
        message_type_id: Any = None,
    ) -> list[dict[str, Any]]: ...

    async def fetch_realtime_consumption(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_load_plan(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_uecm(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_res_generation_forecast(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_yekdem_unit_cost(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_dams_active_fullness(
        self, basin_name: str | None = None, dam_name: str | None = None
    ) -> list[dict[str, Any]]: ...

    async def fetch_dams_water_energy_provision(
        self, basin_name: str | None = None, dam_name: str | None = None
    ) -> list[dict[str, Any]]: ...

    async def fetch_dams_flow_rate(
        self, basin_name: str | None = None, dam_name: str | None = None
    ) -> list[dict[str, Any]]: ...

    async def fetch_ng_daily_reference_price(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_ng_spot_prices(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_ng_trade_volume(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_ng_entry_amount(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_ng_exit_amount(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...

    async def fetch_ng_stock_amount(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]: ...


def _strip_empty(**values: Any) -> dict[str, Any]:
    """Drop ``None`` values from a request body."""
    return {key: value for key, value in values.items() if value is not None}


class EpiasClient:
    """Async EPİAŞ Transparency Platform v2 client with CAS TGT + Redis cache."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        redis: Redis | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        random_source: Callable[[], float] = random.random,
        rate_limiter: TokenBucket | None = None,
        max_retries: int | None = None,
        max_concurrency: int | None = None,
        tgt_ttl_seconds: int | None = None,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        backoff_max: float = DEFAULT_BACKOFF_MAX,
    ) -> None:
        self._settings = settings or get_settings()
        self._username = (self._settings.epias_username or "").strip() or None
        self._password = (self._settings.epias_password or "").strip() or None
        self._redis = redis
        self._sleep = sleep
        self._wall_clock = wall_clock
        self._random = random_source
        self._max_retries = self._settings.epias_max_retries if max_retries is None else max(0, max_retries)
        max_conc = self._settings.epias_max_concurrency if max_concurrency is None else max_concurrency
        self._semaphore = asyncio.Semaphore(max(1, max_conc))
        self._tgt_ttl_seconds = (
            self._settings.epias_tgt_ttl_seconds if tgt_ttl_seconds is None else tgt_ttl_seconds
        )
        self._backoff_base = backoff_base
        self._backoff_max = backoff_max
        self._limiter = rate_limiter or TokenBucket(
            self._settings.epias_rate_limit_per_second, clock=clock, sleep=sleep
        )
        self._owns_http = http_client is None
        if http_client is None:
            timeout = httpx.Timeout(self._settings.epias_request_timeout_seconds, connect=5.0)
            http_client = httpx.AsyncClient(timeout=timeout)
        self._http = http_client
        self._tgt: str | None = None
        self._tgt_expires_at: float = 0.0
        self._tgt_lock = asyncio.Lock()

    # ------------------------------------------------------------------ URLs
    @staticmethod
    def _join(base_url: str, path: str) -> str:
        return f"{base_url.rstrip('/')}/{path.lstrip('/')}"

    def _electricity_url(self, path: str) -> str:
        return self._join(self._settings.epias_electricity_base_url, path)

    def _natural_gas_url(self, path: str) -> str:
        return self._join(self._settings.epias_natural_gas_base_url, path)

    def _reporting_url(self, path: str) -> str:
        return self._join(self._settings.epias_reporting_base_url, path)

    # ------------------------------------------------------------- TGT / CAS
    @property
    def _tgt_cache_key(self) -> str:
        digest = hashlib.sha256((self._username or "").encode("utf-8")).hexdigest()[:16]
        return f"{TGT_CACHE_KEY_PREFIX}{digest}"

    def _ensure_credentials(self) -> None:
        if not self._username or not self._password:
            raise EpiasConfigError(
                "EPIAS_USERNAME ve EPIAS_PASSWORD tanımlı değil; canlı EPİAŞ istekleri için .env dosyasına ekleyin "
                "(veya geliştirme için --mock kullanın)."
            )

    async def _read_cached_tgt(self) -> str | None:
        if self._redis is None:
            return None
        try:
            raw = await self._redis.get(self._tgt_cache_key)
        except Exception as exc:  # noqa: BLE001 - Redis outage must not break API calls
            logger.warning("EPİAŞ TGT Redis okunamadı (%s); bellekteki TGT ile devam ediliyor.", type(exc).__name__)
            return None
        if not raw:
            return None
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            payload = json.loads(raw)
            tgt = payload.get("tgt")
            expires_at = float(payload.get("expires_at", 0))
        except (ValueError, TypeError, AttributeError):
            return None
        if not tgt or self._wall_clock() >= expires_at - TGT_REFRESH_MARGIN_SECONDS:
            return None
        self._tgt = str(tgt)
        self._tgt_expires_at = expires_at
        return self._tgt

    async def _write_cached_tgt(self, tgt: str, expires_at: float) -> None:
        if self._redis is None:
            return
        try:
            payload = json.dumps({"tgt": tgt, "expires_at": expires_at})
            await self._redis.set(self._tgt_cache_key, payload, ex=self._tgt_ttl_seconds)
        except Exception as exc:  # noqa: BLE001
            logger.warning("EPİAŞ TGT Redis'e yazılamadı (%s); TGT yalnızca bellekte tutuluyor.", type(exc).__name__)

    @staticmethod
    def _parse_tgt_response(response: httpx.Response) -> str:
        text = response.text.strip()
        if text.startswith("{"):
            try:
                data = response.json()
            except ValueError:
                data = {}
            if isinstance(data, dict):
                candidate = data.get("tgt") or data.get("ticket") or data.get("TGT")
                if candidate:
                    return str(candidate).strip().strip('"')
        if text.startswith('"') and text.endswith('"'):
            text = text[1:-1]
        if text.startswith("TGT-"):
            return text
        raise EpiasAuthError("EPİAŞ CAS yanıtı geçerli bir TGT içermiyor.")

    async def _fetch_tgt(self) -> str:
        self._ensure_credentials()
        last_error: EpiasError | None = None
        for attempt in range(self._max_retries + 1):
            await self._limiter.acquire()
            try:
                response = await self._http.post(
                    self._settings.epias_cas_url,
                    data={"username": self._username, "password": self._password},
                    headers={
                        "Accept": "text/plain",
                        "Content-Type": "application/x-www-form-urlencoded",
                    },
                )
            except httpx.HTTPError as exc:
                last_error = EpiasError(f"EPİAŞ CAS giriş isteği başarısız: {type(exc).__name__}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(self._retry_delay(attempt))
                continue

            if response.status_code in (200, 201):
                tgt = self._parse_tgt_response(response)
                expires_at = self._wall_clock() + self._tgt_ttl_seconds
                self._tgt = tgt
                self._tgt_expires_at = expires_at
                await self._write_cached_tgt(tgt, expires_at)
                logger.info("EPİAŞ CAS TGT alındı (geçerlilik ~%s sn).", self._tgt_ttl_seconds)
                return tgt
            if response.status_code == 429:
                last_error = EpiasRateLimitError("EPİAŞ CAS giriş isteği 429 ile sınırlandı.")
                if attempt >= self._max_retries:
                    break
                await self._sleep(self._retry_delay(attempt, response))
                continue
            if response.status_code >= 500:
                last_error = EpiasError(f"EPİAŞ CAS sunucu hatası: HTTP {response.status_code}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(self._retry_delay(attempt))
                continue
            raise EpiasAuthError(
                f"EPİAŞ CAS girişi reddedildi (HTTP {response.status_code}); kullanıcı adı/şifreyi kontrol edin."
            )
        raise last_error or EpiasAuthError("EPİAŞ CAS girişi başarısız oldu.")

    async def get_tgt(self, *, force_refresh: bool = False) -> str:
        """Return a valid TGT, using memory → Redis → fresh CAS login in that order."""
        if not force_refresh:
            now = self._wall_clock()
            if self._tgt and now < self._tgt_expires_at - TGT_REFRESH_MARGIN_SECONDS:
                return self._tgt
            async with self._tgt_lock:
                now = self._wall_clock()
                if self._tgt and now < self._tgt_expires_at - TGT_REFRESH_MARGIN_SECONDS:
                    return self._tgt
                cached = await self._read_cached_tgt()
                if cached:
                    return cached
                return await self._fetch_tgt()
        async with self._tgt_lock:
            return await self._fetch_tgt()

    async def invalidate_tgt(self) -> None:
        """Drop the in-memory TGT and remove the Redis cache entry."""
        self._tgt = None
        self._tgt_expires_at = 0.0
        if self._redis is not None:
            try:
                await self._redis.delete(self._tgt_cache_key)
            except Exception as exc:  # noqa: BLE001
                logger.warning("EPİAŞ TGT Redis kaydı silinemedi (%s).", type(exc).__name__)

    # -------------------------------------------------------------- retries
    def _retry_delay(self, attempt: int, response: httpx.Response | None = None) -> float:
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    return max(0.0, min(float(retry_after), self._backoff_max * 4))
                except ValueError:
                    pass
        base = min(self._backoff_max, self._backoff_base * (2**attempt))
        jitter = 1.0 + (self._random() - 0.5) * 0.2  # ±10%
        return max(0.0, base * jitter)

    # -------------------------------------------------------------- requests
    @staticmethod
    def _extract_items(response: httpx.Response) -> list[dict[str, Any]]:
        if not response.content:
            return []
        try:
            payload = response.json()
        except ValueError as exc:
            raise EpiasError("EPİAŞ yanıtı geçerli JSON değil.") from exc
        if isinstance(payload, list):
            return [row for row in payload if isinstance(row, dict)]
        if isinstance(payload, dict):
            for key in ("items", "data", "results", "content"):
                value = payload.get(key)
                if isinstance(value, list):
                    return [row for row in value if isinstance(row, dict)]
            if payload.get("errors") or payload.get("error"):
                message = str(payload.get("errors") or payload.get("error"))[:200]
                raise EpiasError(f"EPİAŞ hata döndürdü: {message}")
            return []
        return []

    async def request_items(
        self,
        method: str,
        url: str,
        *,
        json_body: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Send an authenticated request and return the ``items`` list.

        Retries: HTTP 429 & 5xx & transport errors use exponential backoff up to
        ``max_retries``; HTTP 401/403 triggers one TGT refresh + replay.
        """
        self._ensure_credentials()
        attempt = 0
        auth_retried = False
        force_refresh = False
        last_error: EpiasError | None = None
        method_upper = method.upper()

        while True:
            tgt = await self.get_tgt(force_refresh=force_refresh)
            force_refresh = False
            await self._limiter.acquire()
            headers = {
                "TGT": tgt,
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
            try:
                async with self._semaphore:
                    response = await self._http.request(
                        method_upper,
                        url,
                        json=dict(json_body) if json_body is not None else None,
                        headers=headers,
                    )
            except httpx.HTTPError as exc:
                last_error = EpiasError(f"EPİAŞ isteği başarısız: {type(exc).__name__}: {exc}")
                if attempt >= self._max_retries:
                    raise last_error from exc
                await self._sleep(self._retry_delay(attempt))
                attempt += 1
                continue

            status = response.status_code
            if status in (200, 201):
                return self._extract_items(response)
            if status in (401, 403):
                if not auth_retried:
                    auth_retried = True
                    force_refresh = True
                    logger.info("EPİAŞ isteği HTTP %s döndürdü; TGT yenilenip bir kez tekrar denenecek.", status)
                    await self.invalidate_tgt()
                    continue
                raise EpiasAuthError(f"EPİAŞ isteği yetkisiz (HTTP {status}); TGT yenileme sonrası da reddedildi.")
            if status == 429:
                last_error = EpiasRateLimitError(f"EPİAŞ hız sınırı aşıldı (HTTP 429): {url}")
                if attempt >= self._max_retries:
                    raise last_error
                delay = self._retry_delay(attempt, response)
                logger.warning("EPİAŞ HTTP 429; %.2f sn beklenip tekrar denenecek (deneme %s).", delay, attempt + 1)
                await self._sleep(delay)
                attempt += 1
                continue
            if status >= 500:
                last_error = EpiasError(f"EPİAŞ sunucu hatası (HTTP {status}): {url}")
                if attempt >= self._max_retries:
                    raise last_error
                await self._sleep(self._retry_delay(attempt))
                attempt += 1
                continue

            body_excerpt = " ".join(response.text[:200].split())
            raise EpiasError(f"EPİAŞ isteği HTTP {status} ile başarısız: {url} — {body_excerpt}")

    async def _post(self, url: str, body: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        return await self.request_items("POST", url, json_body=body or {})

    # ---------------------------------------------------------- market data
    async def fetch_mcp(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Day-ahead market clearing price (PTF) — ``markets/dam/data/mcp``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("markets/dam/data/mcp"), body)

    async def fetch_wap(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Intraday market weighted average price (GİP AOF) — ``markets/idm/data/weighted-average-price``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("markets/idm/data/weighted-average-price"), body)

    async def fetch_smp(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """System marginal price (SMF) — ``markets/bpm/data/system-marginal-price``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("markets/bpm/data/system-marginal-price"), body)

    async def fetch_system_direction(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """System direction — ``markets/bpm/data/system-direction``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("markets/bpm/data/system-direction"), body)

    async def fetch_bpm_up(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Up-regulation instructions (YAL) — ``markets/bpm/data/order-summary-up``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("markets/bpm/data/order-summary-up"), body)

    async def fetch_bpm_down(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Down-regulation instructions (YAT) — ``markets/bpm/data/order-summary-down``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("markets/bpm/data/order-summary-down"), body)

    async def fetch_ptf_smf_imbalance(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """PTF/SMF/positive-negative imbalance price listing — reporting ``data/ptf-smf-sdf``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._reporting_url("data/ptf-smf-sdf"), body)

    # ------------------------------------------------- generation & consumption
    async def fetch_generation_realtime(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Hourly real-time generation by source — ``generation/data/realtime-generation``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("generation/data/realtime-generation"), body)

    async def fetch_plant_list(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Power plant listing for a date range — ``generation/data/powerplant-list-for-date-range``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("generation/data/powerplant-list-for-date-range"), body)

    async def fetch_organization_list(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Organization listing — ``generation/data/organization-list``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("generation/data/organization-list"), body)

    async def fetch_realtime_generation_bulk(self, day: Any, pp_ids: Sequence[Any]) -> list[dict[str, Any]]:
        """Bulk real-time generation per plant — ``generation/data/realtime-generation-bulk``."""
        ids = [str(item) for item in pp_ids]
        if not ids:
            return []
        body = {"date": epias_date_param(day), "powerPlantIds": ids[:MAX_BULK_IDS]}
        return await self._post(self._electricity_url("generation/data/realtime-generation-bulk"), body)

    async def fetch_kgup_bulk(
        self, day: Any, uevcb_ids: Sequence[Any], region: str = "TR1"
    ) -> list[dict[str, Any]]:
        """Bulk final daily production program (KGÜP) — ``generation/data/dpp-bulk``."""
        ids = [str(item) for item in uevcb_ids]
        if not ids:
            return []
        body = {"date": epias_date_param(day), "uevcbIds": ids[:MAX_BULK_IDS], "region": region}
        return await self._post(self._electricity_url("generation/data/dpp-bulk"), body)

    async def fetch_aic(
        self,
        start_date: Any,
        end_date: Any,
        region: str = "TR1",
        org_id: Any = None,
        uevcb_id: Any = None,
    ) -> list[dict[str, Any]]:
        """Available installed capacity (EAK/AIC) — ``generation/data/aic``."""
        body = _strip_empty(
            startDate=epias_date_param(start_date),
            endDate=epias_date_param(end_date),
            region=region,
            organizationId=str(org_id) if org_id is not None else None,
            uevcbId=str(uevcb_id) if uevcb_id is not None else None,
        )
        return await self._post(self._electricity_url("generation/data/aic"), body)

    async def fetch_uevm(self, start_date: Any, end_date: Any, pp_id: Any = None) -> list[dict[str, Any]]:
        """Settlement-based generation (UEVM) — ``generation/data/injection-quantity``."""
        body = _strip_empty(
            startDate=epias_date_param(start_date),
            endDate=epias_date_param(end_date),
            powerPlantId=str(pp_id) if pp_id is not None else None,
        )
        return await self._post(self._electricity_url("generation/data/injection-quantity"), body)

    async def fetch_pms_messages(
        self,
        start_date: Any,
        end_date: Any,
        region_id: Any = "1",
        org_id: Any = None,
        uevcb_id: Any = None,
        pp_id: Any = None,
        message_type_id: Any = None,
    ) -> list[dict[str, Any]]:
        """Market message system / PMS outage notices — ``markets/data/market-message-system``."""
        body = _strip_empty(
            startDate=epias_date_param(start_date),
            endDate=epias_date_param(end_date),
            regionId=str(region_id),
            organizationId=str(org_id) if org_id is not None else None,
            uevcbId=str(uevcb_id) if uevcb_id is not None else None,
            powerPlantId=str(pp_id) if pp_id is not None else None,
            mesajTipId=str(message_type_id) if message_type_id is not None else None,
        )
        return await self._post(self._electricity_url("markets/data/market-message-system"), body)

    async def fetch_realtime_consumption(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Hourly real-time consumption — ``consumption/data/realtime-consumption``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("consumption/data/realtime-consumption"), body)

    async def fetch_load_plan(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Load forecast plan — ``consumption/data/load-estimation-plan``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("consumption/data/load-estimation-plan"), body)

    async def fetch_uecm(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Finalized withdrawal quantity (UEÇM) — ``consumption/data/uecm``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("consumption/data/uecm"), body)

    # ----------------------------------------------------------- renewables
    async def fetch_res_generation_forecast(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """10-minute RİTM wind generation + probabilistic forecast — ``renewables/data/res-generation-and-forecast``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("renewables/data/res-generation-and-forecast"), body)

    async def fetch_yekdem_unit_cost(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """YEKDEM unit cost (YEKBED) — ``renewables/data/unit-cost``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._electricity_url("renewables/data/unit-cost"), body)

    # ---------------------------------------------------------------- dams
    async def fetch_dams_active_fullness(
        self, basin_name: str | None = None, dam_name: str | None = None
    ) -> list[dict[str, Any]]:
        """Dam active fullness — ``dams/data/active-fullness``."""
        body = _strip_empty(basinName=basin_name, damName=dam_name)
        return await self._post(self._electricity_url("dams/data/active-fullness"), body)

    async def fetch_dams_water_energy_provision(
        self, basin_name: str | None = None, dam_name: str | None = None
    ) -> list[dict[str, Any]]:
        """Water energy provision — ``dams/data/water-energy-provision``."""
        body = _strip_empty(basinName=basin_name, damName=dam_name)
        return await self._post(self._electricity_url("dams/data/water-energy-provision"), body)

    async def fetch_dams_flow_rate(
        self, basin_name: str | None = None, dam_name: str | None = None
    ) -> list[dict[str, Any]]:
        """Flow rate & installed power — ``dams/data/flow-rate-and-installed-power``."""
        body = _strip_empty(basinName=basin_name, damName=dam_name)
        return await self._post(self._electricity_url("dams/data/flow-rate-and-installed-power"), body)

    # ---------------------------------------------------------- natural gas
    async def fetch_ng_daily_reference_price(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Natural gas daily reference price (STP GRF) — ``markets/sgp/data/daily-reference-price``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._natural_gas_url("markets/sgp/data/daily-reference-price"), body)

    async def fetch_ng_spot_prices(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Natural gas spot prices — ``markets/sgp/data/sgp-price``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._natural_gas_url("markets/sgp/data/sgp-price"), body)

    async def fetch_ng_trade_volume(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Natural gas daily trade volume — ``markets/sgp/data/daily-trade-volume``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._natural_gas_url("markets/sgp/data/daily-trade-volume"), body)

    async def fetch_ng_entry_amount(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Natural gas actual entry amount — ``transmission/data/realization-entry-amount``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._natural_gas_url("transmission/data/realization-entry-amount"), body)

    async def fetch_ng_exit_amount(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Natural gas actual exit amount — ``transmission/data/realization-exit-amount``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._natural_gas_url("transmission/data/realization-exit-amount"), body)

    async def fetch_ng_stock_amount(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        """Natural gas storage stock amount — ``transmission/data/stock-amount``."""
        body = {"startDate": epias_date_param(start_date), "endDate": epias_date_param(end_date)}
        return await self._post(self._natural_gas_url("transmission/data/stock-amount"), body)

    # -------------------------------------------------------------- lifecycle
    async def aclose(self) -> None:
        """Close the underlying HTTP client if this instance created it."""
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> "EpiasClient":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.aclose()


def build_epias_client(settings: Settings | None = None, redis: Redis | None = None) -> EpiasClient:
    """Create a live client wired to application settings and (optionally) Redis."""
    return EpiasClient(settings or get_settings(), redis=redis)
