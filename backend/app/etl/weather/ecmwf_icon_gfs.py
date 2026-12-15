"""ECMWF Open Data IFS 0.25° GRIB2 provider — $0 & 100% commercially legal (CC BY 4.0).

How it works
------------
1. Picks the newest available IFS 0.25° ``oper`` model run (00/06/12/18 UTC,
   assuming ~6.5 h dissemination lag) by probing the small ``.index`` files.
2. For each forecast step (3-hourly to 144 h, 6-hourly afterwards) downloads
   only the needed messages with HTTP Range requests using ``_offset`` /
   ``_length`` from the ``.index`` JSON lines:
   ``100u``, ``100v`` (100 m wind components), ``2t`` (2 m temperature),
   ``ssrd`` (surface solar radiation downwards) and ``10fg`` (10 m gust).
   Nothing is written to disk — no temporary GRIB files to clean up.
3. Decodes each message with ``eccodes`` (binary wheels exist for Windows,
   manylinux x86_64 and aarch64) and bilinearly interpolates the regular
   lat/lon grid to all requested coordinates (81 provinces + 973 districts in
   a single pass — zero extra download cost per location).
4. Derives 100 m wind speed/direction from (u, v), hub heights 10/80/120 m via
   the power-law wind profile (α = 0.143), GHI from ``ssrd`` / step interval
   and converts temperature from Kelvin to °C.

Attribution: "Contains modified Copernicus Climate Change Service information
(ECMWF Open Data) [year]". ECMWF open data is CC BY 4.0.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx
import numpy as np

from app.core.config import Settings, get_settings
from app.etl.time_utils import UTC, ensure_utc
from app.etl.weather.base import (
    DEFAULT_SHEAR_EXPONENT,
    BaseWeatherProvider,
    GeoPoint,
    WeatherProviderError,
    WeatherRecord,
    classify_wind_regime,
    extrapolate_wind_speed,
    normalize_direction,
)

logger = logging.getLogger(__name__)

PARAMS_OF_INTEREST: tuple[str, ...] = ("100u", "100v", "2t", "ssrd", "10fg")
MODEL_RUN_HOURS: tuple[int, ...] = (0, 6, 12, 18)
RUN_DISSEMINATION_LAG_HOURS = 6.5
RUN_CACHE_SECONDS = 3 * 3600
SHORT_RANGE_LIMIT_HOURS = 144
SHORT_RANGE_STEP_HOURS = 3
LONG_RANGE_STEP_HOURS = 6
MAX_CANDIDATE_RUNS = 4


@dataclass
class GribField:
    """A regular lat/lon GRIB2 field (values shape ``(nj, ni)``, NaN for missing)."""

    short_name: str
    ni: int
    nj: int
    lat_first: float
    lon_first: float
    lat_last: float
    lon_last: float
    di: float
    dj: float
    values: np.ndarray
    data_date: str = ""
    data_time: str = ""
    step: int = 0
    level: float | None = None


def decode_grib_message(data: bytes) -> GribField:
    """Decode one GRIB2 message into a :class:`GribField` using ``eccodes``."""
    try:
        import eccodes
    except ImportError as exc:  # pragma: no cover - optional dependency guard
        raise WeatherProviderError(
            "GRIB2 çözümü için 'eccodes' paketi gerekli (pip install eccodes; Linux'ta eccodeslib)."
        ) from exc

    gid = None
    try:
        gid = eccodes.codes_new_from_message(data)
        if gid is None:
            raise WeatherProviderError("GRIB2 mesajı çözülemedi: geçersiz mesaj.")

        def get(key: str) -> Any:
            return eccodes.codes_get(gid, key)

        ni = int(get("Ni"))
        nj = int(get("Nj"))
        values = np.asarray(eccodes.codes_get_array(gid, "values"), dtype=np.float64).reshape((nj, ni))
        try:
            missing_value = float(get("missingValue"))
            values = np.where(np.isclose(values, missing_value, rtol=0.0, atol=1e-6), np.nan, values)
        except Exception:  # noqa: BLE001 - missing value is optional
            pass
        values = np.where(np.isfinite(values), values, np.nan)
        try:
            step_value = int(float(str(get("step"))))
        except (TypeError, ValueError):
            step_value = 0
        try:
            level_value = float(get("level"))
        except (TypeError, ValueError):
            level_value = None
        return GribField(
            short_name=str(get("shortName")),
            ni=ni,
            nj=nj,
            lat_first=float(get("latitudeOfFirstGridPointInDegrees")),
            lon_first=float(get("longitudeOfFirstGridPointInDegrees")),
            lat_last=float(get("latitudeOfLastGridPointInDegrees")),
            lon_last=float(get("longitudeOfLastGridPointInDegrees")),
            di=float(get("iDirectionIncrementInDegrees")),
            dj=float(get("jDirectionIncrementInDegrees")),
            values=values,
            data_date=str(get("dataDate")),
            data_time=str(get("dataTime")),
            step=step_value,
            level=level_value,
        )
    except WeatherProviderError:
        raise
    except Exception as exc:  # noqa: BLE001 - eccodes raises generic exceptions
        raise WeatherProviderError(f"GRIB2 mesajı çözülemedi: {exc}") from exc
    finally:
        if gid is not None:
            try:
                eccodes.codes_release(gid)
            except Exception:  # noqa: BLE001
                pass


def bilinear_interpolate_points(field: GribField, lats: Any, lons: Any) -> np.ndarray:
    """Vectorised bilinear interpolation of ``field`` at ``(lats, lons)``.

    Supports descending or ascending latitude grids and longitude grids that
    start anywhere on the 0–360° circle (e.g. ECMWF's 180°..179.75°E layout);
    longitude wraps around the seam. NaNs propagate.
    """
    lat_arr = np.asarray(lats, dtype=np.float64)
    lon_arr = np.asarray(lons, dtype=np.float64)
    values = np.asarray(field.values, dtype=np.float64)
    nj, ni = values.shape

    lat_span = field.lat_last - field.lat_first
    dj = field.dj if field.dj else lat_span / max(nj - 1, 1)
    if dj == 0:
        raise WeatherProviderError("GRIB grid enlem artışı sıfır olamaz.")
    if lat_span != 0 and dj * lat_span < 0:
        # Trust the grid endpoints if an increment key has the opposite sign.
        dj = lat_span / max(nj - 1, 1)
    dj = abs(dj) if field.lat_first < field.lat_last else -abs(dj)
    if dj < 0:
        row_f = (field.lat_first - lat_arr) / (-dj)
    else:
        row_f = (lat_arr - field.lat_first) / dj
    row_f = np.clip(row_f, 0.0, nj - 1.0)
    row0 = np.floor(row_f).astype(int)
    row0 = np.clip(row0, 0, nj - 1)
    row1 = np.minimum(row0 + 1, nj - 1)
    fr = row_f - row0

    di = field.di if field.di else 360.0 / ni
    di = abs(di)
    col_f = np.mod((lon_arr - field.lon_first) * (1.0 if field.di >= 0 else -1.0), 360.0) / di
    col_wrapped = np.mod(col_f, ni)
    col0 = np.floor(col_wrapped).astype(int) % ni
    col1 = (col0 + 1) % ni
    fc = col_wrapped - np.floor(col_wrapped)

    v00 = values[row0, col0]
    v01 = values[row0, col1]
    v10 = values[row1, col0]
    v11 = values[row1, col1]
    top = v00 * (1.0 - fc) + v01 * fc
    bottom = v10 * (1.0 - fc) + v11 * fc
    return top * (1.0 - fr) + bottom * fr


def bilinear_interpolate(field: GribField, lat: float, lon: float) -> float | None:
    """Scalar wrapper around :func:`bilinear_interpolate_points`."""
    value = float(bilinear_interpolate_points(field, [lat], [lon])[0])
    return value if math.isfinite(value) else None


def make_synthetic_grib_field(
    *,
    short_name: str,
    values: np.ndarray,
    lat_first: float,
    lon_first: float,
    di: float,
    dj: float,
    step: int = 0,
) -> GribField:
    """Build a :class:`GribField` from an array (used by tests and offline fixtures)."""
    array = np.asarray(values, dtype=np.float64)
    nj, ni = array.shape
    return GribField(
        short_name=short_name,
        ni=ni,
        nj=nj,
        lat_first=lat_first,
        lon_first=lon_first,
        lat_last=lat_first + dj * (nj - 1),
        lon_last=lon_first + di * (ni - 1),
        di=di,
        dj=dj,
        values=array,
        step=step,
    )


class OpenDataGribProvider(BaseWeatherProvider):
    """ECMWF Open Data IFS 0.25° GRIB2 provider with HTTP Range + eccodes."""

    name = "open_data_grib"
    model_name = "ecmwf_ifs_0p25_oper"

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        now_fn: Callable[[], datetime] | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        base_url: str | None = None,
        decoder: Callable[[bytes], GribField] | None = None,
        max_retries: int = 3,
        backoff_base: float = 0.5,
        max_concurrency: int = 5,
        shear_exponent: float = DEFAULT_SHEAR_EXPONENT,
    ) -> None:
        self._settings = settings or get_settings()
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(self._settings.weather_http_timeout_seconds, connect=10.0),
            follow_redirects=True,
        )
        self._now_fn = now_fn or (lambda: datetime.now(UTC))
        self._sleep = sleep
        self._base_url = (base_url or self._settings.ecmwf_open_data_base_url).rstrip("/")
        self._decoder = decoder or decode_grib_message
        self._max_retries = max(0, max_retries)
        self._backoff_base = backoff_base
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self._alpha = shear_exponent
        self._run_cache: tuple[datetime, datetime, list[dict[str, Any]]] | None = None

    # ------------------------------------------------------------ schedule
    @staticmethod
    def step_schedule(hours: int) -> list[dict[str, int]]:
        """Forecast steps: 3-hourly up to 144 h, then 6-hourly (matches IFS open data)."""
        hours = max(0, int(hours))
        short_limit = min(hours, SHORT_RANGE_LIMIT_HOURS)
        schedule = [
            {"step": step, "interval_hours": SHORT_RANGE_STEP_HOURS}
            for step in range(0, short_limit + 1, SHORT_RANGE_STEP_HOURS)
        ]
        if hours > SHORT_RANGE_LIMIT_HOURS:
            first_long = SHORT_RANGE_LIMIT_HOURS + LONG_RANGE_STEP_HOURS
            for step in range(first_long, hours + 1, LONG_RANGE_STEP_HOURS):
                schedule.append({"step": step, "interval_hours": LONG_RANGE_STEP_HOURS})
        return schedule

    @staticmethod
    def candidate_runs(now_utc: datetime) -> list[datetime]:
        """Newest-to-oldest model runs that should already be disseminated."""
        latest = ensure_utc(now_utc) - timedelta(hours=RUN_DISSEMINATION_LAG_HOURS)
        floored_hour = (latest.hour // 6) * 6
        newest = latest.replace(hour=floored_hour, minute=0, second=0, microsecond=0)
        return [newest - timedelta(hours=6 * offset) for offset in range(MAX_CANDIDATE_RUNS)]

    def _run_dir(self, run: datetime) -> str:
        return f"{self._base_url}/{run:%Y%m%d}/{run:%H}z/ifs/0p25/oper"

    def _file_prefix(self, run: datetime, step: int) -> str:
        return f"{run:%Y%m%d%H%M%S}-{step}h-oper-fc"

    def index_url(self, run: datetime, step: int) -> str:
        return f"{self._run_dir(run)}/{self._file_prefix(run, step)}.index"

    def grib_url(self, run: datetime, step: int) -> str:
        return f"{self._run_dir(run)}/{self._file_prefix(run, step)}.grib2"

    # ---------------------------------------------------------------- HTTP
    async def _get(self, url: str, *, headers: dict[str, str] | None = None, allow_404: bool = False) -> httpx.Response | None:
        last_error: WeatherProviderError | None = None
        for attempt in range(self._max_retries + 1):
            await self._semaphore.acquire()
            try:
                response = await self._http.get(url, headers=headers)
            except httpx.HTTPError as exc:
                last_error = WeatherProviderError(f"ECMWF Open Data isteği başarısız: {type(exc).__name__}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(self._backoff_base * (2**attempt))
                continue
            finally:
                self._semaphore.release()
            if response.status_code in (200, 206):
                return response
            if response.status_code == 404 and allow_404:
                return None
            if response.status_code == 429 or response.status_code >= 500:
                last_error = WeatherProviderError(f"ECMWF Open Data geçici hatası: HTTP {response.status_code}")
                if attempt >= self._max_retries:
                    break
                await self._sleep(self._backoff_base * (2**attempt))
                continue
            excerpt = " ".join(response.text[:160].split())
            raise WeatherProviderError(f"ECMWF Open Data HTTP {response.status_code}: {excerpt} ({url})")
        raise last_error or WeatherProviderError(f"ECMWF Open Data isteği başarısız: {url}")

    @staticmethod
    def parse_index(text: str) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict) and "_offset" in entry and "_length" in entry:
                entries.append(entry)
        return entries

    async def _fetch_index(self, run: datetime, step: int) -> list[dict[str, Any]]:
        response = await self._get(self.index_url(run, step), allow_404=True)
        if response is None:
            return []
        return self.parse_index(response.text)

    @staticmethod
    def find_entry(entries: list[dict[str, Any]], param: str, step: int) -> dict[str, Any] | None:
        candidates = [
            entry
            for entry in entries
            if str(entry.get("param", "")).lower() == param.lower() and str(entry.get("step", "")) == str(step)
        ]
        for entry in candidates:
            if entry.get("levtype") == "sfc":
                return entry
        return candidates[0] if candidates else None

    async def _fetch_message(self, run: datetime, step: int, entry: dict[str, Any]) -> bytes:
        offset = int(entry["_offset"])
        length = int(entry["_length"])
        headers = {"Range": f"bytes={offset}-{offset + length - 1}"}
        response = await self._get(self.grib_url(run, step), headers=headers)
        if response is None:
            raise WeatherProviderError(f"ECMWF GRIB mesajı bulunamadı (adım {step}, {entry.get('param')}).")
        content = response.content
        if len(content) < length:
            raise WeatherProviderError(
                f"ECMWF GRIB mesajı eksik indi (beklenen {length}, gelen {len(content)} bayt; adım {step})."
            )
        return content[:length]

    async def resolve_run(self, now_utc: datetime) -> tuple[datetime, list[dict[str, Any]]]:
        """Pick the newest model run whose step-0 index is available (cached for 3 hours)."""
        now = ensure_utc(now_utc)
        if self._run_cache is not None:
            cached_run, cached_at, cached_entries = self._run_cache
            if (now - cached_at).total_seconds() < RUN_CACHE_SECONDS:
                return cached_run, cached_entries
        for run in self.candidate_runs(now):
            entries = await self._fetch_index(run, 0)
            if entries and any(str(e.get("param", "")).lower() == "100u" for e in entries):
                self._run_cache = (run, now, entries)
                logger.info("ECMWF Open Data model çalıştırması seçildi: %s", run.isoformat())
                return run, entries
        raise WeatherProviderError(
            "ECMWF Open Data için uygun model çalıştırması bulunamadı (son 4 çalıştırma denendi)."
        )

    # ----------------------------------------------------------- main fetch
    async def fetch_forecasts(self, locations: list[GeoPoint], hours: int = 168) -> list[WeatherRecord]:
        if not locations:
            return []
        hours = max(1, min(int(hours), self._settings.weather_max_hours))
        now = ensure_utc(self._now_fn())
        run, index0 = await self.resolve_run(now)
        lats = np.array([loc.lat for loc in locations], dtype=np.float64)
        lons = np.array([loc.lon for loc in locations], dtype=np.float64)
        schedule = self.step_schedule(hours)
        records: list[WeatherRecord] = []

        for position, step_info in enumerate(schedule):
            step = step_info["step"]
            interval_hours = step_info["interval_hours"]
            if step == 0:
                entries = index0
            else:
                entries = await self._fetch_index(run, step)
                if not entries:
                    logger.info("ECMWF Open Data adım %s bulunamadı; atlanıyor.", step)
                    continue
            wanted: dict[str, dict[str, Any]] = {}
            for param in PARAMS_OF_INTEREST:
                entry = self.find_entry(entries, param, step)
                if entry is not None:
                    wanted[param] = entry
            if "100u" not in wanted or "100v" not in wanted:
                logger.warning("ECMWF adım %s için 100u/100v mesajı yok; atlanıyor.", step)
                continue

            raw_messages = await asyncio.gather(
                *(self._fetch_message(run, step, wanted[param]) for param in wanted),
                return_exceptions=True,
            )
            fields: dict[str, GribField] = {}
            for param, raw in zip(wanted, raw_messages):
                if isinstance(raw, BaseException):
                    logger.warning("ECMWF adım %s %s indirilemedi: %s", step, param, raw)
                    continue
                try:
                    fields[param] = self._decoder(raw)
                except Exception as exc:  # noqa: BLE001 - decoder error should not kill the whole run
                    logger.warning("ECMWF adım %s %s çözülemedi: %s", step, param, exc)

            if "100u" not in fields or "100v" not in fields:
                continue

            u100 = bilinear_interpolate_points(fields["100u"], lats, lons)
            v100 = bilinear_interpolate_points(fields["100v"], lats, lons)
            speed100 = np.hypot(u100, v100)
            direction = (270.0 - np.degrees(np.arctan2(v100, u100))) % 360.0

            temp_arr: np.ndarray | None = None
            if "2t" in fields:
                temp_arr = bilinear_interpolate_points(fields["2t"], lats, lons) - 273.15
            ghi_arr: np.ndarray | None = None
            if "ssrd" in fields and step > 0 and interval_hours > 0:
                raw_ssrd = bilinear_interpolate_points(fields["ssrd"], lats, lons)
                ghi_arr = np.maximum(0.0, raw_ssrd / float(interval_hours * 3600))
            gust_arr: np.ndarray | None = None
            if "10fg" in fields:
                gust_arr = bilinear_interpolate_points(fields["10fg"], lats, lons)

            valid_time = run + timedelta(hours=step)

            def value_at(array: np.ndarray | None, index: int) -> float | None:
                if array is None:
                    return None
                value = float(array[index])
                return value if math.isfinite(value) else None

            for index, location in enumerate(locations):
                speed_100 = value_at(speed100, index)
                if speed_100 is None:
                    continue
                speed_100 = round(speed_100, 2)
                dir_value = value_at(direction, index)
                temp_value = value_at(temp_arr, index)
                ghi_value = value_at(ghi_arr, index)
                gust_value = value_at(gust_arr, index)
                records.append(
                    WeatherRecord(
                        forecast_for_utc=valid_time,
                        location_type=location.location_type,
                        location_id=location.location_id,
                        provider=self.name,
                        model_run_utc=run,
                        wind_10m_ms=round(extrapolate_wind_speed(speed_100, 100.0, 10.0, self._alpha) or 0.0, 2),
                        wind_80m_ms=round(extrapolate_wind_speed(speed_100, 100.0, 80.0, self._alpha) or 0.0, 2),
                        wind_100m_ms=speed_100,
                        wind_120m_ms=round(extrapolate_wind_speed(speed_100, 100.0, 120.0, self._alpha) or 0.0, 2),
                        wind_dir_100m_deg=normalize_direction(dir_value) if dir_value is not None else None,
                        wind_gust_ms=round(gust_value, 2) if gust_value is not None else None,
                        ghi_wm2=round(ghi_value, 1) if ghi_value is not None else None,
                        temp_c=round(temp_value, 1) if temp_value is not None else None,
                        wind_regime=classify_wind_regime(speed_100),
                        model_name=self.model_name,
                    )
                )
            if position % 10 == 0:
                logger.info("ECMWF Open Data: adım %s/%s işlendi (%s kayıt).", step, schedule[-1]["step"], len(records))

        return records

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()


__all__ = [
    "GribField",
    "OpenDataGribProvider",
    "PARAMS_OF_INTEREST",
    "bilinear_interpolate",
    "bilinear_interpolate_points",
    "decode_grib_message",
    "make_synthetic_grib_field",
]
