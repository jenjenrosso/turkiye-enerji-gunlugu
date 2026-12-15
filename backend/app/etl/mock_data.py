"""Deterministic mock data sources for offline development and tests.

``--mock`` mode swaps the live HTTP clients (EPİAŞ, TCMB EVDS, ENTSO-E) for
these generators. They return payloads with the *same field names* as the real
endpoints (``price``/``priceUsd``/``priceEur`` for MCP, ``systemMarginalPrice``
for SMF, ``toplam``/``ruzgar``/``uevcbId`` for KGÜP bulk, ``faultDetails`` for
PMS messages, …) so the normal parsing code paths are exercised end-to-end
without network access or credentials.
"""

from __future__ import annotations

import random
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from app.etl.time_utils import (
    TURKEY_TZ,
    UTC,
    ensure_utc,
    month_bounds,
    to_turkey_date,
    turkey_day_utc_bounds,
    utcnow,
)


@dataclass(frozen=True)
class MockPlant:
    epias_plant_id: int
    uevcb_id: int
    name: str
    short_name: str
    organization_name: str
    fuel_type: str
    raw_fuel: str
    licensed_mw: float
    operational_mw: float
    is_hybrid: bool
    is_yekdem: bool
    province_name: str
    district_name: str
    eic_code: str
    epdk_license_no: str


MOCK_ORGANIZATIONS: tuple[str, ...] = (
    "Ege Rüzgar Enerji A.Ş.",
    "Marmara Enerji Üretim A.Ş.",
    "Kuzeybatı Rüzgar A.Ş.",
    "Anadolu Güneş Yatırımları A.Ş.",
    "Akdeniz Güneş Enerji A.Ş.",
    "Güneydoğu Güneş A.Ş.",
    "Kapadokya Enerji A.Ş.",
    "Doğu Karadeniz Hidro A.Ş.",
    "Güneydoğu Hidro Enerji A.Ş.",
    "Doğu Hidro Enerji A.Ş.",
    "Trakya Elektrik Üretim A.Ş.",
    "Güney Termik Enerji A.Ş.",
    "Ege Termik Üretim A.Ş.",
    "Karadeniz Termik A.Ş.",
    "Ege Jeotermal Enerji A.Ş.",
    "Karadeniz Biyoenerji A.Ş.",
)

