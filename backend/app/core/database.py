"""Async SQLAlchemy engine / session management.

PostgreSQL (asyncpg) is used in production. The same helpers work with SQLite
(aiosqlite) so unit tests can run without external services.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings


def create_engine_from_url(
    url: str,
    *,
    echo: bool = False,
    pool_size: int = 5,
    max_overflow: int = 10,
    pool_recycle_seconds: int = 1800,
) -> AsyncEngine:
    """Create an async engine with dialect-appropriate pooling options."""
    if url.startswith("sqlite"):
        kwargs: dict[str, object] = {"echo": echo, "future": True}
        if ":memory:" in url:
            kwargs["poolclass"] = StaticPool
            kwargs["connect_args"] = {"check_same_thread": False}
        engine = create_async_engine(url, **kwargs)  # type: ignore[arg-type]

        # SQLite disables foreign-key enforcement per connection by default;
        # enable it so ON DELETE CASCADE/SET NULL behave like PostgreSQL.
        @event.listens_for(engine.sync_engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine

    return create_async_engine(
        url,
        echo=echo,
        future=True,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_recycle=pool_recycle_seconds,
    )


def create_engine_from_settings(settings: Settings | None = None) -> AsyncEngine:
    """Build the application engine from :class:`Settings`."""
    settings = settings or get_settings()
    return create_engine_from_url(
        settings.database_url,
        echo=settings.db_echo,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_recycle_seconds=settings.db_pool_recycle_seconds,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory bound to ``engine``."""
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def ping_database(engine: AsyncEngine) -> None:
    """Execute ``SELECT 1`` and raise on failure (used by readiness checks)."""
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


# --------------------------------------------------------------------------
# Lazily initialised process-wide defaults (used by CLI tools / dependencies)
# --------------------------------------------------------------------------
_default_engine: AsyncEngine | None = None
_default_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    """Return the process-wide engine, creating it on first use."""
    global _default_engine
    if _default_engine is None:
        _default_engine = create_engine_from_settings()
    return _default_engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the process-wide session factory, creating it on first use."""
    global _default_session_factory
    if _default_session_factory is None:
        _default_session_factory = create_session_factory(get_engine())
    return _default_session_factory


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding a request-scoped async session."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def dispose_engine(engine: AsyncEngine | None = None) -> None:
    """Dispose ``engine`` (or the default engine) and reset cached handles."""
    global _default_engine, _default_session_factory
    target = engine or _default_engine
    if target is not None:
        await target.dispose()
    if engine is None or engine is _default_engine:
        _default_engine = None
        _default_session_factory = None
