"""Tiny JSON cache helper over the app's Redis client (graceful when Redis is down)."""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request

logger = logging.getLogger(__name__)


def _redis(request: Request) -> Any | None:
    return getattr(request.app.state, "redis", None)


async def cache_get_json(request: Request, key: str) -> Any | None:
    redis = _redis(request)
    if redis is None:
        return None
    try:
        raw = await redis.get(key)
    except Exception as exc:  # noqa: BLE001 - cache failures must not break requests
        logger.debug("Redis cache okunamadı (%s): %s", key, type(exc).__name__)
        return None
    if raw is None:
        return None
    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


async def cache_set_json(request: Request, key: str, value: Any, ttl_seconds: int) -> None:
    redis = _redis(request)
    if redis is None or ttl_seconds <= 0:
        return
    try:
        await redis.set(key, json.dumps(value, ensure_ascii=False, default=str), ex=ttl_seconds)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis cache yazılamadı (%s): %s", key, type(exc).__name__)


async def cached_json(
    request: Request,
    key: str,
    ttl_seconds: int,
    producer: Callable[[], Awaitable[Any]],
) -> Any:
    """Return the cached JSON value for ``key`` or compute, cache and return it."""
    hit = await cache_get_json(request, key)
    if hit is not None:
        return hit
    value = await producer()
    await cache_set_json(request, key, value, ttl_seconds)
    return value
