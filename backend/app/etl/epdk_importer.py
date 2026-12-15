"""EPDK master data importer (EPVYS licence Excel/CSV + electricity tariffs).

CLI examples
------------
    python -m app.etl.epdk_importer --file data/seed/epdk_sample_plants.csv
    python -m app.etl.epdk_importer --file epvys_export.xlsx --report unmatched.csv
    python -m app.etl.epdk_importer --tariffs-file data/seed/epdk_tariffs_sample.json
    python -m app.etl.epdk_importer --sample            # both sample files (mock/demo)

Matching rules
--------------
1. **EIC code** — normalized (upper-case, whitespace stripped) exact match wins.
2. **Exact / fuzzy name** — Turkish-aware normalized names compared with
   ``difflib.SequenceMatcher`` blended with token Jaccard similarity (generic
   words such as "Santrali", "Enerji", "RES" are ignored for the token score).
   Fuzzy candidates are restricted to plants with the same canonical fuel type
   and must reach ``--threshold`` (default 0.86).
3. Unmatched records are written to a review CSV (``;`` separated, UTF-8 BOM)
   unless disabled; optionally ``--create-unmatched`` inserts them as new plants.

Power columns: EPDK exports commonly contain both ``MWm`` (thermal) and ``MWe``
(electric) columns for licensed and operational capacity. The importer prefers
``MWe`` for ``licensed_mw`` / ``operational_mw`` and falls back to generic
``MW`` then ``MWm`` when MWe is absent. ``is_hybrid`` is read from the "Hibrit"
column (or inferred when the plant name contains "Hibrit").
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import logging
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import get_settings
from app.core.constants import TARIFF_CONSUMER_GROUPS, TARIFF_TIME_TYPES
from app.core.database import create_engine_from_url
from app.etl.db_utils import upsert_rows
from app.etl.fuel_mapping import map_fuel_type, normalize_key
from app.etl.time_utils import parse_date, pick, to_bool, to_float, utcnow
from app.models import District, EpdkTariff, PowerPlant, Province

logger = logging.getLogger(__name__)

DEFAULT_EPDK_SAMPLE_PATH = Path(__file__).resolve().parents[2] / "data" / "seed" / "epdk_sample_plants.csv"
DEFAULT_TARIFF_SAMPLE_PATH = Path(__file__).resolve().parents[2] / "data" / "seed" / "epdk_tariffs_sample.json"
DEFAULT_MATCH_THRESHOLD = 0.86

_TOKEN_STOPWORDS = frozenset(
    {
        "santrali",
        "santral",
        "enerji",
        "uretim",
        "tesisi",
        "tesis",
        "as",
        "sti",
        "ltd",
        "sirketi",
        "res",
        "ges",
        "hes",
        "the",
        "plant",
        "power",
    }
)


class EpdkImportError(ValueError):
    """Raised for unreadable files or invalid EPDK rows."""


# ---------------------------------------------------------------------------
# Records & reports
# ---------------------------------------------------------------------------
@dataclass
class EpdkPlantRecord:
    row_no: int
    plant_name: str
    license_no: str | None = None
    organization_name: str | None = None
    eic_code: str | None = None
    province_name: str | None = None
    district_name: str | None = None
    fuel_raw: str | None = None
    fuel_type: str = "other"
    licensed_mw: float | None = None
    operational_mw: float | None = None
    is_hybrid: bool = False
    is_yekdem: bool | None = None
    license_status: str | None = None
    lat: float | None = None
    lon: float | None = None


@dataclass
class MatchResult:
    record: EpdkPlantRecord
    plant_id: int | None = None
    plant_name: str | None = None
    method: str | None = None  # "eic" | "exact_name" | "fuzzy_name" | None
    score: float = 0.0
    best_candidate: str | None = None
    best_score: float = 0.0
    reason: str | None = None


@dataclass
class EpdkImportReport:
    total_records: int = 0
    matched: int = 0
    unmatched: int = 0
    created: int = 0
    eic_matches: int = 0
    name_matches: int = 0
    matches: list[MatchResult] = field(default_factory=list)
    unmatched_records: list[MatchResult] = field(default_factory=list)
    report_path: str | None = None
    dry_run: bool = False

    def summary(self) -> dict[str, Any]:
        return {
            "total_records": self.total_records,
            "matched": self.matched,
            "unmatched": self.unmatched,
            "created": self.created,
            "eic_matches": self.eic_matches,
            "name_matches": self.name_matches,
            "report_path": self.report_path,
            "dry_run": self.dry_run,
        }


@dataclass
class TariffRecord:
    effective_from: date
    consumer_group: str
    voltage_level: str
    time_type: str
    energy_kr_kwh: float | None
    distribution_kr_kwh: float | None
    total_kr_kwh: float | None
    source_url: str | None = None


# ---------------------------------------------------------------------------
# Header classification
# ---------------------------------------------------------------------------
_FIELD_ALIASES: dict[str, frozenset[str]] = {
    "license_no": frozenset({"lisansno", "lisansnumarasi", "lisansnumarasi", "licenseno", "licensenumber", "lisans"}),
    "plant_name": frozenset(
        {
            "tesisadi",
            "tesisunvani",
            "tesisunvan",
            "tesisinadi",
            "tesisucreti",
            "santraladi",
            "plantname",
            "facilityname",
            "tesis",
            "name",
            "tesisadiunvan",
        }
    ),
    "organization_name": frozenset(
        {
            "lisanssahibi",
            "lisanssahibiad",
            "lisanssahibiorganizasyon",
            "lisanssahibifirma",
            "lisanssahibikurulus",
            "lisanssahibininunvani",
            "sirket",
            "sirketadi",
            "firma",
            "firmaadi",
            "organization",
            "organizationname",
            "company",
            "companyname",
            "licenceholder",
            "licenseholder",
        }
    ),
    "eic_code": frozenset({"eic", "eickodu", "eiccode", "eickod", "eicno"}),
    "province_name": frozenset({"il", "iladi", "ilbilgisi", "province", "city"}),
    "district_name": frozenset({"ilce", "ilceadi", "ilcebilgisi", "district"}),
    "fuel_raw": frozenset(
        {
            "kaynak",
            "kaynakturu",
            "kaynakcinsi",
            "kaynakadi",
            "kaynakgrubu",
            "enerjikaynagi",
            "enerjikaynakturu",
            "yakitturu",
            "yakit",
            "yakticinsi",
            "fuel",
            "fueltype",
            "energysource",
            "sourcetype",
            "uresimkaynagi",
        }
    ),
    "is_hybrid": frozenset({"hibrit", "hibritmi", "hibritdurum", "hibritdurumu", "ishybrid", "hybrid"}),
    "is_yekdem": frozenset({"yekdem", "yekdemkapsaminda", "yekdemkapsamindami", "isyekdem", "yekdemli", "yekdemdurumu"}),
    "license_status": frozenset({"lisansdurumu", "durum", "status", "licensestatus", "lisansaktifmi"}),
    "lat": frozenset({"enlem", "lat", "latitude"}),
    "lon": frozenset({"boylam", "lon", "lng", "longitude"}),
}


def _power_column_kind(normalized_header: str) -> tuple[str, int] | None:
    """Classify capacity columns.

    Returns ``(field, unit_priority)`` where priority 1 = MWe (preferred),
    2 = generic MW, 3 = MWm (fallback). Returns ``None`` for non-capacity headers.
    """
    if "isletmedeki" in normalized_header or "operational" in normalized_header or "isletmedekiguc" in normalized_header:
        field_name = "operational_mw"
    elif (
        "lisansguc" in normalized_header
        or "lisansliguc" in normalized_header
        or "licensed" in normalized_header
        or "licensepower" in normalized_header
        or "ismletmedeki" in normalized_header
        or "kuruluguc" in normalized_header
        or "installedcapacity" in normalized_header
        or "installedpower" in normalized_header
    ):
        field_name = "licensed_mw"
    else:
        return None
    if "mwe" in normalized_header:
        return field_name, 1
    if "mwm" in normalized_header or "thermal" in normalized_header:
        return field_name, 3
    return field_name, 2


def _classify_header(raw_header: Any) -> tuple[str, int] | None:
    """Map a raw header cell to ``(field_name, unit_priority)`` or ``None``."""
    key = normalize_key(raw_header)
    if not key:
        return None
    power = _power_column_kind(key)
    if power is not None:
        return power
    for field_name, aliases in _FIELD_ALIASES.items():
        if key in aliases:
            return field_name, 0
    return None


def _cell_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "Evet" if value else "Hayır"
    if isinstance(value, float):
        if value != value:  # NaN
            return None
        if value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    return text or None


def _find_header_row(rows: Sequence[Sequence[Any]]) -> tuple[int, dict[int, tuple[str, int]]]:
    """Locate the header row within the first rows of a sheet/CSV."""
    best_index = -1
    best_map: dict[int, tuple[str, int]] = {}
    for index, row in enumerate(rows[:20]):
        mapping: dict[int, tuple[str, int]] = {}
        for col_index, cell in enumerate(row):
            classified = _classify_header(cell)
            if classified is None:
                continue
            field_name, priority = classified
            # Keep the highest-priority column for capacity fields (MWe > MW > MWm).
            existing = mapping.get(col_index)
            if existing is None:
                mapping[col_index] = (field_name, priority)
        fields = {name for name, _ in mapping.values()}
        if "plant_name" in fields and len(mapping) > len(best_map):
            best_index = index
            best_map = mapping
    if best_index < 0 or not best_map:
        raise EpdkImportError("Başlık satırı bulunamadı: 'Tesis Adı' sütunu içeren bir başlık satırı gerekli.")
    return best_index, best_map


def _choose_capacity_columns(header_map: dict[int, tuple[str, int]]) -> dict[str, int]:
    """Pick one column per capacity field using unit priority (MWe preferred)."""
    chosen: dict[str, tuple[int, int]] = {}  # field -> (priority, col_index)
    for col_index, (field_name, priority) in header_map.items():
        if field_name not in ("licensed_mw", "operational_mw"):
            continue
        current = chosen.get(field_name)
        if current is None or priority < current[0]:
            chosen[field_name] = (priority, col_index)
    return {field_name: col_index for field_name, (_, col_index) in chosen.items()}


# ---------------------------------------------------------------------------
# File readers
# ---------------------------------------------------------------------------
def _read_csv_rows(path: Path) -> list[list[Any]]:
    raw = path.read_bytes()
    text: str | None = None
    for encoding in ("utf-8-sig", "utf-8", "cp1254", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:  # pragma: no cover - latin-1 always decodes
        raise EpdkImportError(f"CSV dosyası okunamadı: {path}")
    sample_lines = [line for line in text.splitlines() if line.strip()][:10]
    sample = "\n".join(sample_lines)
    delimiter = ","
    if sample.count(";") >= sample.count(",") and sample.count(";") > 0:
        delimiter = ";"
    if sample.count("\t") > sample.count(";") and sample.count("\t") > sample.count(","):
        delimiter = "\t"
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [list(row) for row in reader if any(str(cell).strip() for cell in row)]


def _read_excel_rows(path: Path) -> list[list[Any]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - openpyxl is a runtime dependency
        raise EpdkImportError("Excel (.xlsx) dosyaları için openpyxl paketi gerekli.") from exc
    try:
        workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise EpdkImportError(f"Excel dosyası açılamadı ({path.name}): {exc}") from exc
    try:
        sheet = workbook.active or workbook.worksheets[0]
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    finally:
        workbook.close()
    return [row for row in rows if any(cell is not None and str(cell).strip() for cell in row)]


def _read_table(path: Path) -> list[list[Any]]:
    if not path.is_file():
        raise EpdkImportError(f"Dosya bulunamadı: {path}")
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        return _read_excel_rows(path)
    if suffix in (".csv", ".txt", ".tsv"):
        return _read_csv_rows(path)
    raise EpdkImportError(f"Desteklenmeyen dosya uzantısı: {suffix} (desteklenen: .csv, .txt, .tsv, .xlsx)")


# ---------------------------------------------------------------------------
# Plant parsing
# ---------------------------------------------------------------------------
def parse_epdk_plants_rows(rows: Sequence[Sequence[Any]]) -> list[EpdkPlantRecord]:
    """Parse already-loaded table rows into :class:`EpdkPlantRecord` objects."""
    if not rows:
        raise EpdkImportError("EPDK dosyası boş.")
    header_index, header_map = _find_header_row(rows)
    capacity_columns = _choose_capacity_columns(header_map)

    def get_cell(row: Sequence[Any], col_index: int) -> Any:
        return row[col_index] if col_index < len(row) else None

    records: list[EpdkPlantRecord] = []
    for offset, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        values: dict[str, Any] = {}
        for col_index, (field_name, _priority) in header_map.items():
            cell = get_cell(row, col_index)
            # Capacity columns are resolved separately with unit priority.
            if field_name in ("licensed_mw", "operational_mw"):
                continue
            if field_name not in values or values[field_name] is None:
                if cell is not None and str(cell).strip() != "":
                    values[field_name] = cell
        plant_name = _cell_text(values.get("plant_name"))
        if not plant_name:
            continue  # skip totals / notes rows

        license_no = _cell_text(values.get("license_no"))
        eic_code = _cell_text(values.get("eic_code"))
        fuel_raw = _cell_text(values.get("fuel_raw"))
        licensed_mw = to_float(_cell_text(get_cell(row, capacity_columns["licensed_mw"]))) if "licensed_mw" in capacity_columns else None
        operational_mw = (
            to_float(_cell_text(get_cell(row, capacity_columns["operational_mw"])))
            if "operational_mw" in capacity_columns
            else None
        )
        fuel_type = map_fuel_type(fuel_raw, default="other")
        is_hybrid_flag = to_bool(_cell_text(values.get("is_hybrid")))
        is_hybrid = bool(is_hybrid_flag) or "hibrit" in normalize_key(plant_name) or "hibrit" in normalize_key(fuel_raw)
        is_yekdem = to_bool(_cell_text(values.get("is_yekdem")))
        license_status = _cell_text(values.get("license_status"))

        records.append(
            EpdkPlantRecord(
                row_no=offset,
                plant_name=plant_name[:255],
                license_no=(license_no[:64] if license_no else None),
                organization_name=(_cell_text(values.get("organization_name")) or None),
                eic_code=(eic_code[:32] if eic_code else None),
                province_name=_cell_text(values.get("province_name")),
                district_name=_cell_text(values.get("district_name")),
                fuel_raw=fuel_raw,
                fuel_type=fuel_type,
                licensed_mw=licensed_mw,
                operational_mw=operational_mw,
                is_hybrid=is_hybrid,
                is_yekdem=is_yekdem,
                license_status=license_status,
                lat=to_float(_cell_text(values.get("lat"))),
                lon=to_float(_cell_text(values.get("lon"))),
            )
        )
    if not records:
        raise EpdkImportError("EPDK dosyasında geçerli tesis kaydı bulunamadı.")
    return records


def parse_epdk_plants_file(path: Path | str) -> list[EpdkPlantRecord]:
    return parse_epdk_plants_rows(_read_table(Path(path)))


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------
def _name_tokens(text: str) -> set[str]:
    folded = normalize_key(text)
    # normalize_key strips whitespace; tokenize from the Turkish-folded raw string instead.
    from app.etl.fuel_mapping import _TURKISH_ASCII  # local import to reuse the fold table

    folded_text = str(text).translate(_TURKISH_ASCII).lower()
    tokens = {token for token in re.split(r"[^a-z0-9]+", folded_text) if token}
    meaningful = {token for token in tokens if token not in _TOKEN_STOPWORDS}
    return meaningful or tokens or ({folded} if folded else set())


def name_similarity(first: str, second: str) -> float:
    """Blend of normalized edit similarity and token Jaccard similarity (0..1)."""
    norm_a, norm_b = normalize_key(first), normalize_key(second)
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 1.0
    ratio = SequenceMatcher(None, norm_a, norm_b).ratio()
    tokens_a, tokens_b = _name_tokens(first), _name_tokens(second)
    if tokens_a and tokens_b:
        # Token overlap penalises differing unit identifiers (e.g. "... A" vs "... B").
        jaccard = len(tokens_a & tokens_b) / len(tokens_a | tokens_b)
        score = 0.6 * ratio + 0.4 * jaccard
    else:
        score = ratio
    shorter, longer = (norm_a, norm_b) if len(norm_a) <= len(norm_b) else (norm_b, norm_a)
    if len(shorter) >= 14 and shorter in longer:
        score = max(score, 0.93)
    return min(1.0, score)


def _normalize_eic(value: str | None) -> str:
    return "".join(str(value).upper().split()) if value else ""


def match_epdk_records(
    records: Sequence[EpdkPlantRecord],
    plants: Sequence[PowerPlant],
    *,
    threshold: float = DEFAULT_MATCH_THRESHOLD,
) -> list[MatchResult]:
    """Match EPDK records to existing power plants (EIC first, then fuzzy name + fuel)."""
    by_eic: dict[str, list[PowerPlant]] = {}
    for plant in plants:
        eic = _normalize_eic(plant.eic_code)
        if eic:
            by_eic.setdefault(eic, []).append(plant)
    by_fuel: dict[str, list[PowerPlant]] = {}
    for plant in plants:
        by_fuel.setdefault(plant.fuel_type, []).append(plant)

    results: list[MatchResult] = []
    for record in records:
        # 1) EIC code match
        record_eic = _normalize_eic(record.eic_code)
        if record_eic and len(by_eic.get(record_eic, [])) == 1:
            plant = by_eic[record_eic][0]
            results.append(
                MatchResult(
                    record=record,
                    plant_id=plant.id,
                    plant_name=plant.name,
                    method="eic",
                    score=1.0,
                    best_candidate=plant.name,
                    best_score=1.0,
                )
            )
            continue

        # 2) Name similarity within the same canonical fuel type
        candidates = by_fuel.get(record.fuel_type, []) if record.fuel_type != "other" else [p for group in by_fuel.values() for p in group]
        best_plant: PowerPlant | None = None
        best_score = 0.0
        best_exact = False
        for plant in candidates:
            score_a = name_similarity(record.plant_name, plant.name)
            score_b = name_similarity(record.plant_name, plant.short_name) if plant.short_name else 0.0
            score = max(score_a, score_b)
            if score > best_score:
                best_plant = plant
                best_score = score
                best_exact = score >= 1.0

        reason: str | None = None
        if best_plant is not None and best_score >= threshold:
            method = "exact_name" if best_exact else "fuzzy_name"
            results.append(
                MatchResult(
                    record=record,
                    plant_id=best_plant.id,
                    plant_name=best_plant.name,
                    method=method,
                    score=round(best_score, 4),
                    best_candidate=best_plant.name,
                    best_score=round(best_score, 4),
                )
            )
            continue

        if record_eic and len(by_eic.get(record_eic, [])) > 1:
            reason = "EIC birden fazla tesise eşleşiyor; isim benzerliği yetersiz."
        elif best_plant is None:
            reason = f"Aynı kaynak türünde ({record.fuel_type}) aday tesis yok."
        else:
            reason = f"En yakın aday '{best_plant.name}' benzerliği {best_score:.2f} < eşik {threshold:.2f}."
        results.append(
            MatchResult(
                record=record,
                plant_id=None,
                plant_name=None,
                method=None,
                score=0.0,
                best_candidate=best_plant.name if best_plant is not None else None,
                best_score=round(best_score, 4),
                reason=reason,
            )
        )
    return results


def _resolve_location(
    record: EpdkPlantRecord,
    provinces_by_norm: dict[str, Province],
    districts_by_province_name: dict[tuple[int, str], District],
    districts_by_name: dict[str, list[District]],
) -> tuple[Province | None, District | None]:
    province = provinces_by_norm.get(normalize_key(record.province_name)) if record.province_name else None
    district: District | None = None
    district_norm = normalize_key(record.district_name) if record.district_name else ""
    if province is not None and district_norm:
        district = districts_by_province_name.get((province.id, district_norm))
    if district is None and district_norm:
        matches = districts_by_name.get(district_norm, [])
        if len(matches) == 1:
            district = matches[0]
            province = province or None
    if province is None and district is not None:
        # Caller may need the province too; resolved lazily below in the import loop.
        return None, district
    return province, district


def write_unmatched_report(path: Path | str, report: EpdkImportReport) -> Path:
    """Write unmatched EPDK rows to a ';'-separated CSV (UTF-8 with BOM)."""
    report_path = Path(path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(
            [
                "row_no",
                "license_no",
                "plant_name",
                "organization_name",
                "eic_code",
                "province",
                "district",
                "fuel_type",
                "licensed_mw",
                "operational_mw",
                "is_hybrid",
                "reason",
                "best_candidate",
                "best_score",
            ]
        )
        for result in report.unmatched_records:
            record = result.record
            writer.writerow(
                [
                    record.row_no,
                    record.license_no or "",
                    record.plant_name,
                    record.organization_name or "",
                    record.eic_code or "",
                    record.province_name or "",
                    record.district_name or "",
                    record.fuel_type,
                    record.licensed_mw if record.licensed_mw is not None else "",
                    record.operational_mw if record.operational_mw is not None else "",
                    "Evet" if record.is_hybrid else "Hayır",
                    result.reason or "",
                    result.best_candidate or "",
                    result.best_score,
                ]
            )
    return report_path


async def import_epdk_plants(
    session: AsyncSession,
    records: Sequence[EpdkPlantRecord],
    *,
    threshold: float = DEFAULT_MATCH_THRESHOLD,
    dry_run: bool = False,
    create_unmatched: bool = False,
    report_path: Path | str | None = None,
) -> EpdkImportReport:
    """Match EPDK records against ``power_plants`` and apply licence/capacity updates."""
    plants = list((await session.execute(select(PowerPlant).order_by(PowerPlant.id.asc()))).scalars().all())
    provinces = list((await session.execute(select(Province))).scalars().all())
    districts = list((await session.execute(select(District))).scalars().all())

    provinces_by_norm = {normalize_key(p.name): p for p in provinces}
    province_by_id = {p.id: p for p in provinces}
    districts_by_province_name = {(d.province_id, normalize_key(d.name)): d for d in districts}
    districts_by_name: dict[str, list[District]] = {}
    for district in districts:
        districts_by_name.setdefault(normalize_key(district.name), []).append(district)

    results = match_epdk_records(records, plants, threshold=threshold)
    plants_by_id = {plant.id: plant for plant in plants}
    report = EpdkImportReport(total_records=len(records), dry_run=dry_run)
    now = utcnow()

    for result in results:
        record = result.record
        if result.plant_id is not None:
            report.matches.append(result)
            report.matched += 1
            if result.method == "eic":
                report.eic_matches += 1
            else:
                report.name_matches += 1
            if dry_run:
                continue
            plant = plants_by_id[result.plant_id]
            if record.license_no:
                plant.epdk_license_no = record.license_no
            if record.licensed_mw is not None:
                plant.licensed_mw = round(max(0.0, record.licensed_mw), 4)
            if record.operational_mw is not None:
                plant.operational_mw = round(max(0.0, record.operational_mw), 4)
            if record.is_hybrid:
                plant.is_hybrid = True
            if record.is_yekdem is not None:
                plant.is_yekdem = record.is_yekdem
            if record.organization_name and not plant.organization_name:
                plant.organization_name = record.organization_name[:255]
            if record.eic_code and not plant.eic_code:
                plant.eic_code = record.eic_code[:32]
            if record.fuel_type != "other" and plant.fuel_type in (None, "other"):
                plant.fuel_type = record.fuel_type
            province, district = _resolve_location(record, provinces_by_norm, districts_by_province_name, districts_by_name)
            if district is not None and province is None:
                province = province_by_id.get(district.province_id)
            if plant.province_id is None and province is not None:
                plant.province_id = province.id
            if plant.district_id is None and district is not None:
                plant.district_id = district.id
                if plant.lat is None or plant.lon is None:
                    plant.lat, plant.lon = district.lat, district.lon
            if record.lat is not None and record.lon is not None and (plant.lat is None or plant.lon is None):
                plant.lat, plant.lon = record.lat, record.lon
            plant.updated_at = now
            continue

        report.unmatched_records.append(result)
        report.unmatched += 1
        if create_unmatched and not dry_run:
            province, district = _resolve_location(record, provinces_by_norm, districts_by_province_name, districts_by_name)
            if district is not None and province is None:
                province = province_by_id.get(district.province_id)
            lat = record.lat if record.lat is not None else (district.lat if district is not None else None)
            lon = record.lon if record.lon is not None else (district.lon if district is not None else None)
            session.add(
                PowerPlant(
                    epias_plant_id=None,
                    eic_code=record.eic_code[:32] if record.eic_code else None,
                    epdk_license_no=record.license_no,
                    name=record.plant_name[:255],
                    short_name=None,
                    organization_name=record.organization_name[:255] if record.organization_name else None,
                    fuel_type=record.fuel_type,
                    licensed_mw=round(max(0.0, record.licensed_mw), 4) if record.licensed_mw is not None else None,
                    operational_mw=round(max(0.0, record.operational_mw), 4) if record.operational_mw is not None else None,
                    is_hybrid=record.is_hybrid,
                    is_yekdem=bool(record.is_yekdem),
                    province_id=province.id if province is not None else None,
                    district_id=district.id if district is not None else None,
                    lat=lat,
                    lon=lon,
                    is_active=True,
                    updated_at=now,
                )
            )
            report.created += 1

    if report_path is not None:
        report.report_path = str(write_unmatched_report(report_path, report))
    if not dry_run:
        await session.flush()
    return report


async def import_epdk_plants_file(
    session: AsyncSession,
    file_path: Path | str,
    *,
    threshold: float = DEFAULT_MATCH_THRESHOLD,
    dry_run: bool = False,
    create_unmatched: bool = False,
    report_path: Path | str | None = None,
) -> EpdkImportReport:
    records = parse_epdk_plants_file(file_path)
    return await import_epdk_plants(
        session,
        records,
        threshold=threshold,
        dry_run=dry_run,
        create_unmatched=create_unmatched,
        report_path=report_path,
    )


async def import_epdk_samples(
    session: AsyncSession,
    *,
    sample_path: Path | str | None = None,
    dry_run: bool = False,
) -> EpdkImportReport:
    """Import the committed sample EPDK plant CSV (used by mock/offline runs)."""
    path = Path(sample_path) if sample_path is not None else DEFAULT_EPDK_SAMPLE_PATH
    if not path.is_file():
        report = EpdkImportReport(dry_run=dry_run)
        return report
    return await import_epdk_plants_file(session, path, dry_run=dry_run, create_unmatched=False, report_path=None)


# ---------------------------------------------------------------------------
# Tariffs (EPDK electricity tariff table)
# ---------------------------------------------------------------------------
_CONSUMER_GROUP_ALIASES: dict[str, str] = {
    "residential": "residential",
    "mesken": "residential",
    "konut": "residential",
    "hane": "residential",
    "commercial": "commercial",
    "ticarethane": "commercial",
    "ticari": "commercial",
    "isyeri": "commercial",
    "industrial": "industrial",
    "sanayi": "industrial",
    "endustri": "industrial",
    "sanayici": "industrial",
    "agricultural": "agricultural",
    "tarimsal": "agricultural",
    "tarim": "agricultural",
    "sulama": "agricultural",
    "streetlighting": "street_lighting",
    "sokakaydinlatma": "street_lighting",
    "aydinlatma": "street_lighting",
    "other": "other",
    "diger": "other",
}

_TIME_TYPE_ALIASES: dict[str, str] = {
    "single": "single",
    "tek": "single",
    "tekzamanli": "single",
    "tekkademe": "single",
    "double": "double",
    "iki": "double",
    "ikizamanli": "double",
    "cift": "double",
    "ciftzamanli": "double",
    "triple": "triple",
    "uc": "triple",
    "uczamanli": "triple",
    "ciftkademe": "triple",
}

_TARIFF_FIELD_ALIASES: dict[str, frozenset[str]] = {
    "effective_from": frozenset({"effectivefrom", "effectivefromdate", "gecerliliktarihi", "yururluktarihi", "yururlukte", "date", "tarih"}),
    "consumer_group": frozenset({"consumergroup", "abonegrubu", "abonegrup", "grup", "tariffgroup"}),
    "voltage_level": frozenset({"voltagelevel", "gerilimseviyesi", "gerilim", "voltaj"}),
    "time_type": frozenset({"timetype", "zamantipi", "zamani", "zaman", "kademe"}),
    "energy_kr_kwh": frozenset({"energykrkwh", "enerji", "enerjibedeli", "enerjikirilim", "energy", "enerjibirimfiyat"}),
    "distribution_kr_kwh": frozenset({"distributionkrkwh", "dagitim", "dagitimbedeli", "dagitimbirimfiyat", "distribution"}),
    "total_kr_kwh": frozenset({"totalkrkwh", "toplam", "total", "birimfiyat", "toplambirimfiyat"}),
    "source_url": frozenset({"sourceurl", "kaynak", "kaynakurl", "url"}),
}


def normalize_consumer_group(raw: Any) -> str:
    key = normalize_key(raw)
    group = _CONSUMER_GROUP_ALIASES.get(key)
    if group is None or group not in TARIFF_CONSUMER_GROUPS:
        raise EpdkImportError(f"Bilinmeyen abone grubu: {raw!r}")
    return group


def normalize_time_type(raw: Any) -> str:
    if raw is None or str(raw).strip() == "":
        return "single"
    key = normalize_key(raw)
    time_type = _TIME_TYPE_ALIASES.get(key)
    if time_type is None or time_type not in TARIFF_TIME_TYPES:
        raise EpdkImportError(f"Bilinmeyen zaman tipi: {raw!r} (tek/iki/üç zamanlı bekleniyor)")
    return time_type


def _tariff_record_from_mapping(item: dict[str, Any], *, defaults: dict[str, Any] | None = None) -> TariffRecord:
    defaults = defaults or {}
    merged = {**defaults, **{k: v for k, v in item.items() if v not in (None, "")}}
    effective_raw = pick(merged, "effective_from", "effectiveFrom", "effective_from_date", "gecerliliktarihi", "date")
    effective_from = parse_date(effective_raw)
    if effective_from is None:
        raise EpdkImportError(f"Tarife kaydında geçerli bir yürürlük tarihi yok: {item!r}")
    consumer_group = normalize_consumer_group(pick(merged, "consumer_group", "consumerGroup", "abone_grubu", "abonegrubu", "grup"))
    voltage_raw = pick(merged, "voltage_level", "voltageLevel", "gerilim_seviyesi", "gerilim")
    voltage_level = (str(voltage_raw).strip() if voltage_raw not in (None, "") else "unspecified")[:32]
    time_type = normalize_time_type(pick(merged, "time_type", "timeType", "zaman_tipi", "zamantipi"))
    energy = to_float(pick(merged, "energy_kr_kwh", "energyKrKwh", "enerji_kr_kwh", "enerji"))
    distribution = to_float(pick(merged, "distribution_kr_kwh", "distributionKrKwh", "dagitim_kr_kwh", "dagitim"))
    total = to_float(pick(merged, "total_kr_kwh", "totalKrKwh", "toplam_kr_kwh", "toplam"))
    for value in (energy, distribution, total):
        if value is not None and value < 0:
            raise EpdkImportError(f"Tarife birim fiyatı negatif olamaz: {item!r}")
    if total is None and (energy is not None or distribution is not None):
        total = (energy or 0.0) + (distribution or 0.0)
    source_url = pick(merged, "source_url", "sourceUrl", "kaynak_url", "kaynak", "url")
    return TariffRecord(
        effective_from=effective_from,
        consumer_group=consumer_group,
        voltage_level=voltage_level,
        time_type=time_type,
        energy_kr_kwh=round(energy, 4) if energy is not None else None,
        distribution_kr_kwh=round(distribution, 4) if distribution is not None else None,
        total_kr_kwh=round(total, 4) if total is not None else None,
        source_url=(str(source_url)[:512] if source_url else None),
    )


def parse_tariff_json(payload: Any) -> list[TariffRecord]:
    """Parse a tariff JSON document (object with ``tariffs`` list or a bare list)."""
    defaults: dict[str, Any] = {}
    if isinstance(payload, dict):
        items = payload.get("tariffs")
        defaults = {
            key: value
            for key, value in payload.items()
            if key in ("effective_from", "source_url", "effectiveFrom", "sourceUrl")
        }
    elif isinstance(payload, list):
        items = payload
    else:
        raise EpdkImportError("Tarife JSON'u bir nesne veya liste olmalı.")
    if not isinstance(items, list) or not items:
        raise EpdkImportError("Tarife JSON'unda 'tariffs' listesi boş veya yok.")
    return [_tariff_record_from_mapping(item, defaults=defaults) for item in items if isinstance(item, dict)]


def parse_tariff_csv(path: Path) -> list[TariffRecord]:
    rows = _read_csv_rows(path)
    if not rows:
        raise EpdkImportError("Tarife CSV dosyası boş.")
    header_row = rows[0]
    columns: dict[int, str] = {}
    for index, cell in enumerate(header_row):
        key = normalize_key(cell)
        for field_name, aliases in _TARIFF_FIELD_ALIASES.items():
            if key in aliases:
                columns[index] = field_name
                break
    if "effective_from" not in columns.values() or "consumer_group" not in columns.values():
        raise EpdkImportError("Tarife CSV başlığında 'effective_from' ve 'consumer_group' sütunları gerekli.")
    records: list[TariffRecord] = []
    for row in rows[1:]:
        item = {field_name: row[index] for index, field_name in columns.items() if index < len(row)}
        if not any(str(value).strip() for value in item.values()):
            continue
        records.append(_tariff_record_from_mapping(item))
    if not records:
        raise EpdkImportError("Tarife CSV dosyasında geçerli kayıt yok.")
    return records


def load_tariff_records(path: Path | str) -> list[TariffRecord]:
    file_path = Path(path)
    if not file_path.is_file():
        raise EpdkImportError(f"Dosya bulunamadı: {file_path}")
    suffix = file_path.suffix.lower()
    if suffix == ".json":
        try:
            payload = json.loads(file_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise EpdkImportError(f"Tarife JSON'u okunamadı: {exc}") from exc
        return parse_tariff_json(payload)
    if suffix in (".csv", ".txt"):
        return parse_tariff_csv(file_path)
    raise EpdkImportError(f"Desteklenmeyen tarife dosya uzantısı: {suffix} (JSON veya CSV)")


async def import_tariffs(
    session: AsyncSession,
    records: Sequence[TariffRecord],
    *,
    dry_run: bool = False,
) -> int:
    """Upsert tariff records into ``epdk_tariffs``; returns the number of rows processed."""
    rows = [
        {
            "effective_from": record.effective_from,
            "consumer_group": record.consumer_group,
            "voltage_level": record.voltage_level,
            "time_type": record.time_type,
            "energy_kr_kwh": record.energy_kr_kwh,
            "distribution_kr_kwh": record.distribution_kr_kwh,
            "total_kr_kwh": record.total_kr_kwh,
            "source_url": record.source_url,
        }
        for record in records
    ]
    if dry_run:
        return len(rows)
    return await upsert_rows(
        session,
        EpdkTariff,
        rows,
        index_elements=["effective_from", "consumer_group", "voltage_level", "time_type"],
        update_columns=["energy_kr_kwh", "distribution_kr_kwh", "total_kr_kwh", "source_url"],
    )


async def import_tariffs_file(session: AsyncSession, file_path: Path | str, *, dry_run: bool = False) -> tuple[int, int]:
    """Return ``(records_loaded, rows_upserted)``."""
    records = load_tariff_records(file_path)
    written = await import_tariffs(session, records, dry_run=dry_run)
    return len(records), written


async def import_sample_tariffs(
    session: AsyncSession,
    *,
    sample_path: Path | str | None = None,
    dry_run: bool = False,
) -> tuple[int, int]:
    path = Path(sample_path) if sample_path is not None else DEFAULT_TARIFF_SAMPLE_PATH
    if not path.is_file():
        return 0, 0
    return await import_tariffs_file(session, path, dry_run=dry_run)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.etl.epdk_importer",
        description="EPDK EPVYS üretim lisansı (Excel/CSV) ve elektrik tarife tablosu içe aktarıcı.",
    )
    parser.add_argument("--file", type=Path, help="EPDK EPVYS tesis listesi (.xlsx veya .csv)")
    parser.add_argument("--tariffs-file", type=Path, help="EPDK elektrik tarife tablosu (.json veya .csv)")
    parser.add_argument("--sample", action="store_true", help="Depodaki örnek EPDK tesis + tarife dosyalarını içe aktar")
    parser.add_argument("--report", type=Path, default=None, help="Eşleşmeyen kayıtlar için inceleme CSV yolu")
    parser.add_argument("--threshold", type=float, default=DEFAULT_MATCH_THRESHOLD, help="Fuzzy isim eşleşme eşiği (0-1)")
    parser.add_argument("--create-unmatched", action="store_true", help="Eşleşmeyen EPDK kayıtlarını yeni santral olarak ekle")
    parser.add_argument("--dry-run", action="store_true", help="Veritabanına yazmadan eşleştirme raporu üret")
    parser.add_argument("--database-url", default=None, help="DATABASE_URL geçersiz kılma")
    parser.add_argument("--quiet", action="store_true")
    return parser


def _print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


async def _run_cli(args: argparse.Namespace, database_url: str) -> dict[str, Any]:
    engine: AsyncEngine = create_engine_from_url(database_url)
    output: dict[str, Any] = {"status": "ok", "dry_run": bool(args.dry_run), "results": {}}
    try:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            if args.sample or args.file is not None:
                file_path = DEFAULT_EPDK_SAMPLE_PATH if args.sample else args.file
                report_path = args.report
                report = await import_epdk_plants_file(
                    session,
                    file_path,
                    threshold=args.threshold,
                    dry_run=args.dry_run,
                    create_unmatched=args.create_unmatched,
                    report_path=report_path,
                )
                output["results"]["plants"] = report.summary()
            if args.sample or args.tariffs_file is not None:
                tariffs_path = DEFAULT_TARIFF_SAMPLE_PATH if args.sample else args.tariffs_file
                loaded, written = await import_tariffs_file(session, tariffs_path, dry_run=args.dry_run)
                output["results"]["tariffs"] = {"records": loaded, "written": written}
            if args.dry_run:
                await session.rollback()
            else:
                await session.commit()
    finally:
        await engine.dispose()
    return output


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not args.sample and args.file is None and args.tariffs_file is None:
        parser.print_help()
        return 2
    if not (0.0 < args.threshold <= 1.0):
        print("--threshold 0 ile 1 arasında olmalı.", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.WARNING if args.quiet else logging.INFO, format="%(levelname)s | %(name)s | %(message)s")
    database_url = args.database_url or get_settings().database_url
    try:
        output = asyncio.run(_run_cli(args, database_url))
    except EpdkImportError as exc:
        print(f"EPDK içe aktarma hatası: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"EPDK içe aktarma başarısız: {type(exc).__name__}: {str(exc).splitlines()[0][:300]}", file=sys.stderr)
        return 1
    _print_json(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
