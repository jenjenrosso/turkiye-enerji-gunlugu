"""IP-based rate limiting middleware built on slowapi's ``Limiter``.

slowapi's bundled ``SlowAPIMiddleware`` locates the route handler by scanning
``app.routes``; FastAPI ≥0.168 wraps included routers in ``_IncludedRouter``
objects without an ``endpoint`` attribute, so the stock middleware silently
skips limits. This thin ``BaseHTTPMiddleware`` invokes the same slowapi
``Limiter`` with its ``url`` key style and default limits for every ``/api/*``
request (health probes, docs and the root path are exempt).
"""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.errors import error_payload
from slowapi.errors import RateLimitExceeded


async def _rate_limit_endpoint() -> None:  # pragma: no cover - placeholder for slowapi endpoint naming
    return None


class SlowAPIRateLimitMiddleware(BaseHTTPMiddleware):
    """Apply the application's slowapi default limits per client IP + URL path."""

    def __init__(self, app, *, exempt_paths: tuple[str, ...] = ("/health", "/health/ready", "/")):
        super().__init__(app)
        self._exempt_paths = set(exempt_paths)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        limiter = getattr(request.app.state, "limiter", None)
        path = request.url.path
        if (
            limiter is None
            or not limiter.enabled
            or request.method == "OPTIONS"
            or path in self._exempt_paths
            or not path.startswith("/api/")
        ):
            return await call_next(request)

        try:
            limiter._check_request_limit(request, _rate_limit_endpoint, True)
        except RateLimitExceeded as exc:
            return JSONResponse(
                status_code=429,
                content=error_payload(
                    "rate_limited",
                    "İstek hızı sınırı aşıldı. Lütfen kısa bir süre sonra tekrar deneyin.",
                    str(getattr(exc, "detail", ""))[:120],
                ),
                headers={"Retry-After": "60"},
            )

        response = await call_next(request)
        rate_limit_state = getattr(request.state, "view_rate_limit", None)
        if rate_limit_state is not None:
            try:
                response = limiter._inject_headers(response, rate_limit_state)
            except Exception:  # noqa: BLE001 - header injection is best effort
                pass
        return response