MOCK_PLANTS: tuple[MockPlant, ...] = (
    MockPlant(1001, 5001, "Karaburun Rüzgar Santrali", "Karaburun RES", "Ege Rüzgar Enerji A.Ş.", "wind", "Rüzgar", 150, 120, False, True, "İzmir", "Karaburun", "TR-MOCK-W-1001", "EPDK-MOCK-1001"),
    MockPlant(1002, 5002, "Çeşme Rüzgar Santrali", "Çeşme RES", "Ege Rüzgar Enerji A.Ş.", "wind", "Rüzgar", 90, 90, False, True, "İzmir", "Çeşme", "TR-MOCK-W-1002", "EPDK-MOCK-1002"),
    MockPlant(1003, 5003, "Bandırma Rüzgar Santrali", "Bandırma RES", "Marmara Enerji Üretim A.Ş.", "wind", "Rüzgar", 140, 100, False, False, "Balıkesir", "Bandırma", "TR-MOCK-W-1003", "EPDK-MOCK-1003"),
    MockPlant(1004, 5004, "Ezine Rüzgar Santrali", "Ezine RES", "Kuzeybatı Rüzgar A.Ş.", "wind", "Rüzgar", 80, 80, False, True, "Çanakkale", "Ezine", "TR-MOCK-W-1004", "EPDK-MOCK-1004"),
    MockPlant(1005, 5005, "Karapınar Güneş Santrali", "Karapınar GES", "Anadolu Güneş Yatırımları A.Ş.", "solar", "Güneş", 1350, 1000, False, False, "Konya", "Karapınar", "TR-MOCK-S-1005", "EPDK-MOCK-1005"),
    MockPlant(1006, 5006, "Elmalı Güneş Santrali", "Elmalı GES", "Akdeniz Güneş Enerji A.Ş.", "solar", "Güneş", 80, 60, False, True, "Antalya", "Elmalı", "TR-MOCK-S-1006", "EPDK-MOCK-1006"),
    MockPlant(1007, 5007, "Kızıltepe Güneş Santrali", "Kızıltepe GES", "Güneydoğu Güneş A.Ş.", "solar", "Güneş", 150, 120, False, True, "Mardin", "Kızıltepe", "TR-MOCK-S-1007", "EPDK-MOCK-1007"),
    MockPlant(1008, 5008, "Acıgöl Güneş Santrali", "Acıgöl GES", "Kapadokya Enerji A.Ş.", "solar", "Güneş", 60, 50, False, True, "Nevşehir", "Acıgöl", "TR-MOCK-S-1008", "EPDK-MOCK-1008"),
    MockPlant(1009, 5009, "Karatay Hibrit Güneş Santrali", "Karatay Hibrit", "Anadolu Güneş Yatırımları A.Ş.", "solar", "Güneş", 120, 100, True, False, "Konya", "Karatay", "TR-MOCK-H-1009", "EPDK-MOCK-1009"),
    MockPlant(1010, 5010, "Yusufeli Hidroelektrik Santrali", "Yusufeli HES", "Doğu Karadeniz Hidro A.Ş.", "hydro", "Barajlı Hidroelektrik", 558, 558, False, False, "Artvin", "Yusufeli", "TR-MOCK-H-1010", "EPDK-MOCK-1010"),
    MockPlant(1011, 5011, "Atatürk Hidroelektrik Santrali", "Atatürk HES", "Güneydoğu Hidro Enerji A.Ş.", "hydro", "Barajlı Hidroelektrik", 2400, 2400, False, False, "Şanlıurfa", "Bozova", "TR-MOCK-H-1011", "EPDK-MOCK-1011"),
    MockPlant(1012, 5012, "Keban Hidroelektrik Santrali", "Keban HES", "Doğu Hidro Enerji A.Ş.", "hydro", "Barajlı Hidroelektrik", 1330, 1330, False, False, "Elazığ", "Keban", "TR-MOCK-H-1012", "EPDK-MOCK-1012"),
    MockPlant(1013, 5013, "Borçka Hidroelektrik Santrali", "Borçka HES", "Doğu Karadeniz Hidro A.Ş.", "hydro", "Barajlı Hidroelektrik", 300, 300, False, False, "Artvin", "Borçka", "TR-MOCK-H-1013", "EPDK-MOCK-1013"),
    MockPlant(1014, 5014, "Gebze Doğalgaz Santrali", "Gebze DGK", "Marmara Enerji Üretim A.Ş.", "natural_gas", "Doğalgaz", 800, 800, False, False, "Kocaeli", "Gebze", "TR-MOCK-G-1014", "EPDK-MOCK-1014"),
    MockPlant(1015, 5015, "Marmaraereğlisi Doğalgaz Santrali", "Marmaraereğlisi DGK", "Trakya Elektrik Üretim A.Ş.", "natural_gas", "Doğalgaz", 600, 600, False, False, "Tekirdağ", "Marmaraereğlisi", "TR-MOCK-G-1015", "EPDK-MOCK-1015"),
    MockPlant(1016, 5016, "Afşin-Elbistan Termik Santrali", "Afşin-Elbistan A", "Güney Termik Enerji A.Ş.", "coal", "Linyit", 1355, 1355, False, False, "Kahramanmaraş", "Afşin", "TR-MOCK-C-1016", "EPDK-MOCK-1016"),
    MockPlant(1017, 5017, "Soma Termik Santrali A", "Soma Termik", "Ege Termik Üretim A.Ş.", "coal", "Linyit", 510, 510, False, False, "Manisa", "Soma", "TR-MOCK-C-1017", "EPDK-MOCK-1017"),
    MockPlant(1018, 5018, "Çatalağzı Termik Santrali", "Çatalağzı Termik", "Karadeniz Termik A.Ş.", "coal", "İthal Kömür", 300, 300, False, False, "Zonguldak", "Kilimli", "TR-MOCK-C-1018", "EPDK-MOCK-1018"),
    MockPlant(1019, 5019, "Kızıldere Jeotermal Santrali", "Kızıldere JES", "Ege Jeotermal Enerji A.Ş.", "geothermal", "Jeotermal", 260, 260, False, False, "Denizli", "Sarayköy", "TR-MOCK-J-1019", "EPDK-MOCK-1019"),
    MockPlant(1020, 5020, "Germencik Jeotermal Santrali", "Germencik JES", "Ege Jeotermal Enerji A.Ş.", "geothermal", "Jeotermal", 160, 160, False, False, "Aydın", "Germencik", "TR-MOCK-J-1020", "EPDK-MOCK-1020"),
    MockPlant(1021, 5021, "Bafra Biyokütle Santrali", "Bafra Biyokütle", "Karadeniz Biyoenerji A.Ş.", "biomass", "Biyokütle", 30, 25, False, True, "Samsun", "Bafra", "TR-MOCK-B-1021", "EPDK-MOCK-1021"),
    MockPlant(1022, 5022, "Silivri Rüzgar Santrali", "Silivri RES", "Trakya Elektrik Üretim A.Ş.", "wind", "Rüzgar", 60, 45, False, True, "İstanbul", "Silivri", "TR-MOCK-W-1022", "EPDK-MOCK-1022"),
)

# (message id, plant id, start offset from "today" in hours, duration hours, unavailable MW, fault type, description)
_MOCK_OUTAGE_SPECS: tuple[tuple[str, int, int, int, float, str, str], ...] = (
    ("PMS-MOCK-0001", 1003, 0, 30, 35.0, "Plansız Arıza", "Trafo arızası nedeniyle 35 MW kapasite devre dışı (mock)."),
    ("PMS-MOCK-0002", 1017, 6, 36, 85.0, "Plansız Arıza", "Kazan/baca gazı arızası; 85 MW ünite servis dışı (mock)."),
    ("PMS-MOCK-0003", 1014, -72, 24, 120.0, "Planlı Bakım", "Yıllık planlı bakım penceresi (mock, geçmiş kayıt)."),
    ("PMS-MOCK-0004", 1010, -12, 36, 60.0, "Plansız Arıza", "Bakım/onarım çalışması nedeniyle 60 MW kısıt (mock)."),
)

