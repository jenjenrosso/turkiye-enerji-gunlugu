"""Time, parsing and small data helpers shared by the ETL layer.

EPİAŞ uses Europe/Istanbul market time (UTC+03:00, no DST since 2016) for
``startDate``/``endDate`` parameters and for the ``date`` fields of most
responses. Everything stored in the database is normalized to UTC.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from typing import Any, TypeVar

# Turkey has used a fixed UTC+03:00 offset since 2016 (no DST). Using a fixed
# offset avoids depending on the system IANA tz database (missing on Windows).
TURKEY_TZ = timezone(timedelta(hours=3), name="TRT")
UTC = timezone.utc

T = TypeVar("T")

_TIMESTAMP_KEYS: tuple[str, ...] = ("date", "time", "hour", "period", "timestamp", "datetime", "startDate", "statDate")
_DATE_ONLY_FORMATS: tuple[str, ...] = ("%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%Y%m%d")
_TIME_OF_DAY_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::\d{2})?$")
_ISO_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def utcnow() -> datetime:
    return datetime.now(UTC)


def turkey_now() -> datetime:
    return datetime.now(TURKEY_TZ)


def turkey_today() -> date:
    return turkey_now().date()


def ensure_utc(value: datetime) -> datetime:
    """Attach UTC to naive datetimes and convert aware ones to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def parse_epias_datetime(value: Any) -> datetime | None:
    """Parse an EPİAŞ/ISO timestamp into an aware UTC ``datetime``.

    * Strings with an explicit offset (``2026-07-01T00:00:00+03:00``, ``...Z``) keep it.
    * Naive datetimes are interpreted as Europe/Istanbul market time.
    * Date-only strings are interpreted as midnight Europe/Istanbul.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=TURKEY_TZ).astimezone(UTC)
        return value.astimezone(UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=TURKEY_TZ).astimezone(UTC)

    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        head = text[:10]
        for fmt in _DATE_ONLY_FORMATS:
            try:
                parsed_date = datetime.strptime(head, fmt).date()
            except ValueError:
                continue
            return datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=TURKEY_TZ).astimezone(UTC)
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TURKEY_TZ)
    return parsed.astimezone(UTC)


def parse_date(value: Any) -> date | None:
    """Parse a calendar date (no time component) from common EPİAŞ/EPDK formats."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return ensure_utc(value).astimezone(TURKEY_TZ).date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for fmt in _DATE_ONLY_FORMATS:
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    parsed_dt = parse_epias_datetime(text)
    return parsed_dt.astimezone(TURKEY_TZ).date() if parsed_dt is not None else None


def to_turkey_date(value: date | datetime | str) -> date:
    """Return the Europe/Istanbul calendar date of ``value``."""
    if isinstance(value, datetime):
        return ensure_utc(value).astimezone(TURKEY_TZ).date()
    if isinstance(value, date):
        return value
    parsed_dt = parse_epias_datetime(value)
    if parsed_dt is not None:
        return parsed_dt.astimezone(TURKEY_TZ).date()
    parsed_date = parse_date(value)
    if parsed_date is None:
        raise ValueError(f"Cannot interpret date value: {value!r}")
    return parsed_date


def epias_date_param(value: date | datetime | str) -> str:
    """Format a date as the ``YYYY-MM-DDT00:00:00+03:00`` string EPİAŞ expects."""
    day = to_turkey_date(value)
    return f"{day.isoformat()}T00:00:00+03:00"


def turkey_day_utc_bounds(day: date) -> tuple[datetime, datetime]:
    """UTC bounds ``[start, end)`` covering the Europe/Istanbul calendar day ``day``."""
    start_local = datetime(day.year, day.month, day.day, tzinfo=TURKEY_TZ)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def daterange(start_day: date, end_day: date) -> list[date]:
    """Inclusive list of calendar dates from ``start_day`` to ``end_day``."""
    if end_day < start_day:
        return []
    return [start_day + timedelta(days=offset) for offset in range((end_day - start_day).days + 1)]


