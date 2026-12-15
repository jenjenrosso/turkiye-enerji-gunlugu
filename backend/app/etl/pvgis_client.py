"""EU JRC PVGIS API client — 1 MW GES (solar) annual yield estimator (Phase 7)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from app.etl.time_utils import to_float

logger = logging.getLogger(__name__)

PVGIS_BASE_URL = "https://re.jrc.ec.europa.eu/api/v5_2/PVcalc"


class PvgisError(RuntimeError):
    """Raised when PVGIS cannot be reached or returns an unexpected payload."""


@dataclass(frozen=True)
class PvgisYieldResult:
    latitude: float
    longitude: float
    peak_power_kwp: float
    annual_kwh_per_kwp: float
    annual_kwh_total: float
    monthly_kwh_per_kwp: list[float]
    optimal_angle_deg: float | None
    optimal_azimuth_deg: float | None
    system_loss_pct: float
    source: str = "PVGIS v5.2 — European Commission Joint Research Centre (CC BY 4.0)"


def parse_pvgis_payload(payload: dict[str, Any], *, latitude: float, longitude: float, peak_power_kwp: float, loss_pct: float) -> PvgisYieldResult:
    outputs = payload.get("outputs") if isinstance(payload, dict) else None
    totals = outputs.get("totals") if isinstance(outputs, dict) else None
    fixed = totals.get("fixed") if isinstance(totals, dict) else None
    if not isinstance(fixed, dict):
        raise PvgisError("PVGIS yanıtında outputs.totals.fixed bulunamadı.")
    annual_total = to_float(fixed.get("E_y"))
    if annual_total is None:
        raise PvgisError("PVGIS yanıtında yıllık üretim (E_y) bulunamadı.")
    monthly_raw = fixed.get("E_m")
    monthly_total: list[float] = []
    if isinstance(monthly_raw, list):
        for entry in monthly_raw:
            value = to_float(entry.get("E_m")) if isinstance(entry, dict) else to_float(entry)
            if value is not None:
                monthly_total.append(value)
    per_kwp = annual_total / peak_power_kwp if peak_power_kwp > 0 else annual_total
    monthly_per_kwp = [round(value / peak_power_kwp, 2) for value in monthly_total] if peak_power_kwp > 0 else []
    slope = azimuth = None
    mounting = outputs.get("mounting_system") if isinstance(outputs, dict) else None
    mount_fixed = mounting.get("fixed") if isinstance(mounting, dict) else None
    if isinstance(mount_fixed, dict):
        slope_node = mount_fixed.get("slope")
        azimuth_node = mount_fixed.get("azimuth")
        slope = to_float(slope_node.get("value")) if isinstance(slope_node, dict) else to_float(slope_node)
        azimuth = to_float(azimuth_node.get("value")) if isinstance(azimuth_node, dict) else to_float(azimuth_node)
    return PvgisYieldResult(
        latitude=latitude,
        longitude=longitude,
        peak_power_kwp=peak_power_kwp,
        annual_kwh_per_kwp=round(per_kwp, 2),
        annual_kwh_total=round(annual_total, 2),
        monthly_kwh_per_kwp=monthly_per_kwp,
        optimal_angle_deg=slope,
        optimal_azimuth_deg=azimuth,
        system_loss_pct=loss_pct,
    )


class PvgisClient:
    """Async client for ``PVcalc`` (grid-connected fixed-mount 1 kWp reference system)."""

    def __init__(
        self,
        *,
        base_url: str = PVGIS_BASE_URL,
        http_client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        max_retries: int = 1,
        timeout_seconds: float = 25.0,
    ) -> None:
        self._base_url = base_url
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout_seconds)
        self._sleep = sleep
        self._max_retries = max(0, max_retries)

    async def estimate_yield(
        self,
        latitude: float,
        longitude: float,
        *,
        peak_power_kwp: float = 1.0,
        loss_pct: float = 14.0,
    ) -> PvgisYieldResult:
        params = {
            "lat": f"{latitude:.4f}",
            "lon": f"{longitude:.4f}",
            "peakpower": f"{peak_power_kwp:g}",
            "loss": f"{loss_pct:g}",
            "outputformat": "json",
            "mountingplace": "free",
            "optimalangles": "1",
        }
        last_error: PvgisError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await self._http.get(self._base_url, params=params, headers={"Accept": "application/json"})
            except httpx.HTTPError as exc:
                last_error = PvgisError(f"PVGIS isteği başarısız: {type(exc).__name__}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(0.5 * (2**attempt))
                continue
            if response.status_code == 200:
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise PvgisError("PVGIS yanıtı geçerli JSON değil.") from exc
                return parse_pvgis_payload(
                    payload, latitude=latitude, longitude=longitude, peak_power_kwp=peak_power_kwp, loss_pct=loss_pct
                )
            if response.status_code == 429 or response.status_code >= 500:
                last_error = PvgisError(f"PVGIS geçici hatası: HTTP {response.status_code}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(0.5 * (2**attempt))
                continue
            excerpt = " ".join(response.text[:160].split())
            raise PvgisError(f"PVGIS isteği HTTP {response.status_code}: {excerpt}")
        raise last_error or PvgisError("PVGIS isteği başarısız oldu.")

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()


__all__ = ["PVGIS_BASE_URL", "PvgisClient", "PvgisError", "PvgisYieldResult", "parse_pvgis_payload"]
