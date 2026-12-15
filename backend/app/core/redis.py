"""Async Redis client helpers."""

from __future__ import annotations

from redis.asyncio import Redis

from app.core.config import Settings, get_settings


def create_redis_client(
    url: str,
    *,
    socket_timeout: float = 2.0,
) -> Redis:
    """Create a Redis client with bounded connect/read timeouts."""
    return Redis.from_url(
        url,
        decode_responses=True,
        socket_timeout=socket_timeout,
        socket_connect_timeout=socket_timeout,
        health_check_interval=30,
        retry_on_timeout=False,
    )


def create_redis_client_from_settings(settings: Settings | None = None) -> Redis:
    settings = settings or get_settings()
    return create_redis_client(settings.redis_url, socket_timeout=settings.redis_socket_timeout_seconds)


async def ping_redis(client: Redis) -> bool:
    """Return ``True`` when the server answers ``PING``."""
    return bool(await client.ping())


_default_redis: Redis | None = None


def get_redis_client() -> Redis:
    """Return the process-wide Redis client, creating it on first use."""
    global _default_redis
    if _default_redis is None:
        _default_redis = create_redis_client_from_settings()
    return _default_redis


async def close_redis_client(client: Redis | None = None) -> None:
    """Close ``client`` (or the default client) and reset the cached handle."""
    global _default_redis
    target = client or _default_redis
    if target is not None:
        await target.aclose()
    if client is None or client is _default_redis:
        _default_redis = None