_MOCK_DAMS: tuple[tuple[str, str, float, float, float, float, float], ...] = (
    # (basin, dam, active_fill_pct, prev_year_fill_pct, inflow_m3s, energy_equivalent_gwh, avail_factor)
    ("Fırat Havzası", "Keban Barajı", 62.4, 54.1, 410.0, 18500.0, 0.96),
    ("Fırat Havzası", "Atatürk Barajı", 58.7, 51.3, 520.0, 26400.0, 0.95),
    ("Fırat Havzası", "Karakaya Barajı", 60.2, 52.8, 445.0, 9200.0, 0.95),
    ("Çoruh Havzası", "Yusufeli Barajı", 71.5, 66.0, 210.0, 5900.0, 0.94),
    ("Dicle Havzası", "Ilısu Barajı", 68.9, 61.7, 330.0, 10400.0, 0.94),
    ("Kızılırmak Havzası", "Hirfanlı Barajı", 44.3, 39.5, 145.0, 2400.0, 0.92),
    ("Kızılırmak Havzası", "Boyabat Barajı", 66.1, 58.4, 150.0, 3600.0, 0.93),
    ("Gediz Havzası", "Demirköprü Barajı", 41.8, 36.2, 38.0, 1050.0, 0.9),
    ("Seyhan Havzası", "Seyhan Barajı", 49.6, 45.9, 95.0, 1400.0, 0.9),
    ("Manavgat Havzası", "Oymapınar Barajı", 55.2, 48.7, 72.0, 1250.0, 0.91),
)

_RAW_FUEL_LABELS: dict[str, str] = {
    "wind": "Rüzgar",
    "solar": "Güneş",
    "hydro": "Barajlı Hidroelektrik",
    "natural_gas": "Doğalgaz",
    "coal": "Linyit",
    "geothermal": "Jeotermal",
    "biomass": "Biyokütle",
    "oil": "Fuel Oil",
    "other": "Diğer",
}

# Unlicensed generation added only to the finalized UEVM series (not visible in real-time SCADA).
_UNLICENSED_UEVM_MW: dict[str, float] = {"solar": 2600.0, "wind": 900.0, "biomass": 150.0}


def _iter_local_hours(start_day: date, end_day: date) -> Iterator[datetime]:
    """Yield aware Europe/Istanbul top-of-hour datetimes for each day in the range."""
    current = start_day
    while current <= end_day:
        for hour in range(24):
            yield datetime(current.year, current.month, current.day, hour, tzinfo=TURKEY_TZ)
        current += timedelta(days=1)


