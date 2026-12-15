"""Smoke tests for liveness / readiness probes, OpenAPI docs and error envelope."""

from __future__ import annotations

import json

from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


class _BrokenConnectionContext:
    async def __aenter__(self):
        raise OSError("connection refused: postgresql://enerji:supersecret@db:5432/enerji_radar")

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


class BrokenEngine:
    """Minimal AsyncEngine stand-in whose connections always fail."""

    def connect(self) -> _BrokenConnectionContext:
        return _BrokenConnectionContext()


class BrokenRedis:
    """Minimal Redis stand-in whose PING always fails."""

    async def ping(self) -> bool:
        raise ConnectionError("redis unavailable: redis://default:supersecret@redis:6379/0")

    async def aclose(self) -> None:
        return None


async def test_liveness_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "enerji-radar-tr-api"
    assert body["version"] == "0.1.0"
    assert body["environment"] == "test"
    assert body["timestamp_utc"]


async def test_readiness_returns_200_when_db_and_redis_are_healthy(client: AsyncClient) -> None:
    response = await client.get("/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["redis"]["status"] == "ok"
    assert body["checks"]["database"]["latency_ms"] >= 0
    assert body["checks"]["redis"]["error"] is None


async def test_readiness_returns_503_when_redis_fails(test_settings: Settings, db_engine) -> None:
    app = create_app(test_settings, engine=db_engine, redis_client=BrokenRedis())
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["redis"]["status"] == "error"
    assert "redis unavailable" in body["checks"]["redis"]["error"]
    assert "supersecret" not in json.dumps(body)


async def test_readiness_returns_503_when_database_fails(test_settings: Settings, fake_redis) -> None:
    app = create_app(test_settings, engine=BrokenEngine(), redis_client=fake_redis)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["database"]["status"] == "error"
    assert body["checks"]["redis"]["status"] == "ok"
    # Credentials embedded in connection strings must never leak into responses.
    assert "supersecret" not in json.dumps(body)


async def test_readiness_returns_503_when_both_fail(test_settings: Settings) -> None:
    app = create_app(test_settings, engine=BrokenEngine(), redis_client=BrokenRedis())
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["checks"]["database"]["status"] == "error"
    assert body["checks"]["redis"]["status"] == "error"


async def test_root_endpoint(client: AsyncClient) -> None:
    response = await client.get("/")

    assert response.status_code == 200
    assert response.json()["health"] == "/health"
    assert response.json()["readiness"] == "/health/ready"


async def test_openapi_documents_health_endpoints(client: AsyncClient) -> None:
    response = await client.get("/openapi.json")

    assert response.status_code == 200
    spec = response.json()
    assert "/health" in spec["paths"]
    assert "/health/ready" in spec["paths"]
    ready_responses = spec["paths"]["/health/ready"]["get"]["responses"]
    assert "200" in ready_responses
    assert "503" in ready_responses


async def test_unknown_route_uses_consistent_error_envelope(client: AsyncClient) -> None:
    response = await client.get("/does-not-exist")

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Not Found", "details": None}
    }


async def test_swagger_docs_are_served(client: AsyncClient) -> None:
    response = await client.get("/docs")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
