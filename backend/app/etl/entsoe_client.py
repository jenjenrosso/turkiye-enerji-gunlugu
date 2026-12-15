"""ENTSO-E Transparency Platform client (day-ahead prices & cross-border flows).

* **A44 — Day-ahead prices** for Greece (GR), Bulgaria (BG) and Germany-Luxembourg
  (DE-LU), stored in EUR/MWh.
* **A11 — Physical cross-border flows** from Turkey to Greece and Bulgaria.
  The quantity of the ``out_Domain=TR, in_Domain=X`` request is stored as
  ``cross_border_flow_mw`` where positive means export from Turkey to X.

If ``ENTSOE_API_KEY`` is not configured the client logs once and returns empty
lists, allowing ETL jobs to run without ENTSO-E credentials.
"""

from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Sequence

import httpx

from app.core.config import Settings, get_settings
from app.etl.time_utils import UTC, parse_epias_datetime, to_turkey_date

logger = logging.getLogger(__name__)

DEFAULT_PRICE_COUNTRIES: tuple[str, ...] = ("GR", "BG", "DE-LU")
DEFAULT_FLOW_COUNTRIES: tuple[str, ...] = ("GR", "BG")

ENTSOE_EIC: dict[str, str] = {
    "TR": "10YTR-TEIAS----W",
    "GR": "10YGR-HTSO-----V",
    "BG": "10YCA-BULGARIA-R",
    "DE-LU": "10Y1001A1001A82H",
}

_RESOLUTION_RE = re.compile(r"^PT(\d+)([MH])$")


class EntsoeError(RuntimeError):
    """Raised when an ENTSO-E request fails."""


@dataclass(frozen=True)
class EntsoePricePoint:
    country_code: str
    timestamp_utc: datetime
    price_eur_mwh: float


@dataclass(frozen=True)
class EntsoeFlowPoint:
    country_code: str
    timestamp_utc: datetime
    flow_mw: float


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in element if _local_name(child.tag) == name]


def _first_child(element: ET.Element, name: str) -> ET.Element | None:
    for child in element:
        if _local_name(child.tag) == name:
            return child
    return None


def _child_text(element: ET.Element, name: str) -> str | None:
    child = _first_child(element, name)
    if child is not None and child.text is not None:
        return child.text.strip()
    return None


def _parse_resolution_minutes(resolution: str | None) -> int:
    if not resolution:
        return 60
    match = _RESOLUTION_RE.match(resolution.strip())
    if not match:
        return 60
    amount = int(match.group(1))
    return amount * 60 if match.group(2) == "H" else amount


def _parse_number(text: str | None) -> float | None:
    if text is None:
        return None
    try:
        return float(text.strip())
    except ValueError:
        return None


def _iter_series_points(series: ET.Element) -> list[tuple[datetime, float | None]]:
    """Yield ``(timestamp_utc, value)`` for each Point in every Period of a TimeSeries."""
    results: list[tuple[datetime, float | None]] = []
    for period in _children(series, "Period"):
        interval = _first_child(period, "timeInterval")
        start_text = _child_text(interval, "start") if interval is not None else None
        resolution = _child_text(period, "resolution")
        period_start = parse_epias_datetime(start_text)
        if period_start is None:
            continue
        step_minutes = _parse_resolution_minutes(resolution)
        for point in _children(period, "Point"):
            position_text = _child_text(point, "position")
            try:
                position = int(position_text) if position_text is not None else 0
            except ValueError:
                continue
            if position < 1:
                continue
            # Prices: <price.amount>; flows: <quantity>. Local-name lookup tolerates namespaces.
            value_node = None
            for child in point:
                local = _local_name(child.tag)
                if local in ("price.amount", "quantity", "amount"):
                    value_node = child
                    break
            value = _parse_number(value_node.text if value_node is not None else None)
            timestamp = period_start + timedelta(minutes=step_minutes * (position - 1))
            results.append((timestamp.astimezone(UTC), value))
    return results


def parse_price_xml(xml_text: str, country_code: str) -> list[EntsoePricePoint]:
    """Parse an ENTSO-E ``Publication_MarketDocument`` (A44) into price points."""
    if not xml_text or not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise EntsoeError("ENTSO-E fiyat XML'i ayrıştırılamadı.") from exc

    points: dict[datetime, float] = {}
    for series in root.iter():
        if _local_name(series.tag) != "TimeSeries":
            continue
        curve_type = _child_text(series, "curveType")
        if curve_type == "A03":  # variable-sized curve not needed for day-ahead prices
            continue
        for timestamp, value in _iter_series_points(series):
            if value is not None:
                points[timestamp] = value
    return [
        EntsoePricePoint(country_code=country_code, timestamp_utc=ts, price_eur_mwh=value)
        for ts, value in sorted(points.items())
    ]


def parse_flow_xml(xml_text: str) -> list[tuple[datetime, float]]:
    """Parse an ENTSO-E ``GL_MarketDocument`` (A11) into ``(timestamp_utc, quantity)`` pairs."""
    if not xml_text or not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise EntsoeError("ENTSO-E akış XML'i ayrıştırılamadı.") from exc

    totals: dict[datetime, float] = {}
    for series in root.iter():
        if _local_name(series.tag) != "TimeSeries":
            continue
        for timestamp, value in _iter_series_points(series):
            if value is None:
                continue
            totals[timestamp] = totals.get(timestamp, 0.0) + value
    return sorted(totals.items())


