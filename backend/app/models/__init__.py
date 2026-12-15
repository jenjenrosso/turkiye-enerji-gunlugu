"""ORM model registry.

Importing this package registers every table on :class:`app.models.base.Base`
so that Alembic and ``Base.metadata.create_all`` see the complete schema.
"""

from app.models.base import BIGINT, Base, utcnow
from app.models.geography import District, Province
from app.models.macro import (
    DamHydroStat,
    EntsoeSpotPrice,
    EpdkTariff,
    ExchangeRateDaily,
    NaturalGasDaily,
    YekdemUnitCost,
)
from app.models.market import (
    HourlyConsumption,
    HourlyGenerationBySource,
    HourlyMarketPrice,
    HourlyPlantGeneration,
)
from app.models.plants import PlantOutagePMS, PowerPlant
from app.models.users import AlertLog, User, UserAlert, UserFavorite
from app.models.weather import WeatherForecast, WindRitmForecast

__all__ = [
    "BIGINT",
    "Base",
    "utcnow",
    "Province",
    "District",
    "PowerPlant",
    "PlantOutagePMS",
    "HourlyMarketPrice",
    "HourlyGenerationBySource",
    "HourlyConsumption",
    "HourlyPlantGeneration",
    "WindRitmForecast",
    "WeatherForecast",
    "NaturalGasDaily",
    "DamHydroStat",
    "EpdkTariff",
    "EntsoeSpotPrice",
    "ExchangeRateDaily",
    "YekdemUnitCost",
    "User",
    "UserFavorite",
    "UserAlert",
    "AlertLog",
]
