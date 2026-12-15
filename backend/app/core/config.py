"""Application configuration loaded from environment variables / ``.env``.

All settings are read once (cached) through :func:`get_settings`. Tests and
tooling can call ``get_settings.cache_clear()`` after changing environment
variables.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["dev", "test", "prod"]
WeatherProviderName = Literal["open_meteo_free", "open_data_grib", "met_norway"]


class Settings(BaseSettings):
    """Strongly typed runtime configuration (12-factor style)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
        case_sensitive=False,
    )

    # ------------------------------------------------------------------ App
    app_name: str = "enerji-radar-tr-api"
    app_version: str = "0.1.0"
    app_env: Environment = "dev"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"

    # ------------------------------------------------------------- Database
    database_url: str = "postgresql+asyncpg://enerji:enerji@localhost:5432/enerji_radar"
    db_echo: bool = False
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=200)
    db_pool_recycle_seconds: int = Field(default=1800, ge=60)

    # ---------------------------------------------------------------- Redis
    redis_url: str = "redis://localhost:6379/0"
    redis_socket_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    # ----------------------------------------------------------------- HTTP
    cors_origins: str = ""
    health_check_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    # -------------------------------------------- Compliance / feature flags
    # Used from Phase 1-2 onward; declared here so .env.example is complete.
    ads_enabled: bool = False
    weather_provider: WeatherProviderName = "open_meteo_free"
    r2_enabled: bool = False
    fcm_enabled: bool = False

    # ---------------------------------------------------- EPİAŞ Transparency
    epias_cas_url: str = "https://giris.epias.com.tr/cas/v1/tickets"
    epias_electricity_base_url: str = "https://seffaflik.epias.com.tr/electricity-service/v1"
    epias_natural_gas_base_url: str = "https://seffaflik.epias.com.tr/natural-gas-service/v1"
    epias_reporting_base_url: str = "https://seffaflik.epias.com.tr/reporting-service/v1"
    epias_username: str | None = None
    epias_password: str | None = None
    epias_rate_limit_per_second: float = Field(default=5.0, gt=0, le=50)
    epias_tgt_ttl_seconds: int = Field(default=6000, ge=60, le=6900)
    epias_max_retries: int = Field(default=4, ge=0, le=10)
    epias_max_concurrency: int = Field(default=4, ge=1, le=32)
    epias_request_timeout_seconds: float = Field(default=30.0, gt=0, le=180)

    # ------------------------------------------------------- Other data APIs
    tcmb_evds_api_key: str | None = None
    tcmb_evds_base_url: str = "https://evds2.tcmb.gov.tr/service/evds"
    tcmb_evds_series: str = "TP.DK.USD.A-TP.DK.EUR.A"
    entsoe_api_key: str | None = None
    entsoe_base_url: str = "https://web-api.tp.entsoe.eu/api"

    # ------------------------------------------------------- Weather (Phase 2)
    weather_max_hours: int = Field(default=168, ge=24, le=240)
    weather_cache_ttl_hours: int = Field(default=6, ge=1, le=24)
    weather_http_timeout_seconds: float = Field(default=40.0, gt=0, le=180)
    open_meteo_base_url: str = "https://api.open-meteo.com/v1/forecast"
    met_norway_base_url: str = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
    met_norway_user_agent: str = (
        "enerji-radar-tr/1.0 (bagimsiz enerji analizi; https://github.com/jenjenrosso/turkiye-enerji-gunlugu)"
    )
    ecmwf_open_data_base_url: str = "https://data.ecmwf.int/forecasts"

    # ------------------------------------------------------- Auth / API (Phase 3)
    firebase_project_id: str | None = None
    firebase_credentials_file: str | None = None
    firebase_certs_url: str = (
        "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"
    )
    rate_limit_enabled: bool = True
    rate_limit_default: str = "240/minute"
    rate_limit_auth: str = "60/minute"
    alerts_cooldown_hours: int = Field(default=6, ge=1, le=48)
    weather_ondemand_enabled: bool = True
    min_app_version: str = "1.0.0"
    privacy_policy_url: str = "https://jenjenrosso.github.io/turkiye-enerji-gunlugu/privacy.html"
    api_public_base_url: str = "https://api.enerjiradar.example"

    # ----------------------------------------------- Cloudflare R2 (optional)
    r2_account_id: str | None = None
    r2_access_key_id: str | None = None
    r2_secret_access_key: str | None = None
    r2_bucket: str | None = None
    r2_public_base_url: str | None = None

    @field_validator("api_v1_prefix")
    @classmethod
    def _normalize_api_prefix(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith("/"):
            value = "/" + value
        return value.rstrip("/") or "/api/v1"

    @field_validator("log_level")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        normalized = value.strip().upper()
        allowed = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}
        if normalized not in allowed:
            raise ValueError(f"log_level must be one of {sorted(allowed)}")
        return normalized

    @property
    def cors_origin_list(self) -> list[str]:
        """CORS origins parsed from the comma-separated ``CORS_ORIGINS`` value."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env == "prod"

    @property
    def epias_configured(self) -> bool:
        """True when EPİAŞ credentials are present (empty strings count as missing)."""
        return bool(self.epias_username and self.epias_password)

    @property
    def tcmb_configured(self) -> bool:
        return bool(self.tcmb_evds_api_key)

    @property
    def entsoe_configured(self) -> bool:
        return bool(self.entsoe_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached application settings singleton."""
    return Settings()
