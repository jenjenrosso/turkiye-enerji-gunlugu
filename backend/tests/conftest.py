"""Shared pytest fixtures: in-memory SQLite engine, fake Redis and API client."""

from __future__ import annotations

from collections.abc import AsyncIterator

import fakeredis.aioredis
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings
from app.core.database import create_engine_from_url, create_session_factory
from app.main import create_app
from app.models import Base


@pytest.fixture
def test_settings() -> Settings:
    """Deterministic settings that never read a developer's .env file."""
    return Settings(
        _env_file=None,
        app_name="enerji-radar-tr-api",
        app_version="0.1.0",
        app_env="test",
        debug=False,
        log_level="WARNING",
        database_url="sqlite+aiosqlite:///:memory:",
        redis_url="redis://localhost:6399/15",
        health_check_timeout_seconds=1.0,
        cors_origins="",
    )


@pytest_asyncio.fixture
async def db_engine() -> AsyncIterator[AsyncEngine]:
    """In-memory SQLite database with the full ORM schema created."""
    engine = create_engine_from_url("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    factory = create_session_factory(db_engine)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture
async def fake_redis() -> AsyncIterator[fakeredis.aioredis.FakeRedis]:
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        yield client
    finally:
        await client.aclose()


@pytest_asyncio.fixture
async def app(test_settings: Settings, db_engine: AsyncEngine, fake_redis):
    return create_app(test_settings, engine=db_engine, redis_client=fake_redis)


@pytest_asyncio.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client
