"""TCMB EVDS client for daily USD/TRY and EUR/TRY exchange rates.

EVDS web service (https://evds2.tcmb.gov.tr/service/evds):
* API key is sent in the ``key`` HTTP header.
* URL shape: ``{base}/series={series}&startDate=DD-MM-YYYY&endDate=DD-MM-YYYY&type=json``
* Default series: ``TP.DK.USD.A`` (USD buying) and ``TP.DK.EUR.A`` (EUR buying)
  joined with ``-``. JSON items use underscore keys (``TP_DK_USD_A``) and a
  ``Tarih`` (DD-MM-YYYY) date field.

If no API key is configured the client logs and returns an empty list, so ETL
jobs can run without TCMB credentials.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import Settings, get_settings
from app.etl.time_utils import parse_date, pick, to_float, to_turkey_date

logger = logging.getLogger(__name__)


class TcmbError(RuntimeError):
    """Base error for TCMB EVDS client failures."""


class TcmbAuthError(TcmbError):
    """Raised when EVDS rejects the API key (HTTP 403)."""


@dataclass(frozen=True)
class ExchangeRatePoint:
    rate_date: date
    usd_try: float | None
    eur_try: float | None


def _normalize_item_keys(item: dict[str, Any]) -> dict[str, Any]:
    return {str(key).replace(".", "_").upper(): value for key, value in item.items()}


def parse_evds_payload(payload: Any) -> list[ExchangeRatePoint]:
    """Parse an EVDS JSON response into sorted :class:`ExchangeRatePoint` objects."""
    if isinstance(payload, dict):
        items = payload.get("items")
    elif isinstance(payload, list):
        items = payload
    else:
        items = None
    if not isinstance(items, list):
        return []

    points: dict[date, ExchangeRatePoint] = {}
    for raw_item in items:
        if not isinstance(raw_item, dict):
            continue
        item = _normalize_item_keys(raw_item)
        raw_date = pick(item, "TARIH", "DATE", "TCMB", "UNIXTIME")
        rate_date = parse_date(raw_date)
        if rate_date is None:
            continue
        usd = to_float(pick(item, "TP_DK_USD_A", "TP_DK_USD", "USD", "USD_TRY"))
        eur = to_float(pick(item, "TP_DK_EUR_A", "TP_DK_EUR", "EUR", "EUR_TRY"))
        if usd is None and eur is None:
            continue
        # EVDS occasionally returns placeholder rows (e.g. "Yok"); skip non-positive rates.
        if usd is not None and usd <= 0:
            usd = None
        if eur is not None and eur <= 0:
            eur = None
        if usd is None and eur is None:
            continue
        points[rate_date] = ExchangeRatePoint(rate_date=rate_date, usd_try=usd, eur_try=eur)
    return [points[key] for key in sorted(points)]


class TcmbEvdsClient:
    """Async TCMB EVDS client for daily exchange rates."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        sleep=asyncio.sleep,
        max_retries: int = 3,
        backoff_base: float = 0.5,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._settings = settings or get_settings()
        self._api_key = (self._settings.tcmb_evds_api_key or "").strip() or None
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout_seconds)
        self._sleep = sleep
        self._max_retries = max(0, max_retries)
        self._backoff_base = backoff_base

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def build_url(self, start_day: date, end_day: date) -> str:
        base = self._settings.tcmb_evds_base_url.rstrip("/")
        series = self._settings.tcmb_evds_series.strip()
        query = urlencode(
            {
                "startDate": start_day.strftime("%d-%m-%Y"),
                "endDate": end_day.strftime("%d-%m-%Y"),
                "type": "json",
            }
        )
        return f"{base}/series={series}&{query}"

    async def fetch_exchange_rates(self, start_date: Any, end_date: Any) -> list[ExchangeRatePoint]:
        """Fetch daily USD/TRY & EUR/TRY rates; returns ``[]`` when not configured."""
        if not self._api_key:
            logger.info("TCMB_EVDS_API_KEY tanımlı değil; kur güncellemesi atlanıyor.")
            return []
        start_day = to_turkey_date(start_date)
        end_day = to_turkey_date(end_date)
        if end_day < start_day:
            raise ValueError("end_date must not be earlier than start_date")
        url = self.build_url(start_day, end_day)
        headers = {"key": self._api_key, "Accept": "application/json"}

        last_error: TcmbError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await self._http.get(url, headers=headers)
            except httpx.HTTPError as exc:
                last_error = TcmbError(f"TCMB EVDS isteği başarısız: {type(exc).__name__}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(self._backoff_base * (2**attempt))
                continue

            if response.status_code == 200:
                try:
                    payload = response.json()
                except (ValueError, json.JSONDecodeError) as exc:
                    raise TcmbError("TCMB EVDS yanıtı geçerli JSON değil.") from exc
                return parse_evds_payload(payload)
            if response.status_code == 403:
                raise TcmbAuthError("TCMB EVDS API anahtarı reddedildi (HTTP 403); TCMB_EVDS_API_KEY değerini kontrol edin.")
            if response.status_code == 429 or response.status_code >= 500:
                last_error = TcmbError(f"TCMB EVDS geçici hatası: HTTP {response.status_code}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(self._backoff_base * (2**attempt))
                continue
            excerpt = " ".join(response.text[:200].split())
            raise TcmbError(f"TCMB EVDS isteği HTTP {response.status_code} ile başarısız: {excerpt}")

        raise last_error or TcmbError("TCMB EVDS isteği başarısız oldu.")

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> "TcmbEvdsClient":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.aclose()


def build_tcmb_client(settings: Settings | None = None) -> TcmbEvdsClient:
    return TcmbEvdsClient(settings or get_settings())
