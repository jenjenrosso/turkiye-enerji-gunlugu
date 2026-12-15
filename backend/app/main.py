"""FastAPI application factory & ASGI entrypoint (``app.main:app``)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.v1 import api_router
from app.api.v1.health import router as health_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.database import create_engine_from_settings
from app.core.redis import create_redis_client_from_settings

logger = logging.getLogger(__name__)

DESCRIPTION = """
**Enerji Radar TR** — Türkiye enerji piyasası için bağımsız analiz platformu API'si.

Bu uygulama EPDK, EPİAŞ, TEİAŞ veya hiçbir kamu kurumuyla resmi bağlantılı değildir;
kamuya açık kaynaklardan derlenen verileri sunan bağımsız bir analiz platformudur.

* Faz 0: Sağlık kontrolleri (`/health`, `/health/ready`), veritabanı şeması, seed verisi
* Faz 1+: Piyasa, santral, meteoroloji, makro veri ve alarm endpoint'leri `/api/v1` altında eklenir
""".strip()


def _configure_logging(settings: Settings) -> None:
    level = getattr(logging, settings.log_level, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


def create_app(
    settings: Settings | None = None,
    *,
    engine: AsyncEngine | None = None,
    redis_client: Redis | None = None,
) -> FastAPI:
    """Build a configured FastAPI application.

    ``engine`` and ``redis_client`` can be injected (used by tests). When omitted
    they are created from settings during application startup and disposed on
    shutdown.
    """
    settings = settings or get_settings()
    _configure_logging(settings)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        owns_engine = application.state.engine is None
        owns_redis = application.state.redis is None
        if owns_engine:
            application.state.engine = create_engine_from_settings(settings)
        if owns_redis:
            application.state.redis = create_redis_client_from_settings(settings)
        logger.info(
            "%s v%s starting (env=%s)",
            settings.app_name,
            settings.app_version,
            settings.app_env,
        )
        try:
            yield
        finally:
            if owns_redis and application.state.redis is not None:
                await application.state.redis.aclose()
            if owns_engine and application.state.engine is not None:
                await application.state.engine.dispose()
            logger.info("%s stopped", settings.app_name)

    app = FastAPI(
        title="Enerji Radar TR API",
        description=DESCRIPTION,
        version=settings.app_version,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
        contact={"name": "Enerji Radar TR", "url": "https://github.com/enerji-radar-tr"},
        license_info={"name": "Proprietary — independent analysis platform"},
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.redis = redis_client

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["*"],
        )
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, Any]:
        return {
            "service": settings.app_name,
            "version": settings.app_version,
            "docs": "/docs",
            "health": "/health",
            "readiness": "/health/ready",
        }

    return app


app = create_app()
