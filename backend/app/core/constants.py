"""Domain enumerations shared by ORM models, migrations, ETL and API layers.

Values are stored as short English slugs in the database; the mobile app maps
them to Turkish labels. Keeping them in one place guarantees that CHECK
constraints, Pydantic schemas and ETL code stay in sync.
"""

from __future__ import annotations

# Canonical fuel / generation source types (maps EPİAŞ & EPDK source names).
FUEL_TYPES: tuple[str, ...] = (
    "wind",
    "solar",
    "hydro",
    "natural_gas",
    "coal",
    "geothermal",
    "biomass",
    "oil",
    "other",
)

GENERATION_DATA_TYPES: tuple[str, ...] = ("realtime", "uevm")

# System direction reported by EPİAŞ DGP: Enerji Açığı / Enerji Fazlası / Dengede.
SYSTEM_DIRECTIONS: tuple[str, ...] = ("deficit", "surplus", "balanced")

# Wind energy regime classification (100 m wind speed).
WIND_REGIMES: tuple[str, ...] = (
    "below_cut_in",
    "low_moderate",
    "high_productive",
    "rated_peak",
    "storm_cut_out",
)

LOCATION_TYPES: tuple[str, ...] = ("province", "district")
FAVORITE_ENTITY_TYPES: tuple[str, ...] = ("plant", "province", "district")

ALERT_TYPES: tuple[str, ...] = (
    "ptf_tomorrow_published",
    "ptf_threshold",
    "smf_threshold",
    "plant_pms_outage",
    "wind_threshold",
)

ALERT_OPERATORS: tuple[str, ...] = ("gt", "gte", "lt", "lte")

TARIFF_CONSUMER_GROUPS: tuple[str, ...] = (
    "residential",
    "commercial",
    "industrial",
    "agricultural",
    "street_lighting",
    "other",
)

TARIFF_TIME_TYPES: tuple[str, ...] = ("single", "double", "triple")

GEOGRAPHIC_REGIONS: tuple[str, ...] = (
    "Akdeniz",
    "Doğu Anadolu",
    "Ege",
    "Güneydoğu Anadolu",
    "Karadeniz",
    "Marmara",
    "İç Anadolu",
)


def sql_in(column: str, values: tuple[str, ...]) -> str:
    """Render a SQL ``column IN ('a', 'b')`` fragment from a trusted constant tuple."""
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"
