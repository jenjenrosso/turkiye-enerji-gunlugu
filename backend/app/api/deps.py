"""FastAPI dependencies: DB sessions, token verifier, current user."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.database import create_session_factory, get_engine
from app.core.security import AuthError, FirebaseTokenVerifier, TokenVerifier, VerifiedIdentity
from app.etl.time_utils import ensure_utc, utcnow
from app.models import User

bearer_scheme = HTTPBearer(
    auto_error=False,
    description="Google Sign-In sonrası alınan Firebase ID token: `Authorization: Bearer <idToken>`",
)


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_now(request: Request) -> datetime:
    """Current UTC time; tests can override ``app.state.now_fn`` for deterministic windows."""
    now_fn = getattr(request.app.state, "now_fn", None)
    if now_fn is not None:
        return ensure_utc(now_fn())
    return utcnow()


def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        engine = getattr(request.app.state, "engine", None) or get_engine()
        factory = create_session_factory(engine)
        request.app.state.session_factory = factory
    return factory


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    factory = get_session_factory(request)
    async with factory() as session:
        yield session


def get_weather_provider(request: Request) -> Any | None:
    """Optional injected weather provider (tests / mock mode) for on-demand fetches."""
    return getattr(request.app.state, "weather_provider", None)


def get_token_verifier(request: Request) -> TokenVerifier:
    verifier = getattr(request.app.state, "token_verifier", None)
    if verifier is None:
        verifier = FirebaseTokenVerifier(request.app.state.settings)
        request.app.state.token_verifier = verifier
    return verifier


async def get_current_identity(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> VerifiedIdentity:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Kimlik doğrulama gerekli: Authorization: Bearer <Firebase ID token>",
            headers={"WWW-Authenticate": "Bearer"},
        )
    verifier = get_token_verifier(request)
    try:
        return await verifier.verify(credentials.credentials)
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Geçersiz kimlik token'ı: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def get_current_user(
    identity: VerifiedIdentity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> User:
    """Resolve (or lazily provision) the local user for a verified Firebase identity."""
    user = (await session.execute(select(User).where(User.firebase_uid == identity.uid))).scalar_one_or_none()
    if user is None:
        user = User(
            firebase_uid=identity.uid,
            email=identity.email,
            display_name=identity.display_name,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
    return user
