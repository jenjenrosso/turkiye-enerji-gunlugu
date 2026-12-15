"""Response schemas for liveness and readiness probes."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = Field(examples=["enerji-radar-tr-api"])
    version: str = Field(examples=["0.1.0"])
    environment: str = Field(examples=["prod"])
    timestamp_utc: datetime


class ComponentHealth(BaseModel):
    status: Literal["ok", "error"]
    latency_ms: float | None = Field(default=None, ge=0, examples=[1.42])
    error: str | None = Field(default=None, examples=["Connection refused"])


class ReadinessChecks(BaseModel):
    database: ComponentHealth
    redis: ComponentHealth


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    service: str
    version: str
    environment: str
    timestamp_utc: datetime
    checks: ReadinessChecks
