#!/usr/bin/env python3
"""Build the committed 81-province / 973-district seed files from open data sources.

Sources
-------
* Provinces, regions, official district ids/names: https://turkiyeapi.dev/api/v1/provinces
  (open-source project: https://github.com/ubeydeozdmr/turkey-api)
* District coordinates: https://github.com/open-admin-data/turkey-administrative-divisions
  (``data/all-district.json``)

Usage
-----
    python scripts/build_seed_from_sources.py \
        --turkiye-api https://turkiyeapi.dev/api/v1/provinces \
        --open-admin https://raw.githubusercontent.com/open-admin-data/turkey-administrative-divisions/master/data/all-district.json \
        --out-dir data/seed

Both arguments also accept a local file path, which is handy for offline rebuilds.
The generated files (``provinces.json`` / ``districts.json``) are committed to the
repository, so running this script is only needed when refreshing the reference data.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
import urllib.request
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

EXPECTED_PROVINCE_COUNT = 81
EXPECTED_DISTRICT_COUNT = 973

# Turkey bounding box (WGS84) used as a sanity guard for every coordinate.
LAT_MIN, LAT_MAX = 35.5, 42.5
LON_MIN, LON_MAX = 25.5, 45.5

SOURCE_TURKIYE_API = "https://turkiyeapi.dev/api/v1/provinces"
SOURCE_OPEN_ADMIN = (
    "https://raw.githubusercontent.com/open-admin-data/"
    "turkey-administrative-divisions/master/data/all-district.json"
)

# Districts that are prioritised for energy-focused weather refreshes and
# plant-oriented analytics. Selection rationale: major wind farms / high wind
# resource zones, large solar farms (e.g. Karapınar YEKA), major hydro dams and
# reservoirs, geothermal fields, large thermal plants and refinery/port zones.
PRIORITY_DISTRICTS: dict[str, tuple[str, ...]] = {
    "Adana": ("Ceyhan", "Yumurtalık", "Tufanbeyli"),
    "Adıyaman": ("Kahta", "Gölbaşı"),
    "Afyonkarahisar": ("Merkez", "Sinanpaşa", "Sandıklı"),
    "Ağrı": ("Doğubayazıt", "Patnos"),
    "Aksaray": ("Merkez", "Eskil"),
    "Amasya": ("Merzifon",),
    "Ankara": ("Polatlı", "Ayaş", "Beypazarı", "Nallıhan"),
    "Antalya": ("Elmalı", "Korkuteli", "Kumluca", "Kaş", "Manavgat"),
    "Artvin": ("Yusufeli", "Borçka", "Şavşat"),
    "Aydın": ("Çine", "Söke", "Didim", "Germencik"),
    "Balıkesir": ("Bandırma", "Erdek", "Gönen", "Manyas", "Bigadiç", "Sındırgı"),
    "Bilecik": ("Bozüyük",),
    "Bingöl": ("Genç",),
    "Bitlis": ("Tatvan",),
    "Bolu": ("Gerede", "Göynük"),
    "Burdur": ("Merkez", "Bucak"),
    "Bursa": ("Mudanya", "Gemlik", "Orhaneli", "Keles"),
    "Çanakkale": ("Merkez", "Ezine", "Ayvacık", "Biga", "Çan", "Gelibolu", "Bozcaada"),
    "Çankırı": ("Çerkeş", "Ilgaz"),
    "Çorum": ("Osmancık", "Sungurlu"),
    "Denizli": ("Sarayköy", "Merkezefendi", "Pamukkale", "Çivril", "Çal", "Bekilli"),
    "Diyarbakır": ("Bismil", "Ergani", "Dicle", "Silvan"),
    "Edirne": ("Merkez", "Keşan"),
    "Elazığ": ("Keban", "Sivrice", "Maden", "Palu"),
    "Erzincan": ("Merkez", "Tercan", "İliç"),
    "Erzurum": ("Aşkale", "Pasinler", "Horasan", "Tortum", "İspir", "Karayazı"),
    "Eskişehir": ("Seyitgazi", "Mihalıççık", "Sivrihisar"),
    "Gaziantep": ("Nizip", "İslahiye"),
    "Giresun": ("Şebinkarahisar", "Dereli", "Espiye"),
    "Gümüşhane": ("Kelkit", "Şiran"),
    "Hatay": ("İskenderun", "Dörtyol", "Erzin", "Payas"),
    "Isparta": ("Merkez", "Yalvaç", "Gelendost"),
    "Mersin": ("Silifke", "Mut", "Gülnar", "Erdemli"),
    "İstanbul": ("Silivri", "Çatalca", "Arnavutköy"),
    "İzmir": ("Çeşme", "Karaburun", "Aliağa", "Bergama", "Dikili", "Urla", "Seferihisar"),
    "Karaman": ("Merkez", "Ayrancı"),
    "Kars": ("Merkez", "Sarıkamış", "Kağızman"),
    "Kastamonu": ("Merkez", "Taşköprü", "Tosya", "Cide"),
    "Kayseri": ("Develi", "Tomarza", "Yahyalı", "Bünyan"),
    "Kırklareli": ("Merkez", "Lüleburgaz", "Vize", "Demirköy"),
    "Kırşehir": ("Merkez", "Mucur"),
    "Kocaeli": ("Gebze", "Dilovası", "Körfez"),
    "Konya": ("Karapınar", "Ereğli", "Karatay", "Selçuklu", "Meram", "Cihanbeyli", "Kulu"),
    "Kütahya": ("Merkez", "Tavşanlı", "Simav", "Emet"),
    "Malatya": ("Akçadağ", "Darende", "Hekimhan"),
    "Manisa": ("Akhisar", "Soma", "Kırkağaç", "Salihli", "Alaşehir", "Demirci"),
    "Kahramanmaraş": ("Afşin", "Elbistan", "Ekinözü", "Göksun"),
    "Mardin": ("Kızıltepe", "Mazıdağı"),
    "Muğla": ("Datça", "Bodrum", "Milas", "Yatağan", "Kavaklıdere"),
    "Muş": ("Malazgirt", "Bulanık"),
    "Nevşehir": ("Acıgöl", "Kozaklı"),
    "Niğde": ("Bor", "Altunhisar"),
    "Ordu": ("Akkuş", "Korgan", "Kumru", "Fatsa"),
    "Osmaniye": ("Merkez", "Kadirli"),
    "Rize": ("Çamlıhemşin", "İkizdere"),
    "Sakarya": ("Akyazı", "Hendek", "Karasu"),
    "Samsun": ("Bafra", "Çarşamba", "Terme"),
    "Siirt": ("Merkez", "Pervari"),
    "Sinop": ("Merkez", "Boyabat"),
    "Sivas": ("Yıldızeli", "Şarkışla", "Kangal", "Divriği", "İmranlı"),
    "Şanlıurfa": ("Bozova", "Hilvan", "Birecik", "Suruç"),
    "Şırnak": ("Cizre", "Silopi", "Güçlükonak"),
    "Tekirdağ": ("Şarköy", "Malkara", "Saray", "Marmaraereğlisi", "Süleymanpaşa"),
    "Tokat": ("Zile", "Erbaa", "Reşadiye"),
    "Trabzon": ("Of", "Akçaabat"),
    "Tunceli": ("Pertek", "Mazgirt", "Ovacık"),
    "Uşak": ("Banaz", "Sivaslı"),
    "Van": ("Erciş", "Muradiye"),
    "Yozgat": ("Sorgun", "Boğazlıyan"),
    "Zonguldak": ("Merkez", "Ereğli", "Kilimli"),
    "Karabük": ("Yenice",),
    "Bartın": ("Amasra",),
    "Iğdır": ("Tuzluca",),
    "Düzce": ("Akçakoca",),
    "Batman": ("Merkez", "Kozluk"),
}


# The upstream turkiyeapi.dev feed mislabels two provinces:
#   * Çankırı is tagged "Marmara" (it lies in İç Anadolu, with northern
#     districts transitioning into Karadeniz).
#   * Hakkari is tagged "Güneydoğu Anadolu" (it belongs to Doğu Anadolu).
# Both are corrected here so the 7-region distribution matches the official
# geographical regions (8 + 14 + 8 + 9 + 18 + 11 + 13 = 81).
REGION_CORRECTIONS: dict[str, str] = {
    "Çankırı": "İç Anadolu",
    "Hakkari": "Doğu Anadolu",
}

EXPECTED_REGION_COUNTS: dict[str, int] = {
    "Akdeniz": 8,
    "Doğu Anadolu": 14,
    "Ege": 8,
    "Güneydoğu Anadolu": 9,
    "Karadeniz": 18,
    "Marmara": 11,
    "İç Anadolu": 13,
}


def normalize(value: str) -> str:
    """Turkish-aware, diacritic-insensitive key for matching district names."""
    text = unicodedata.normalize("NFKD", value)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("İ", "i").replace("I", "i").lower()
    text = (
        text.replace("ı", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ş", "s")
        .replace("ö", "o")
        .replace("ç", "c")
        .replace("â", "a")
        .replace("î", "i")
        .replace("û", "u")
    )
    return re.sub(r"[^a-z0-9]", "", text)


def load_json(source: str) -> Any:
    if re.match(r"^https?://", source):
        request = urllib.request.Request(source, headers={"User-Agent": "enerji-radar-tr-seed-builder/1.0"})
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - explicit allow-list of URLs in CLI
            return json.loads(response.read().decode("utf-8"))
    return json.loads(Path(source).read_text(encoding="utf-8"))


def build(turkiye_api_data: dict[str, Any], open_admin_data: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    provinces_raw: list[dict[str, Any]] = turkiye_api_data["data"]
    if len(provinces_raw) != EXPECTED_PROVINCE_COUNT:
        raise ValueError(f"Expected {EXPECTED_PROVINCE_COUNT} provinces, source returned {len(provinces_raw)}")

    # Index open-admin districts by (normalized province, normalized district).
    open_admin_index: dict[tuple[str, str], dict[str, Any]] = {}
    for item in open_admin_data:
        province_key = normalize(item["parent"]["name"]["local"])
        district_key = normalize(item["name"]["local"])
        key = (province_key, district_key)
        if key in open_admin_index:
            raise ValueError(f"Duplicate district key in coordinate source: {key}")
        open_admin_index[key] = item

    provinces: list[dict[str, Any]] = []
    districts: list[dict[str, Any]] = []
    used_open_admin_keys: set[tuple[str, str]] = set()
    seen_district_ids: set[int] = set()
    unmatched_priority: list[str] = []
    matched_priority: set[tuple[int, str]] = set()

    for province_raw in sorted(provinces_raw, key=lambda p: int(p["id"])):
        province_id = int(province_raw["id"])
        province_name = str(province_raw["name"]).strip()
        coordinates = province_raw["coordinates"]
        lat = round(float(coordinates["latitude"]), 6)
        lon = round(float(coordinates["longitude"]), 6)
        region = REGION_CORRECTIONS.get(province_name, str(province_raw["region"]["tr"]).strip())

        provinces.append(
            {
                "id": province_id,
                "plate_code": province_id,
                "name": province_name,
                "region": region,
                "lat": lat,
                "lon": lon,
                "installed_wind_mw": 0.0,
                "installed_solar_mw": 0.0,
            }
        )

        priority_names = {normalize(name): name for name in PRIORITY_DISTRICTS.get(province_name, ())}
        seen_priority_for_province: set[str] = set()

        for district_raw in sorted(province_raw["districts"], key=lambda d: int(d["id"])):
            district_id = int(district_raw["id"])
            if district_id in seen_district_ids:
                raise ValueError(f"Duplicate district id {district_id} ({district_raw['name']})")
            seen_district_ids.add(district_id)
            district_name = str(district_raw["name"]).strip()
            district_key = normalize(district_name)

            # turkiyeapi.dev names central districts "Merkez"; open-admin-data
            # names them after the province (e.g. "Adıyaman"). Try both keys.
            candidate_keys = [(normalize(province_name), district_key)]
            if district_key == "merkez":
                candidate_keys.append((normalize(province_name), normalize(province_name)))

            coordinate_item = None
            for candidate_key in candidate_keys:
                if candidate_key in open_admin_index and candidate_key not in used_open_admin_keys:
                    coordinate_item = open_admin_index[candidate_key]
                    used_open_admin_keys.add(candidate_key)
                    break
            if coordinate_item is None:
                raise ValueError(f"No coordinates found for {province_name} / {district_name}")

            geo = coordinate_item["geo"]
            d_lat = round(float(geo["lat"]), 6)
            d_lon = round(float(geo["lon"]), 6)

            is_priority = district_key in priority_names
            if is_priority:
                seen_priority_for_province.add(district_key)
                matched_priority.add((province_id, district_name))

            districts.append(
                {
                    "id": district_id,
                    "province_id": province_id,
                    "name": district_name,
                    "lat": d_lat,
                    "lon": d_lon,
                    "is_priority_energy_zone": bool(is_priority),
                }
            )

        for key, original_name in priority_names.items():
            if key not in seen_priority_for_province:
                unmatched_priority.append(f"{province_name} / {original_name}")

    # ---- Validation guards -------------------------------------------------
    if len(districts) != EXPECTED_DISTRICT_COUNT:
        raise ValueError(f"Expected {EXPECTED_DISTRICT_COUNT} districts, got {len(districts)}")
    if unmatched_priority:
        raise ValueError("Priority district names not present in seed: " + ", ".join(unmatched_priority))
    if len({p["name"] for p in provinces}) != EXPECTED_PROVINCE_COUNT:
        raise ValueError("Province names are not unique")
    if sorted(p["plate_code"] for p in provinces) != list(range(1, EXPECTED_PROVINCE_COUNT + 1)):
        raise ValueError("Plate codes must be exactly 1..81")
    for p in provinces:
        _assert_coordinates(p["lat"], p["lon"], f"province {p['name']}")
    for d in districts:
        _assert_coordinates(d["lat"], d["lon"], f"district {d['province_id']}/{d['name']}")

    regions = Counter(p["region"] for p in provinces)
    if dict(regions) != EXPECTED_REGION_COUNTS:
        raise ValueError(f"Unexpected region distribution: {dict(regions)}")
    priority_count = sum(1 for d in districts if d["is_priority_energy_zone"])
    retrieved_at = date.today().isoformat()

    provinces_doc = {
        "metadata": {
            "title": "Türkiye 81 il referans verisi",
            "source": "TurkiyeAPI (ucretsiz acik API) - https://turkiyeapi.dev/api/v1/provinces",
            "source_url": SOURCE_TURKIYE_API,
            "attribution": "Province reference data: TurkiyeAPI (https://turkiyeapi.dev)",
            "retrieved_at": retrieved_at,
            "coordinate_reference_system": "WGS84 (EPSG:4326)",
            "record_count": len(provinces),
            "region_corrections_applied": REGION_CORRECTIONS,
            "notes": (
                "installed_wind_mw ve installed_solar_mw alanlari EPDK/EPIAS ETL "
                "isleri tarafindan guncellenene kadar 0.0 baslangic degeridir; "
                "seed komutu mevcut kurulu guc degerlerinin uzerine yazmaz. "
                "Cankiri (Ic Anadolu) ve Hakkari (Dogu Anadolu) bolgeleri kaynak "
                "hatasi nedeniyle duzeltilmistir."
            ),
        },
        "provinces": provinces,
    }
    districts_doc = {
        "metadata": {
            "title": "Türkiye 973 ilçe referans verisi",
            "source": (
                "Il/ilce adlari ve id'leri: turkiyeapi.dev; ilce koordinatlari: "
                "open-admin-data/turkey-administrative-divisions (data/all-district.json)"
            ),
            "source_urls": [SOURCE_TURKIYE_API, SOURCE_OPEN_ADMIN],
            "attribution": (
                "Il/ilce adlari ve id'leri: TurkiyeAPI (https://turkiyeapi.dev). "
                "Ilce koordinatlari: (c) 2026 jakkrapongt, open-admin-data/turkey-administrative-divisions "
                "(CC BY 4.0, https://github.com/open-admin-data/turkey-administrative-divisions). "
                "Degisiklikler: Merkez ilceleri il adiyla eslestirildi, is_priority_energy_zone eklendi."
            ),
            "licenses": {
                "district_coordinates": "CC BY 4.0 (open-admin-data/turkey-administrative-divisions)",
                "names_and_ids": "TurkiyeAPI public API",
            },
            "retrieved_at": retrieved_at,
            "coordinate_reference_system": "WGS84 (EPSG:4326)",
            "record_count": len(districts),
            "priority_energy_zone_count": priority_count,
            "notes": (
                "is_priority_energy_zone: ruzgar/GES/HES/jeotermal/termik acisindan "
                "enerji yogunlugu yuksek ilceler; 6 saatlik enerji odakli meteoroloji "
                "guncellemelerinde onceliklendirilir."
            ),
        },
        "districts": districts,
    }
    summary = {
        "provinces": len(provinces),
        "districts": len(districts),
        "priority_districts": priority_count,
        "regions": dict(sorted(regions.items())),
        "matched_priority_districts": len(matched_priority),
    }
    return provinces_doc, districts_doc, summary


def _assert_coordinates(lat: float, lon: float, label: str) -> None:
    if not (LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX):
        raise ValueError(f"Coordinate out of Turkey bounds for {label}: ({lat}, {lon})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--turkiye-api", default=SOURCE_TURKIYE_API, help="Path or URL of turkiyeapi.dev provinces JSON")
    parser.add_argument("--open-admin", default=SOURCE_OPEN_ADMIN, help="Path or URL of open-admin districts JSON")
    parser.add_argument("--out-dir", default="data/seed", help="Output directory for provinces.json / districts.json")
    args = parser.parse_args(argv)

    turkiye_api_data = load_json(args.turkiye_api)
    open_admin_data = load_json(args.open_admin)
    provinces_doc, districts_doc, summary = build(turkiye_api_data, open_admin_data)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "provinces.json").write_text(json.dumps(provinces_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "districts.json").write_text(json.dumps(districts_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(), "out_dir": str(out_dir.resolve()), **summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
