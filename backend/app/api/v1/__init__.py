"""Versioned API router (``/api/v1``).

Feature routers (dashboard, markets, plants, weather, gas, dams, tariffs,
europe, alerts, auth) are attached here in later phases.
"""

from fastapi import APIRouter

api_router = APIRouter()

__all__ = ["api_router"]