def month_bounds(day: date) -> tuple[date, date]:
    """First and last calendar day of the month containing ``day``."""
    first = day.replace(day=1)
    if first.month == 12:
        next_first = date(first.year + 1, 1, 1)
    else:
        next_first = date(first.year, first.month + 1, 1)
    return first, next_first - timedelta(days=1)


def previous_month(day: date) -> date:
    """First day of the month preceding ``day``'s month."""
    first = day.replace(day=1)
    return (first - timedelta(days=1)).replace(day=1)


def chunked(items: Sequence[T] | Iterable[T], size: int) -> list[list[T]]:
    """Split ``items`` into lists of at most ``size`` elements."""
    if size < 1:
        raise ValueError("size must be >= 1")
    values = list(items)
    return [values[index : index + size] for index in range(0, len(values), size)]


def pick(mapping: Any, *keys: str, default: Any = None) -> Any:
    """Return the first present, non-empty value among ``keys`` (case-insensitive fallback)."""
    if not isinstance(mapping, Mapping):
        return default
    for key in keys:
        if key in mapping:
            value = mapping[key]
            if value is not None and value != "":
                return value
    lowered = {str(k).lower(): v for k, v in mapping.items() if k is not None}
    for key in keys:
        value = lowered.get(key.lower())
        if value is not None and value != "":
            return value
    return default


def to_float(value: Any) -> float | None:
    """Best-effort numeric parsing for EPİAŞ / EPDK values (handles TR & EN formats)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if number == number else None  # reject NaN
    text = str(value).strip().replace("\u00a0", "").replace(" ", "")
    if not text or text in {"-", "—", "n/a", "N/A", "null", "None"}:
        return None
    text = text.replace("%", "")
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        return None
    return number if number == number else None


def to_bool(value: Any) -> bool | None:
    """Parse common boolean spellings; returns ``None`` when value is absent."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if value in (0, 1):
            return bool(value)
        return None
    text = str(value).strip().casefold()
    if not text:
        return None
    if text in {"1", "true", "yes", "y", "evet", "var", "aktif", "active", "x", "✓"}:
        return True
    if text in {"0", "false", "no", "n", "hayır", "hayir", "yok", "pasif", "inactive", "-"}:
        return False
    return None


def first_float(mapping: Any, *keys: str) -> float | None:
    """Return ``to_float(pick(mapping, *keys))``."""
    return to_float(pick(mapping, *keys))


def extract_timestamp(item: Mapping[str, Any], *, extra_keys: Sequence[str] = ()) -> datetime | None:
    """Extract the row timestamp from the many shapes EPİAŞ endpoints use.

    Handles full ISO stamps in ``date``/``time``/``hour``/``period`` and the
    ``date`` + ``hour='HH:MM'`` (Europe/Istanbul) combination.
    """
    keys = (*_TIMESTAMP_KEYS, *extra_keys)
    # 1) Prefer full datetime values (skip bare "HH:MM" and date-only strings).
    for key in keys:
        value = item.get(key)
        if isinstance(value, str):
            text = value.strip()
            if _TIME_OF_DAY_RE.match(text) or _ISO_DATE_ONLY_RE.match(text):
                continue
        parsed = parse_epias_datetime(value) if value is not None else None
        if parsed is not None:
            return parsed
    # 2) date-only + hour/time-of-day ("HH:MM") combination in Europe/Istanbul time.
    base = parse_epias_datetime(pick(item, "date", "period", "startDate", "statDate"))
    time_part = pick(item, "hour", "time")
    if base is not None and isinstance(time_part, str):
        match = _TIME_OF_DAY_RE.match(time_part.strip())
        if match:
            local = base.astimezone(TURKEY_TZ)
            combined = datetime(
                local.year,
                local.month,
                local.day,
                int(match.group(1)),
                int(match.group(2)),
                tzinfo=TURKEY_TZ,
            )
            return combined.astimezone(UTC)
    if base is not None:
        return base
    # 3) Fallback: any date-only value in the remaining keys.
    for key in keys:
        parsed = parse_epias_datetime(item.get(key)) if item.get(key) is not None else None
        if parsed is not None:
            return parsed
    return None
