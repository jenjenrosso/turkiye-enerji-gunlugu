"""FastAPI application factory & ASGI entrypoint (``app.main:app``)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.v1 import api_router
from app.api.v1.health import router as health_router
from app.core.config import Settings, get_settings
from app.core.database import create_engine_from_settings
from app.core.errors import error_payload, register_exception_handlers
from app.core.rate_limit import SlowAPIRateLimitMiddleware
from app.core.redis import create_redis_client_from_settings

logger = logging.getLogger(__name__)

DESCRIPTION = """
**Enerji Radar TR** — Türkiye enerji piyasası için bağımsız analiz platformu API'si.

Bu uygulama EPDK, EPİAŞ, TEİAŞ veya hiçbir kamu kurumuyla resmi bağlantılı değildir;
kamuya açık kaynaklardan derlenen verileri sunan bağımsız bir analiz platformudur.

### Yetkilendirme
- Piyasa, santral, RİTM, hava durumu, doğal gaz, baraj, tarife ve Avrupa kıyas uçları **anonim** erişime açıktır.
- `/api/v1/me/*` ve `/api/v1/auth/sync` uçları **Firebase ID token** ister (`Authorization: Bearer <idToken>`).

### Veri etiketleri
- **Gerçek Zamanlı Üretim**: Lisanslı SCADA, saatlik, ~1–2 saat gecikmeli; lisanssız santraller görünmez.
- **Kesinleşmiş Aylık Üretim (UEVM)**: lisanssız dahil, ay kapanışında kesinleşir.
- **Piyasa Yön Sinyali**: olasılıksal göstergedir; resmi SMF veya Sistem Yönü değildir.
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
    weather_provider: Any | None = None,
    token_verifier: Any | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> FastAPI:
    """Build a configured FastAPI application.

    ``engine``, ``redis_client``, ``weather_provider``, ``token_verifier`` and
    ``now_fn`` can be injected (used by tests / offline mode). When engine or
    Redis are omitted they are created from settings during startup and
    disposed on shutdown.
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
        contact={"name": "Enerji Radar TR", "url": "https://github.com/jenjenrosso/turkiye-enerji-gunlugu"},
        license_info={"name": "Proprietary — independent analysis platform"},
        swagger_ui_parameters={"persistAuthorization": True, "displayRequestDuration": True},
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.redis = redis_client
    app.state.weather_provider = weather_provider
    app.state.token_verifier = token_verifier
    app.state.now_fn = now_fn
    app.state.session_factory = None

    # ---------------------------------------------------- IP based rate limit
    limiter = Limiter(
        key_func=get_remote_address,
        default_limits=[settings.rate_limit_default] if settings.rate_limit_enabled else [],
        headers_enabled=True,
        enabled=settings.rate_limit_enabled,
        key_prefix="enerji-radar",
    )
    app.state.limiter = limiter

    @app.exception_handler(RateLimitExceeded)
    async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            content=error_payload(
                "rate_limited",
                "İstek hızı sınırı aşıldı. Lütfen kısa bir süre sonra tekrar deneyin.",
                str(getattr(exc, "detail", "")),
            ),
            headers={"Retry-After": "60"},
        )

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["*"],
        )
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    if settings.rate_limit_enabled:
        app.add_middleware(SlowAPIRateLimitMiddleware)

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
            "api": settings.api_v1_prefix,
        }

    return app


app = create_app()