class EntsoeClient:
    """Async ENTSO-E Transparency API client."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        sleep=asyncio.sleep,
        max_retries: int = 2,
        backoff_base: float = 0.5,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._settings = settings or get_settings()
        self._api_key = (self._settings.entsoe_api_key or "").strip() or None
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout_seconds)
        self._sleep = sleep
        self._max_retries = max(0, max_retries)
        self._backoff_base = backoff_base

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    @staticmethod
    def _period_params(start_date: Any, end_date: Any) -> tuple[str, str]:
        start_day = to_turkey_date(start_date)
        end_day = to_turkey_date(end_date)
        if end_day < start_day:
            end_day = start_day
        period_start = datetime(start_day.year, start_day.month, start_day.day, tzinfo=UTC)
        period_end = datetime(end_day.year, end_day.month, end_day.day, tzinfo=UTC) + timedelta(days=1)
        return period_start.strftime("%Y%m%d%H%M"), period_end.strftime("%Y%m%d%H%M")

    async def _fetch_document(self, params: dict[str, str]) -> str | None:
        """GET an ENTSO-E document; returns XML text, or ``None`` when there is no data."""
        if not self._api_key:
            return None
        request_params = {"securityToken": self._api_key, **params}
        last_error: EntsoeError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await self._http.get(self._settings.entsoe_base_url, params=request_params)
            except httpx.HTTPError as exc:
                last_error = EntsoeError(f"ENTSO-E isteği başarısız: {type(exc).__name__}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(self._backoff_base * (2**attempt))
                continue
            if response.status_code == 200:
                return response.text
            if response.status_code in (400, 404):
                logger.info("ENTSO-E veri döndürmedi (HTTP %s, documentType=%s).", response.status_code, params.get("documentType"))
                return None
            if response.status_code == 429 or response.status_code >= 500:
                last_error = EntsoeError(f"ENTSO-E geçici hatası: HTTP {response.status_code}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(self._backoff_base * (2**attempt))
                continue
            excerpt = " ".join(response.text[:200].split())
            raise EntsoeError(f"ENTSO-E isteği HTTP {response.status_code} ile başarısız: {excerpt}")
        raise last_error or EntsoeError("ENTSO-E isteği başarısız oldu.")

    async def fetch_day_ahead_prices(
        self,
        country_codes: Sequence[str] = DEFAULT_PRICE_COUNTRIES,
        start_date: Any = None,
        end_date: Any = None,
    ) -> list[EntsoePricePoint]:
        """Fetch A44 day-ahead prices for the requested bidding zones."""
        if not self.is_configured:
            logger.info("ENTSOE_API_KEY tanımlı değil; Avrupa spot fiyatları atlanıyor.")
            return []
        period_start, period_end = self._period_params(start_date, end_date)
        results: list[EntsoePricePoint] = []
        for country in country_codes:
            eic = ENTSOE_EIC.get(country)
            if eic is None:
                logger.warning("ENTSO-E için bilinmeyen ülke kodu: %s", country)
                continue
            params = {
                "documentType": "A44",
                "in_Domain": eic,
                "out_Domain": eic,
                "periodStart": period_start,
                "periodEnd": period_end,
            }
            try:
                xml_text = await self._fetch_document(params)
                if xml_text:
                    results.extend(parse_price_xml(xml_text, country))
            except EntsoeError as exc:
                logger.warning("ENTSO-E %s fiyatları alınamadı: %s", country, exc)
        return results

    async def fetch_cross_border_flows(
        self,
        country_codes: Sequence[str] = DEFAULT_FLOW_COUNTRIES,
        start_date: Any = None,
        end_date: Any = None,
    ) -> list[EntsoeFlowPoint]:
        """Fetch A11 physical flows from Turkey to each neighbour (positive = export)."""
        if not self.is_configured:
            logger.info("ENTSOE_API_KEY tanımlı değil; sınır ötesi akışlar atlanıyor.")
            return []
        period_start, period_end = self._period_params(start_date, end_date)
        tr_eic = ENTSOE_EIC["TR"]
        results: list[EntsoeFlowPoint] = []
        for country in country_codes:
            eic = ENTSOE_EIC.get(country)
            if eic is None or country == "TR":
                continue
            params = {
                "documentType": "A11",
                "out_Domain": tr_eic,
                "in_Domain": eic,
                "periodStart": period_start,
                "periodEnd": period_end,
            }
            try:
                xml_text = await self._fetch_document(params)
                if not xml_text:
                    continue
                for timestamp, flow in parse_flow_xml(xml_text):
                    results.append(EntsoeFlowPoint(country_code=country, timestamp_utc=timestamp, flow_mw=flow))
            except EntsoeError as exc:
                logger.warning("ENTSO-E %s sınır akışları alınamadı: %s", country, exc)
        return results

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> "EntsoeClient":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.aclose()


def build_entsoe_client(settings: Settings | None = None) -> EntsoeClient:
    return EntsoeClient(settings or get_settings())
