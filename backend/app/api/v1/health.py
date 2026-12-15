"""Liveness (``/health``) and readiness (``/health/ready``) endpoints."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from time import perf_counter

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.database import get_engine, ping_database
from app.core.redis import get_redis_client, ping_redis
from app.models.base import utcnow
from app.schemas.health import (
    ComponentHealth,
    HealthResponse,
    ReadinessChecks,
    ReadinessResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["system"])

_CREDENTIALS_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^/@\s]+)@")


def _sanitize_error(exc: BaseException) -> str:
    """Return a short error message with any embedded credentials removed."""
    message = str(exc) or exc.__class__.__name__
    message = _CREDENTIALS_RE.sub(r"\1***@", message)
    return message[:300]


async def _run_check(name: str, check: Callable[[], Awaitable[object]], timeout: float) -> ComponentHealth:
    started = perf_counter()
    try:
        await asyncio.wait_for(check(), timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - every failure must turn into a health report
        elapsed_ms = round((perf_counter() - started) * 1000, 2)
        logger.warning("Readiness check '%s' failed (%s): %s", name, type(exc).__name__, _sanitize_error(exc))
        return ComponentHealth(status="error", latency_ms=elapsed_ms, error=_sanitize_error(exc))
    elapsed_ms = round((perf_counter() - started) * 1000, 2)
    return ComponentHealth(status="ok", latency_ms=elapsed_ms)


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness probe",
    description="Returns 200 as soon as the process is able to serve HTTP requests; does not touch dependencies.",
)
async def health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    return HealthResponse(
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        timestamp_utc=utcnow(),
    )


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "Bir veya daha fazla bağımlılık kullanılamıyor."}},
    summary="Readiness probe (PostgreSQL + Redis)",
    description="Executes SELECT 1 on PostgreSQL and PING on Redis; returns 503 when either dependency fails.",
)
async def health_ready(request: Request) -> JSONResponse | ReadinessResponse:
    state = request.app.state
    settings = state.settings
    engine = getattr(state, "engine", None) or get_engine()
    redis_client = getattr(state, "redis", None) or get_redis_client()
    timeout = settings.health_check_timeout_seconds

    database_health, redis_health = await asyncio.gather(
        _run_check("database", lambda: ping_database(engine), timeout),
        _run_check("redis", lambda: ping_redis(redis_client), timeout),
    )
    is_ready = database_health.status == "ok" and redis_health.status == "ok"
    payload = ReadinessResponse(
        status="ready" if is_ready else "not_ready",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        timestamp_utc=utcnow(),
        checks=ReadinessChecks(database=database_health, redis=redis_health),
    )
    if not is_ready:
        return JSONResponse(status_code=503, content=payload.model_dump(mode="json"))
    return payload