class MockEpiasSource:
    """Deterministic EPİAŞ-like data source for ``--mock`` ETL runs and tests."""

    def __init__(self, *, now: datetime | None = None, seed: int = 20260701, usd_try: float = 43.8, eur_try: float = 51.2) -> None:
        self.now = ensure_utc(now) if now is not None else utcnow()
        self.seed = seed
        self.usd_try = usd_try
        self.eur_try = eur_try
        self.plants: tuple[MockPlant, ...] = MOCK_PLANTS
        self._org_ids: dict[str, int] = {name: 501 + index for index, name in enumerate(MOCK_ORGANIZATIONS)}
        self._plant_by_id: dict[int, MockPlant] = {p.epias_plant_id: p for p in self.plants}
        self._plant_by_uevcb: dict[int, MockPlant] = {p.uevcb_id: p for p in self.plants}
        self._outages = self._build_outages()

    # ------------------------------------------------------------- helpers
    def _rng(self, *parts: Any) -> random.Random:
        return random.Random(":".join([str(self.seed), *[str(part) for part in parts]]))

    def _org_id(self, plant: MockPlant) -> int:
        return self._org_ids[plant.organization_name]

    def _build_outages(self) -> list[dict[str, Any]]:
        today = to_turkey_date(self.now)
        day_start = datetime(today.year, today.month, today.day, tzinfo=TURKEY_TZ)
        outages: list[dict[str, Any]] = []
        for message_id, plant_id, offset_hours, duration_hours, mw, fault_type, description in _MOCK_OUTAGE_SPECS:
            plant = self._plant_by_id[plant_id]
            start = day_start + timedelta(hours=offset_hours)
            end = start + timedelta(hours=duration_hours)
            outages.append(
                {
                    "message_id": message_id,
                    "plant": plant,
                    "start": start,
                    "end": end,
                    "mw": mw,
                    "fault_type": fault_type,
                    "description": description,
                }
            )
        return outages

    def _outage_loss(self, plant_id: int, ts_utc: datetime) -> float:
        loss = 0.0
        for outage in self._outages:
            if outage["plant"].epias_plant_id == plant_id and outage["start"] <= ts_utc < outage["end"]:
                loss += float(outage["mw"])
        return loss

    def _profile_cf(self, plant: MockPlant, ts_utc: datetime) -> float:
        local = ts_utc.astimezone(TURKEY_TZ)
        hour = local.hour
        stamp = local.strftime("%Y-%m-%dT%H")
        rng = self._rng("profile", plant.epias_plant_id, stamp)
        noise = rng.uniform(-1.0, 1.0)

        if plant.fuel_type == "wind":
            cf = 0.34 + 0.11 * (1 if 4 <= hour <= 9 or 18 <= hour <= 22 else -1) + 0.08 * noise
            return min(0.85, max(0.03, cf))
        if plant.fuel_type == "solar":
            daylight = max(0.0, __import__("math").sin(__import__("math").pi * (hour - 5) / 14.0)) if 5 <= hour <= 19 else 0.0
            solar_cf = 0.84 * daylight * (0.82 + 0.10 * noise)
            if plant.is_hybrid:
                wind_cf = 0.26 + 0.06 * noise
                return min(0.85, max(0.02, 0.6 * solar_cf + wind_cf))
            return min(0.88, max(0.0, solar_cf))
        if plant.fuel_type == "hydro":
            return min(0.6, max(0.15, 0.32 + 0.06 * noise + 0.04 * __import__("math").sin(2 * __import__("math").pi * hour / 24.0)))
        if plant.fuel_type == "natural_gas":
            peak = hour in range(7, 11) or hour in range(17, 22)
            return min(0.88, max(0.2, (0.64 if peak else 0.36) + 0.06 * noise))
        if plant.fuel_type == "coal":
            return min(0.78, max(0.4, 0.6 + 0.05 * noise))
        if plant.fuel_type == "geothermal":
            return min(0.9, max(0.6, 0.79 + 0.035 * noise))
        if plant.fuel_type == "biomass":
            return min(0.8, max(0.45, 0.63 + 0.05 * noise))
        return min(0.7, max(0.1, 0.4 + 0.08 * noise))

    def plant_generation_mw(self, plant: MockPlant, ts_utc: datetime) -> float:
        loss = self._outage_loss(plant.epias_plant_id, ts_utc)
        effective_mw = max(0.0, plant.operational_mw - loss)
        return round(effective_mw * self._profile_cf(plant, ts_utc), 2)

    def plant_kgup_mw(self, plant: MockPlant, ts_utc: datetime) -> float:
        actual = self.plant_generation_mw(plant, ts_utc)
        rng = self._rng("kgup", plant.epias_plant_id, ts_utc.astimezone(TURKEY_TZ).strftime("%Y-%m-%dT%H"))
        bias = rng.uniform(-0.12, 0.10) if plant.fuel_type in ("wind", "solar") else rng.uniform(-0.06, 0.06)
        return round(max(0.0, actual * (1.0 + bias)), 2)

    def plant_aic_mw(self, plant: MockPlant, ts_utc: datetime) -> float:
        loss = self._outage_loss(plant.epias_plant_id, ts_utc)
        rng = self._rng("aic", plant.epias_plant_id, ts_utc.astimezone(TURKEY_TZ).strftime("%Y-%m-%dT%H"))
        availability = rng.uniform(0.92, 0.99) if plant.fuel_type == "hydro" else rng.uniform(0.86, 0.98)
        return round(max(0.0, plant.operational_mw * availability - loss), 2)

    def _source_generation_mw(self, ts_utc: datetime) -> dict[str, float]:
        totals: dict[str, float] = {}
        for plant in self.plants:
            totals[plant.fuel_type] = totals.get(plant.fuel_type, 0.0) + self.plant_generation_mw(plant, ts_utc)
        return totals

    def _ptf_try(self, ts_utc: datetime) -> float:
        local = ts_utc.astimezone(TURKEY_TZ)
        hour = local.hour
        rng = self._rng("ptf", local.strftime("%Y-%m-%dT%H"))
        shape = 1.0
        if hour in range(7, 11) or hour in range(17, 22):
            shape = 1.22
        elif hour <= 5:
            shape = 0.82
        elif hour in range(12, 16):
            shape = 0.92
        daily = 1.0 + 0.04 * __import__("math").sin(2 * __import__("math").pi * local.timetuple().tm_yday / 45.0)
        return round(3000.0 * shape * daily * (0.96 + 0.08 * rng.random()), 2)

    def _smf_and_status(self, ts_utc: datetime) -> tuple[float, str, float, float]:
        local = ts_utc.astimezone(TURKEY_TZ)
        ptf = self._ptf_try(ts_utc)
        rng = self._rng("dgp", local.strftime("%Y-%m-%dT%H"))
        smf = round(ptf * rng.uniform(0.93, 1.08), 2)
        if smf > ptf * 1.02:
            status = "Enerji Açığı"
        elif smf < ptf * 0.98:
            status = "Enerji Fazlası"
        else:
            status = "Dengede"
        pos_imbalance = round(ptf * rng.uniform(0.955, 0.985), 4)
        neg_imbalance = round(smf * rng.uniform(1.035, 1.075), 4)
        return smf, status, pos_imbalance, neg_imbalance

    @staticmethod
    def _days(start_date: Any, end_date: Any) -> tuple[date, date]:
        start = to_turkey_date(start_date)
        end = to_turkey_date(end_date)
        if end < start:
            end = start
        return start, end

    # ----------------------------------------------------------- market data
    async def fetch_mcp(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows: list[dict[str, Any]] = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            price = self._ptf_try(ts_utc)
            rows.append(
                {
                    "date": local.isoformat(),
                    "hour": local.strftime("%H:%M"),
                    "price": price,
                    "priceUsd": round(price / self.usd_try, 2),
                    "priceEur": round(price / self.eur_try, 2),
                }
            )
        return rows

    async def fetch_wap(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows = []
        for local in _iter_local_hours(start, end):
            rng = self._rng("wap", local.strftime("%Y-%m-%dT%H"))
            ts_utc = local.astimezone(UTC)
            rows.append({"date": local.isoformat(), "hour": local.strftime("%H:%M"), "wap": round(self._ptf_try(ts_utc) * rng.uniform(0.97, 1.03), 2)})
        return rows

    async def fetch_smp(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            smf, _, _, _ = self._smf_and_status(ts_utc)
            rows.append({"date": local.isoformat(), "hour": local.isoformat(), "systemMarginalPrice": smf})
        return rows

    async def fetch_system_direction(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            _, status, _, _ = self._smf_and_status(ts_utc)
            rows.append({"date": local.isoformat(), "systemDirection": status})
        return rows

    async def fetch_bpm_up(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            _, status, _, _ = self._smf_and_status(ts_utc)
            rng = self._rng("yal", local.strftime("%Y-%m-%dT%H"))
            base = 900.0 if status == "Enerji Açığı" else 220.0
            rows.append({"date": local.isoformat(), "yal": round(base + rng.uniform(100.0, 500.0), 2)})
        return rows

    async def fetch_bpm_down(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            _, status, _, _ = self._smf_and_status(ts_utc)
            rng = self._rng("yat", local.strftime("%Y-%m-%dT%H"))
            base = 900.0 if status == "Enerji Fazlası" else 220.0
            rows.append({"date": local.isoformat(), "yat": round(base + rng.uniform(100.0, 500.0), 2)})
        return rows

    async def fetch_ptf_smf_imbalance(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            ptf = self._ptf_try(ts_utc)
            smf, status, pos_imb, neg_imb = self._smf_and_status(ts_utc)
            rows.append(
                {
                    "date": local.isoformat(),
                    "time": local.isoformat(),
                    "ptf": ptf,
                    "smf": smf,
                    "positiveImbalance": pos_imb,
                    "negativeImbalance": neg_imb,
                    "systemStatus": status,
                }
            )
        return rows

    # ------------------------------------------------ generation & consumption
    async def fetch_generation_realtime(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            by_source = self._source_generation_mw(ts_utc)
            rng = self._rng("rtgen", local.strftime("%Y-%m-%dT%H"))
            wind = round(by_source.get("wind", 0.0), 2)
            sun = round(by_source.get("solar", 0.0), 2)
            natural_gas = round(by_source.get("natural_gas", 0.0), 2)
            hydro = round(by_source.get("hydro", 0.0), 2)
            coal = by_source.get("coal", 0.0)
            lignite = round(coal * 0.68, 2)
            import_coal = round(coal - lignite, 2)
            geothermal = round(by_source.get("geothermal", 0.0), 2)
            biomass = round(by_source.get("biomass", 0.0), 2)
            import_export = round(rng.uniform(-350.0, 120.0), 2)
            total = round(wind + sun + natural_gas + hydro + lignite + import_coal + geothermal + biomass + import_export, 2)
            rows.append(
                {
                    "date": local.isoformat(),
                    "hour": local.strftime("%H:%M"),
                    "total": total,
                    "naturalGas": natural_gas,
                    "dammedHydro": hydro,
                    "river": 0.0,
                    "lignite": lignite,
                    "importCoal": import_coal,
                    "asphaltiteCoal": 0.0,
                    "blackCoal": 0.0,
                    "wind": wind,
                    "sun": sun,
                    "fueloil": 0.0,
                    "naphta": 0.0,
                    "lng": 0.0,
                    "geothermal": geothermal,
                    "biomass": biomass,
                    "wasteheat": 0.0,
                    "importExport": import_export,
                }
            )
        return rows

    async def fetch_plant_list(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        return [
            {
                "powerPlantId": plant.epias_plant_id,
                "powerPlantName": plant.name,
                "shortName": plant.short_name,
                "eic": plant.eic_code,
                "organizationId": self._org_id(plant),
                "organizationName": plant.organization_name,
                "uevcbId": plant.uevcb_id,
                "fuelType": plant.raw_fuel,
                "licensedMw": plant.licensed_mw,
                "operationalMw": plant.operational_mw,
                "isHybrid": plant.is_hybrid,
                "isYekdem": plant.is_yekdem,
                "provinceName": plant.province_name,
                "districtName": plant.district_name,
            }
            for plant in self.plants
        ]

    async def fetch_organization_list(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        return [
            {"organizationId": org_id, "organizationName": name, "organizationShortName": name.split(" A.Ş.")[0][:24]}
            for name, org_id in self._org_ids.items()
        ]

    async def fetch_realtime_generation_bulk(self, day: Any, pp_ids: Sequence[Any]) -> list[dict[str, Any]]:
        start, end = self._days(day, day)
        wanted = {int(item) for item in pp_ids if str(item).isdigit()}
        plants = [p for p in self.plants if p.epias_plant_id in wanted] if wanted else list(self.plants)
        rows: list[dict[str, Any]] = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            for plant in plants:
                rows.append(
                    {
                        "date": local.isoformat(),
                        "hour": local.strftime("%H:%M"),
                        "powerPlantId": plant.epias_plant_id,
                        "generation": self.plant_generation_mw(plant, ts_utc),
                    }
                )
        return rows

    async def fetch_kgup_bulk(self, day: Any, uevcb_ids: Sequence[Any], region: str = "TR1") -> list[dict[str, Any]]:
        start, end = self._days(day, day)
        wanted = {int(item) for item in uevcb_ids if str(item).isdigit()}
        plants = [p for p in self.plants if p.uevcb_id in wanted] if wanted else list(self.plants)
        rows: list[dict[str, Any]] = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            for plant in plants:
                kgup = self.plant_kgup_mw(plant, ts_utc)
                wind_part = kgup if plant.fuel_type == "wind" else round(kgup * 0.3, 2) if plant.is_hybrid else 0.0
                rows.append(
                    {
                        "date": local.isoformat(),
                        "time": local.strftime("%H:%M"),
                        "orgId": self._org_id(plant),
                        "uevcbId": plant.uevcb_id,
                        "uevcbName": plant.name,
                        "toplam": kgup,
                        "ruzgar": wind_part,
                        "gunes": kgup - wind_part if plant.fuel_type in ("solar", "wind") or plant.is_hybrid else 0.0,
                    }
                )
        return rows

    async def fetch_aic(
        self,
        start_date: Any,
        end_date: Any,
        region: str = "TR1",
        org_id: Any = None,
        uevcb_id: Any = None,
    ) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        plants = list(self.plants)
        if uevcb_id is not None and str(uevcb_id).isdigit():
            plants = [p for p in plants if p.uevcb_id == int(uevcb_id)]
        rows: list[dict[str, Any]] = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            for plant in plants:
                rows.append(
                    {
                        "date": local.isoformat(),
                        "hour": local.strftime("%H:%M"),
                        "powerPlantId": plant.epias_plant_id,
                        "uevcbId": plant.uevcb_id,
                        "uevcbName": plant.name,
                        "aic": self.plant_aic_mw(plant, ts_utc),
                    }
                )
        return rows

    async def fetch_uevm(self, start_date: Any, end_date: Any, pp_id: Any = None) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows: list[dict[str, Any]] = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            by_source = self._source_generation_mw(ts_utc)
            daylight = max(0.0, __import__("math").sin(__import__("math").pi * (local.hour - 5) / 14.0)) if 5 <= local.hour <= 19 else 0.0
            by_source["solar"] = by_source.get("solar", 0.0) + _UNLICENSED_UEVM_MW["solar"] * daylight
            by_source["wind"] = by_source.get("wind", 0.0) + _UNLICENSED_UEVM_MW["wind"] * 0.45
            by_source["biomass"] = by_source.get("biomass", 0.0) + _UNLICENSED_UEVM_MW["biomass"] * 0.6
            for source, value in by_source.items():
                if value <= 0:
                    continue
                rows.append(
                    {
                        "date": local.isoformat(),
                        "source": _RAW_FUEL_LABELS.get(source, source),
                        "injectionQuantity": round(value * 1.01, 2),
                    }
                )
        return rows

    async def fetch_pms_messages(
        self,
        start_date: Any,
        end_date: Any,
        region_id: Any = "1",
        org_id: Any = None,
        uevcb_id: Any = None,
        pp_id: Any = None,
        message_type_id: Any = None,
    ) -> list[dict[str, Any]]:
        start_day, end_day = self._days(start_date, end_date)
        range_start, _ = turkey_day_utc_bounds(start_day)
        _, range_end = turkey_day_utc_bounds(end_day)
        rows: list[dict[str, Any]] = []
        for outage in self._outages:
            if outage["end"] <= range_start or outage["start"] >= range_end:
                continue
            plant: MockPlant = outage["plant"]
            rows.append(
                {
                    "messageId": outage["message_id"],
                    "hour": outage["start"].astimezone(UTC).isoformat(),
                    "organizationId": self._org_id(plant),
                    "organizationName": plant.organization_name,
                    "powerPlantId": plant.epias_plant_id,
                    "powerPlantName": plant.name,
                    "faultDetails": [
                        {
                            "faultType": outage["fault_type"],
                            "faultCausedPowerLoss": outage["mw"],
                            "startDate": outage["start"].astimezone(UTC).isoformat(),
                            "endDate": outage["end"].astimezone(UTC).isoformat(),
                            "description": outage["description"],
                        }
                    ],
                }
            )
        return rows

    async def fetch_realtime_consumption(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            total_gen = sum(self._source_generation_mw(ts_utc).values())
            rng = self._rng("cons", local.strftime("%Y-%m-%dT%H"))
            rows.append(
                {
                    "date": local.isoformat(),
                    "time": local.strftime("%H:%M"),
                    "consumption": round(total_gen * rng.uniform(0.95, 1.04), 2),
                }
            )
        return rows

    async def fetch_load_plan(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            total_gen = sum(self._source_generation_mw(ts_utc).values())
            rng = self._rng("plan", local.strftime("%Y-%m-%dT%H"))
            rows.append(
                {
                    "date": local.isoformat(),
                    "time": local.strftime("%H:%M"),
                    "lep": round(total_gen * rng.uniform(1.01, 1.05), 2),
                }
            )
        return rows

    async def fetch_uecm(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows = []
        for local in _iter_local_hours(start, end):
            ts_utc = local.astimezone(UTC)
            total_gen = sum(self._source_generation_mw(ts_utc).values())
            rng = self._rng("uecm", local.strftime("%Y-%m-%dT%H"))
            rows.append(
                {
                    "period": local.isoformat(),
                    "hour": local.isoformat(),
                    "swv": round(total_gen * rng.uniform(0.97, 1.02), 2),
                }
            )
        return rows

    # ------------------------------------------------------------ renewables
    async def fetch_res_generation_forecast(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        wind_plants = [p for p in self.plants if p.fuel_type == "wind" or p.is_hybrid]
        rows: list[dict[str, Any]] = []
        current = datetime(start.year, start.month, start.day, tzinfo=TURKEY_TZ)
        end_exclusive = datetime(end.year, end.month, end.day, tzinfo=TURKEY_TZ) + timedelta(days=1)
        while current < end_exclusive:
            ts_utc = current.astimezone(UTC)
            rng = self._rng("ritm", current.strftime("%Y-%m-%dT%H:%M"))
            wind_actual = 0.0
            for plant in wind_plants:
                if plant.is_hybrid:
                    wind_actual += plant.operational_mw * (0.26 + 0.05 * rng.uniform(-1, 1))
                else:
                    wind_actual += self.plant_generation_mw(plant, ts_utc)
            forecast = max(0.0, wind_actual * rng.uniform(0.94, 1.07))
            spread = rng.uniform(0.07, 0.13)
            actual = max(0.0, wind_actual * rng.uniform(0.90, 1.09))
            q25 = max(0.0, forecast * (1.0 - 0.6 * spread))
            q5 = max(0.0, forecast * (1.0 - 1.4 * spread))
            q75 = forecast * (1.0 + 0.6 * spread)
            q95 = forecast * (1.0 + 1.4 * spread)
            rows.append(
                {
                    "date": current.isoformat(),
                    "actual": round(actual, 2),
                    "forecast": round(forecast, 2),
                    "q5": round(q5, 2),
                    "q25": round(q25, 2),
                    "q75": round(q75, 2),
                    "q95": round(q95, 2),
                }
            )
            current += timedelta(minutes=10)
        return rows

    async def fetch_yekdem_unit_cost(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        rows: list[dict[str, Any]] = []
        cursor = start.replace(day=1)
        end_month = end.replace(day=1)
        while cursor <= end_month:
            rng = self._rng("yekbed", cursor.strftime("%Y-%m"))
            rows.append({"date": cursor.isoformat(), "yekbed": round(2720.0 + float(rng.uniform(-90.0, 140.0)), 2)})
            cursor = (month_bounds(cursor)[1] + timedelta(days=1)).replace(day=1) if cursor.month != 12 else date(cursor.year + 1, 1, 1)
        return rows

    # ------------------------------------------------------------------ dams
    def _dam_day(self) -> date:
        return to_turkey_date(self.now)

    async def fetch_dams_active_fullness(self, basin_name: str | None = None, dam_name: str | None = None) -> list[dict[str, Any]]:
        day = self._dam_day()
        rows = []
        for basin, dam, fill, prev_fill, _, _, _ in _MOCK_DAMS:
            rng = self._rng("dam-fill", dam, day.isoformat())
            delta = rng.uniform(-1.5, 1.5)
            rows.append(
                {
                    "date": day.isoformat(),
                    "basinName": basin,
                    "damName": dam,
                    "activeFullness": round(min(100.0, max(0.0, fill + delta)), 2),
                    "prevYearFullness": prev_fill,
                }
            )
        return rows

    async def fetch_dams_water_energy_provision(self, basin_name: str | None = None, dam_name: str | None = None) -> list[dict[str, Any]]:
        day = self._dam_day()
        return [
            {"date": day.isoformat(), "basinName": basin, "damName": dam, "energyEquivalent": energy}
            for basin, dam, _, _, _, energy, _ in _MOCK_DAMS
        ]

    async def fetch_dams_flow_rate(self, basin_name: str | None = None, dam_name: str | None = None) -> list[dict[str, Any]]:
        day = self._dam_day()
        rows = []
        for basin, dam, _, _, inflow, _, _ in _MOCK_DAMS:
            rng = self._rng("dam-flow", dam, day.isoformat())
            rows.append(
                {
                    "date": day.isoformat(),
                    "basinName": basin,
                    "damName": dam,
                    "inflow": round(max(0.0, inflow * rng.uniform(0.9, 1.12)), 2),
                }
            )
        return rows

    # ----------------------------------------------------------- natural gas
    def _gas_price(self, day: date) -> tuple[float, float]:
        rng = self._rng("gas", day.isoformat())
        grf_try = round(18200.0 + float(rng.uniform(-180.0, 260.0)), 2)
        usd_grf = round(grf_try / self.usd_try, 2)
        return grf_try, usd_grf

    async def fetch_ng_daily_reference_price(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        day = start
        rows = []
        while day <= end:
            grf_try, grf_usd = self._gas_price(day)
            rows.append({"date": day.isoformat(), "grf": grf_try, "grfUsd": grf_usd})
            day += timedelta(days=1)
        return rows

    async def fetch_ng_spot_prices(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        day = start
        rows = []
        while day <= end:
            grf_try, grf_usd = self._gas_price(day)
            rows.append({"date": day.isoformat(), "price": grf_try, "priceUsd": grf_usd})
            day += timedelta(days=1)
        return rows

    async def fetch_ng_trade_volume(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        day = start
        rows = []
        while day <= end:
            rng = self._rng("gas-vol", day.isoformat())
            rows.append({"date": day.isoformat(), "tradeVolume": round(rng.uniform(8_500_000.0, 14_500_000.0), 0)})
            day += timedelta(days=1)
        return rows

    async def _gas_flow_rows(self, start: date, end: date, kind: str) -> list[dict[str, Any]]:
        points = ("GMS-1", "GMS-2", "Marmara") if kind == "entry" else ("TM-1", "TM-2", "Dağıtım")
        rows: list[dict[str, Any]] = []
        day = start
        while day <= end:
            rng = self._rng(f"gas-{kind}", day.isoformat())
            for point in points:
                rows.append({"date": day.isoformat(), "pointName": point, "amount": round(rng.uniform(26_000_000.0, 39_000_000.0), 0)})
            day += timedelta(days=1)
        return rows

    async def fetch_ng_entry_amount(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        return await self._gas_flow_rows(start, end, "entry")

    async def fetch_ng_exit_amount(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        return await self._gas_flow_rows(start, end, "exit")

    async def fetch_ng_stock_amount(self, start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        facilities = ("Silivri", "Tuz Gölü")
        rows: list[dict[str, Any]] = []
        day = start
        while day <= end:
            rng = self._rng("gas-stock", day.isoformat())
            for facility in facilities:
                rows.append({"date": day.isoformat(), "storageFacility": facility, "amount": round(rng.uniform(2_300_000_000.0, 2_900_000_000.0), 0)})
            day += timedelta(days=1)
        return rows


class MockTcmbSource:
    """Deterministic TCMB EVDS exchange-rate source (rows shaped like EVDS JSON items)."""

    is_configured = True

    def __init__(self, *, seed: int = 20260701, usd_try: float = 43.8, eur_try: float = 51.2) -> None:
        self.seed = seed
        self.usd_try = usd_try
        self.eur_try = eur_try

    async def fetch_exchange_rates(self, start_date: Any, end_date: Any) -> list[Any]:
        """Return EVDS-shaped items round-tripped through the real payload parser."""
        from app.etl.tcmb_client import ExchangeRatePoint, parse_evds_payload

        start = to_turkey_date(start_date)
        end = to_turkey_date(end_date)
        if end < start:
            end = start
        rows: list[dict[str, Any]] = []
        day = start
        while day <= end:
            rng = random.Random(f"{self.seed}:fx:{day.isoformat()}")
            usd = round(self.usd_try + rng.uniform(-0.25, 0.25), 4)
            eur = round(self.eur_try + rng.uniform(-0.30, 0.30), 4)
            rows.append({"Tarih": day.strftime("%d-%m-%Y"), "TP_DK_USD_A": usd, "TP_DK_EUR_A": eur})
            day += timedelta(days=1)
        points: list[ExchangeRatePoint] = parse_evds_payload({"items": rows})
        return points


class MockEntsoeSource:
    """Deterministic ENTSO-E spot price / cross-border flow source."""

    is_configured = True

    def __init__(self, *, seed: int = 20260701) -> None:
        self.seed = seed

    @staticmethod
    def _days(start_date: Any, end_date: Any) -> tuple[date, date]:
        start = to_turkey_date(start_date)
        end = to_turkey_date(end_date)
        if end < start:
            end = start
        return start, end

    async def fetch_day_ahead_prices(self, country_codes: Sequence[str], start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        base_prices = {"GR": 96.0, "BG": 93.0, "DE-LU": 84.0, "TR": 90.0}
        rows: list[dict[str, Any]] = []
        for country in country_codes:
            base = base_prices.get(country, 90.0)
            day = start
            while day <= end:
                for hour in range(24):
                    ts_utc = datetime(day.year, day.month, day.day, hour, tzinfo=UTC)
                    rng = random.Random(f"{self.seed}:entsoe:{country}:{ts_utc.isoformat()}")
                    shape = 1.12 if hour in (6, 7, 8, 17, 18, 19) else 0.88 if hour in (1, 2, 3, 4) else 1.0
                    if country == "DE-LU" and 9 <= hour <= 14:
                        shape *= 0.9
                    price = round(base * shape * rng.uniform(0.93, 1.07), 2)
                    rows.append({"country_code": country, "timestamp_utc": ts_utc, "price_eur_mwh": price})
                day += timedelta(days=1)
        return rows

    async def fetch_cross_border_flows(self, country_codes: Sequence[str], start_date: Any, end_date: Any) -> list[dict[str, Any]]:
        start, end = self._days(start_date, end_date)
        base_flows = {"GR": 140.0, "BG": -70.0}
        rows: list[dict[str, Any]] = []
        for country in country_codes:
            base = base_flows.get(country, 0.0)
            day = start
            while day <= end:
                for hour in range(24):
                    ts_utc = datetime(day.year, day.month, day.day, hour, tzinfo=UTC)
                    rng = random.Random(f"{self.seed}:flow:{country}:{ts_utc.isoformat()}")
                    flow = round(base + 60.0 * __import__("math").sin(2 * __import__("math").pi * hour / 24.0) + rng.uniform(-35.0, 35.0), 2)
                    rows.append({"country_code": country, "timestamp_utc": ts_utc, "flow_mw": flow})
                day += timedelta(days=1)
        return rows

