"""Mapping of raw EPİAŞ / EPDK labels to canonical slugs used by the database.

EPİAŞ endpoints mix Turkish and English labels (e.g. ``ruzgar`` in ``dpp-bulk``
but ``wind`` in ``rt-gen``; ``importCoal``, ``lignite``, ``asphaltiteCoal``,
``blackCoal`` are all coal). Keeping the alias table in one module means ETL
tasks, the EPDK importer and mock data all speak the same canonical vocabulary.
"""

from __future__ import annotations

import unicodedata
from typing import Any

from app.core.constants import FUEL_TYPES

_TURKISH_ASCII = str.maketrans(
    {
        "ı": "i",
        "İ": "i",
        "I": "i",
        "ğ": "g",
        "Ğ": "g",
        "ü": "u",
        "Ü": "u",
        "ş": "s",
        "Ş": "s",
        "ö": "o",
        "Ö": "o",
        "ç": "c",
        "Ç": "c",
        "â": "a",
        "î": "i",
        "û": "u",
    }
)


def normalize_key(value: Any) -> str:
    """Turkish-aware, diacritic/punctuation-insensitive lowercase key."""
    if value is None:
        return ""
    text = str(value).translate(_TURKISH_ASCII)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return "".join(ch for ch in text.lower() if ch.isalnum())


# Raw labels (already normalized with normalize_key) → canonical fuel type.
_FUEL_ALIASES: dict[str, str] = {
    # wind
    "wind": "wind",
    "windpower": "wind",
    "windenergy": "wind",
    "ruzgar": "wind",
    "ruzgarenerjisi": "wind",
    "ruzgarsantrali": "wind",
    "res": "wind",
    "windplant": "wind",
    # solar
    "solar": "solar",
    "solarenergy": "solar",
    "solarpower": "solar",
    "gunes": "solar",
    "gunesenerjisi": "solar",
    "gunessantrali": "solar",
    "ges": "solar",
    "pv": "solar",
    "fotovoltaik": "solar",
    "photovoltaic": "solar",
    "sun": "solar",
    # hydro
    "hydro": "hydro",
    "hydroelectric": "hydro",
    "hydroenergy": "hydro",
    "hidro": "hydro",
    "hidroelektrik": "hydro",
    "hes": "hydro",
    "barajli": "hydro",
    "barajlihidroelektrik": "hydro",
    "dammedhydro": "hydro",
    "river": "hydro",
    "akarsu": "hydro",
    "baraj": "hydro",
    "rezervuarli": "hydro",
    # natural gas
    "naturalgas": "natural_gas",
    "naturalgascombined": "natural_gas",
    "dogalgaz": "natural_gas",
    "dogalgazsantrali": "natural_gas",
    "lng": "natural_gas",
    "gas": "natural_gas",
    "gaz": "natural_gas",
    # coal (all coal grades collapse to "coal")
    "coal": "coal",
    "komur": "coal",
    "linyit": "coal",
    "lignite": "coal",
    "ithalkomur": "coal",
    "importcoal": "coal",
    "taskomur": "coal",
    "taskomuru": "coal",
    "blackcoal": "coal",
    "asfaltit": "coal",
    "asphaltitecoal": "coal",
    "asphaltite": "coal",
    # geothermal
    "geothermal": "geothermal",
    "jeotermal": "geothermal",
    "jeotermalenerji": "geothermal",
    # biomass
    "biomass": "biomass",
    "biyokutle": "biomass",
    "biokutle": "biomass",
    "biogaz": "biomass",
    "biogas": "biomass",
    "atik": "biomass",
    # oil
    "oil": "oil",
    "fueloil": "oil",
    "motorin": "oil",
    "diesel": "oil",
    "nafta": "oil",
    "naphta": "oil",
    "naphtha": "oil",
    "petrol": "oil",
    # other
    "other": "other",
    "diger": "other",
    "wasteheat": "other",
    "atikisi": "other",
    "atiksi": "other",
}

# Raw rt-gen column → canonical source. Keys are the exact EPİAŞ response fields.
# ``total`` and ``importExport`` are intentionally excluded: total is a sum and
# import/export is a net flow (can be negative), not a generation source.
RT_GEN_COLUMN_MAP: dict[str, str] = {
    "naturalGas": "natural_gas",
    "lng": "natural_gas",
    "dammedHydro": "hydro",
    "river": "hydro",
    "lignite": "coal",
    "importCoal": "coal",
    "asphaltiteCoal": "coal",
    "blackCoal": "coal",
    "wind": "wind",
    "sun": "solar",
    "fueloil": "oil",
    "naphta": "oil",
    "geothermal": "geothermal",
    "biomass": "biomass",
    "wasteheat": "other",
    "other": "other",
}


def map_fuel_type(raw: Any, *, default: str = "other") -> str:
    """Map a raw fuel/source label to one of the canonical ``FUEL_TYPES``."""
    if raw is None:
        return default
    text = str(raw).strip()
    if not text:
        return default
    if text in FUEL_TYPES:
        return text
    return _FUEL_ALIASES.get(normalize_key(text), default)


def map_system_direction(raw: Any) -> str | None:
    """Map EPİAŞ system direction / status labels to deficit|surplus|balanced."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        # Some exports encode direction numerically: 1 = deficit, -1 = surplus, 0 = balanced.
        if raw > 0:
            return "deficit"
        if raw < 0:
            return "surplus"
        return "balanced"
    text = str(raw).strip()
    if not text:
        return None
    if text in {"deficit", "surplus", "balanced"}:
        return text
    key = normalize_key(text)
    if any(token in key for token in ("acik", "acigi", "deficit", "eksik", "kitsat")):
        return "deficit"
    if any(token in key for token in ("fazla", "fazlasi", "surplus", "fazlalik")):
        return "surplus"
    if any(token in key for token in ("denge", "balanced", "neutral")):
        return "balanced"
    return None
