"""Versioned API router (``/api/v1``) — all Phase-3 public and authenticated endpoints."""

from fastapi import APIRouter

from app.api.v1 import dashboard, macro, markets, me, meta, organizations, plants, solar, wind

api_router = APIRouter()
api_router.include_router(dashboard.router)
api_router.include_router(markets.router)
api_router.include_router(plants.router)
api_router.include_router(organizations.router)
api_router.include_router(wind.router)
api_router.include_router(macro.router)
api_router.include_router(meta.router)
api_router.include_router(me.router)
api_router.include_router(solar.router)

__all__ = ["api_router"]
