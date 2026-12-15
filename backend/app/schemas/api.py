"""Pydantic v2 request/response schemas for the public and authenticated API (Phase 3)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Common
# ---------------------------------------------------------------------------
class SourceAttribution(BaseModel):
    name: str
    url: str
    usage: str


class UserSyncRequest(BaseModel):
    fcm_token: str | None = Field(default=None, max_length=4096, description="FCM cihaz token'ı (opsiyonel)")
    email: str | None = Field(default=None, max_length=320)
    display_name: str | None = Field(default=None, max_length=160)


class UserSyncResponse(BaseModel):
    id: int
    firebase_uid: str
    email: str | None = None
    display_name: str | None = None
    has_fcm_token: bool
    created_at: datetime | None = None


# ---------------------------------------------------------------------------
# Markets
# ---------------------------------------------------------------------------
class MarketPriceItem(BaseModel):
    timestamp_utc: datetime
    ptf_try: float | None = None
    ptf_usd: float | None = None
    ptf_eur: float | None = None
    smf_try: float | None = None
    system_direction: str | None = Field(default=None, examples=["deficit"])
    pos_imbalance_try: float | None = None
    neg_imbalance_try: float | None = None
    gip_aof_try: float | None = None
    yal_mwh: float | None = None
    yat_mwh: float | None = None
    is_finalized: bool = False


class MarketPricesResponse(BaseModel):
    start_utc: datetime
    end_utc: datetime
    count: int
    items: list[MarketPriceItem]
    sources: list[SourceAttribution] = []


class GenerationBySourceItem(BaseModel):
    timestamp_utc: datetime
    source_type: str
    generation_mwh: float | None = None


class ConsumptionItem(BaseModel):
    timestamp_utc: datetime
    realtime_mwh: float | None = None
    load_forecast_mwh: float | None = None
    uecm_mwh: float | None = None


class GenerationResponse(BaseModel):
    data_type: Literal["realtime", "uevm"]
    label: str
    start_utc: datetime
    end_utc: datetime
    count: int
    items: list[GenerationBySourceItem]
    consumption: list[ConsumptionItem] = []


# ---------------------------------------------------------------------------
# Plants & organizations
# ---------------------------------------------------------------------------
class PlantSummary(BaseModel):
    id: int
    epias_plant_id: str | None = None
    name: str
    short_name: str | None = None
    organization_name: str | None = None
    fuel_type: str
    licensed_mw: float | None = None
    operational_mw: float | None = None
    is_hybrid: bool = False
    is_yekdem: bool = False
    eic_code: str | None = None
    province_id: int | None = None
    province_name: str | None = None
    district_id: int | None = None
    district_name: str | None = None
    is_active: bool = True
    total_generation_mwh: float = 0.0
    avg_capacity_factor_pct: float | None = None
    avg_aic_utilization_pct: float | None = None
    hour_count: int = 0
    has_active_outage: bool = False
    active_outage_mw: float | None = None


class PlantListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    period: Literal["24h", "7d", "30d"]
    sort: str
    items: list[PlantSummary]


class LeaderboardItem(BaseModel):
    rank: int
    plant_id: int
    name: str
    organization_name: str | None = None
    fuel_type: str
    province: str | None = None
    operational_mw: float | None = None
    generation_mwh: float
    hour_count: int
    avg_capacity_factor_pct: float | None = None
    avg_aic_utilization_pct: float | None = None
    has_active_outage: bool = False


class LeaderboardResponse(BaseModel):
    period: Literal["24h", "7d", "30d"]
    window_hours: int
    generated_at_utc: datetime
    as_of_utc: datetime
    metric: str
    items: list[LeaderboardItem]
    sources: list[SourceAttribution] = []


class PlantOutageItem(BaseModel):
    id: int
    epias_message_id: str | None = None
    fault_type: str | None = None
    unavailable_mw: float | None = None
    start_utc: datetime | None = None
    end_utc: datetime | None = None
    description: str | None = None
    is_active: bool = False
    organization_name: str | None = None


class PlantSeriesPoint(BaseModel):
    timestamp_utc: datetime
    generation_mwh: float | None = None
    kgup_mwh: float | None = None
    aic_mw: float | None = None
    capacity_factor_pct: float | None = None
    aic_utilization_pct: float | None = None
    kgup_deviation_mwh: float | None = None


class WeatherBriefItem(BaseModel):
    forecast_for_utc: datetime
    wind_100m_ms: float | None = None
    wind_dir_100m_deg: float | None = None
    ghi_wm2: float | None = None
    temp_c: float | None = None
    wind_regime: str | None = None


class PlantWeatherSummary(BaseModel):
    location_type: str
    location_id: int
    name: str
    hours: int
    items: list[WeatherBriefItem]
    max_wind_100m_ms: float | None = None
    avg_ghi_wm2: float | None = None


class PlantDetailResponse(BaseModel):
    id: int
    epias_plant_id: str | None = None
    eic_code: str | None = None
    epdk_license_no: str | None = None
    name: str
    short_name: str | None = None
    organization_name: str | None = None
    fuel_type: str
    licensed_mw: float | None = None
    operational_mw: float | None = None
    is_hybrid: bool = False
    is_yekdem: bool = False
    province_id: int | None = None
    province_name: str | None = None
    district_id: int | None = None
    district_name: str | None = None
    lat: float | None = None
    lon: float | None = None
    is_active: bool = True
    range: str
    summary: dict[str, Any]
    series: list[PlantSeriesPoint]
    outages: list[PlantOutageItem]
    weather_48h: PlantWeatherSummary | None = None
    labels: dict[str, str]


class OrganizationLeaderboardItem(BaseModel):
    rank: int
    organization_name: str
    plant_count: int
    capacity_mw: float
    total_generation_mwh: float
    avg_capacity_factor_pct: float | None = None


class OrganizationLeaderboardResponse(BaseModel):
    period: Literal["24h", "7d", "30d"]
    window_hours: int
    generated_at_utc: datetime
    count: int
    items: list[OrganizationLeaderboardItem]


# ---------------------------------------------------------------------------
# Wind (RİTM) & weather
# ---------------------------------------------------------------------------
class RitmItem(BaseModel):
    timestamp_utc: datetime
    actual_mw: float | None = None
    forecast_mw: float | None = None
    q5_mw: float | None = None
    q25_mw: float | None = None
    q75_mw: float | None = None
    q95_mw: float | None = None


class RitmResponse(BaseModel):
    range: Literal["24h", "72h"]
    resolution_minutes: int = 10
    count: int
    last_actual: RitmItem | None = None
    latest: RitmItem | None = None
    items: list[RitmItem]
    source: str


class ProvinceWeatherItem(BaseModel):
    province_id: int
    plate_code: int
    name: str
    region: str
    lat: float
    lon: float
    installed_wind_mw: float = 0.0
    installed_solar_mw: float = 0.0
    current: dict[str, Any] | None = None
    peak_24h_wind_100m_ms: float | None = None
    avg_24h_ghi_wm2: float | None = None
    wind_potential_index: float | None = None
    heat_value: float | None = None
    model_run_utc: datetime | None = None
    provider: str | None = None


class WeatherProvincesResponse(BaseModel):
    generated_at_utc: datetime
    as_of_utc: datetime
    count: int
    items: list[ProvinceWeatherItem]
    legend: dict[str, str]


class LocationInfo(BaseModel):
    location_type: Literal["province", "district"]
    location_id: int
    name: str
    province_id: int | None = None
    province_name: str | None = None
    lat: float
    lon: float


class LocationWeatherItem(BaseModel):
    forecast_for_utc: datetime
    wind_10m_ms: float | None = None
    wind_80m_ms: float | None = None
    wind_100m_ms: float | None = None
    wind_120m_ms: float | None = None
    wind_dir_100m_deg: float | None = None
    wind_gust_ms: float | None = None
    ghi_wm2: float | None = None
    temp_c: float | None = None
    wind_regime: str | None = None


class StormWarningItem(BaseModel):
    forecast_for_utc: datetime
    wind_100m_ms: float | None = None
    wind_gust_ms: float | None = None
    wind_regime: str | None = None


class LocationWeatherResponse(BaseModel):
    location: LocationInfo
    hours: int
    provider: str | None = None
    model_run_utc: datetime | None = None
    count: int
    max_wind_100m_ms: float | None = None
    avg_ghi_wm2: float | None = None
    wind_potential_index: float | None = None
    storm_warning: bool = False
    storm_hours: list[StormWarningItem] = []
    items: list[LocationWeatherItem]


# ---------------------------------------------------------------------------
# Macro: gas, dams, tariffs, Europe
# ---------------------------------------------------------------------------
class GasDailyItem(BaseModel):
    gas_date: date
    grf_try_1000sm3: float | None = None
    grf_usd_1000sm3: float | None = None
    trade_volume_sm3: float | None = None
    total_entry_sm3: float | None = None
    total_exit_sm3: float | None = None
    storage_stock_sm3: float | None = None


class GasSummaryResponse(BaseModel):
    days: int
    count: int
    latest: GasDailyItem | None = None
    net_flow_sm3: float | None = None
    items: list[GasDailyItem]


class DamStatItem(BaseModel):
    stat_date: date
    basin_or_dam_name: str
    active_fill_pct: float | None = None
    prev_year_fill_pct: float | None = None
    change_yoy_pp: float | None = None
    inflow_m3s: float | None = None
    energy_equivalent_gwh: float | None = None


class DamsSummaryResponse(BaseModel):
    stat_date: date | None = None
    count: int
    avg_active_fill_pct: float | None = None
    avg_prev_year_fill_pct: float | None = None
    total_inflow_m3s: float | None = None
    total_energy_equivalent_gwh: float | None = None
    items: list[DamStatItem]


class TariffItem(BaseModel):
    id: int
    effective_from: date
    consumer_group: str
    voltage_level: str | None = None
    time_type: str | None = None
    energy_kr_kwh: float | None = None
    distribution_kr_kwh: float | None = None
    total_kr_kwh: float | None = None
    source_url: str | None = None


class YekdemCostItem(BaseModel):
    period_date: date
    yekbed_try_mwh: float | None = None


class TariffsResponse(BaseModel):
    effective_from: date | None = None
    count: int
    items: list[TariffItem]
    yekdem_latest: YekdemCostItem | None = None
    yekdem_history: list[YekdemCostItem] = []
    disclaimer: str


class EuropeComparisonPoint(BaseModel):
    timestamp_utc: datetime
    tr_eur_mwh: float | None = None
    gr_eur_mwh: float | None = None
    bg_eur_mwh: float | None = None
    de_lu_eur_mwh: float | None = None
    flow_gr_mw: float | None = None
    flow_bg_mw: float | None = None


class EuropeComparisonResponse(BaseModel):
    days: int
    start_utc: datetime
    end_utc: datetime
    count: int
    averages_eur_mwh: dict[str, float | None]
    latest_spreads_eur_mwh: dict[str, float | None]
    latest: EuropeComparisonPoint | None = None
    items: list[EuropeComparisonPoint]
    note: str


# ---------------------------------------------------------------------------
# Meta / legal
# ---------------------------------------------------------------------------
class DataDelayNote(BaseModel):
    dataset: str
    delay: str
    description: str


class LegalResponse(BaseModel):
    app_name: str
    disclaimer: str
    independence_statement: str
    sources: list[SourceAttribution]
    data_delays: list[DataDelayNote]
    weather_licenses: dict[str, str]
    privacy_policy_url: str
    minimum_app_version: str
    contact: str
    generated_at_utc: datetime


# ---------------------------------------------------------------------------
# Favorites & alerts
# ---------------------------------------------------------------------------
FavoriteEntityType = Literal["plant", "province", "district"]
AlertType = Literal[
    "ptf_tomorrow_published", "ptf_threshold", "smf_threshold", "plant_pms_outage", "wind_threshold"
]
AlertOperator = Literal["gt", "gte", "lt", "lte"]


class FavoriteCreateRequest(BaseModel):
    entity_type: FavoriteEntityType
    entity_id: int = Field(gt=0)


class FavoriteItem(BaseModel):
    entity_type: FavoriteEntityType
    entity_id: int
    name: str | None = None
    detail: str | None = None
    created_at: datetime | None = None


class FavoritesResponse(BaseModel):
    count: int
    items: list[FavoriteItem]


class AlertCreateRequest(BaseModel):
    alert_type: AlertType
    target_id: int | None = Field(default=None, gt=0)
    target_type: Literal["plant", "province", "district"] | None = None
    threshold_value: float | None = None
    operator: AlertOperator | None = None
    is_enabled: bool = True


class AlertUpdateRequest(BaseModel):
    is_enabled: bool | None = None
    threshold_value: float | None = None
    operator: AlertOperator | None = None
    target_id: int | None = Field(default=None, gt=0)
    target_type: Literal["plant", "province", "district"] | None = None


class AlertItem(BaseModel):
    id: int
    alert_type: AlertType
    target_id: int | None = None
    target_type: str | None = None
    threshold_value: float | None = None
    operator: str | None = None
    is_enabled: bool = True
    last_triggered_at: datetime | None = None
    label: str


class AlertsResponse(BaseModel):
    count: int
    items: list[AlertItem]


class DeleteResponse(BaseModel):
    deleted: bool = True


class SolarYieldResponse(BaseModel):
    location_type: Literal["province", "district"]
    location_id: int
    name: str
    lat: float
    lon: float
    peak_power_kwp: float = 1000.0
    annual_kwh_per_kwp: float
    annual_gwh_for_1mw: float
    monthly_gwh_for_1mw: list[float] = []
    optimal_angle_deg: float | None = None
    optimal_azimuth_deg: float | None = None
    system_loss_pct: float = 14.0
    source: str
    note: str


class PortfolioPositionInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    fuel_type: str = Field(default="wind", max_length=32)
    capacity_mw: float = Field(gt=0)
    forecast_generation_mwh: float = Field(ge=0)
    actual_generation_mwh: float | None = Field(default=None, ge=0)
    is_yekdem: bool = False


class PortfolioSimulationRequest(BaseModel):
    positions: list[PortfolioPositionInput] = Field(min_length=1, max_length=50)
    imbalance_penalty_factor: float = Field(default=1.0, ge=0.1, le=3.0)


class PortfolioSimulationResponse(BaseModel):
    ptf_avg_try: float
    smf_avg_try: float
    yekbed_try_mwh: float | None = None
    total_energy_revenue_try: float
    total_imbalance_cost_try: float
    total_net_revenue_try: float
    positions: list[dict[str, Any]]
    assumptions: dict[str, Any]
    notes: str


class ErrorBody(BaseModel):
    code: str
    message: str
    details: Any | None = None


class ErrorEnvelope(BaseModel):
    model_config = ConfigDict(json_schema_extra={"example": {"error": {"code": "not_found", "message": "Plant not found"}}})
    error: ErrorBody
