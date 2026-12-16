# Enerji Radar TR

Türkiye enerji piyasası için **bağımsız** analiz platformu: Python/FastAPI backend (EPİAŞ/EPDK/TCMB/ENTSO-E/hava ETL'i, REST API, Firebase Auth, FCM alarm motoru, ML/PVGIS/portföy) + Flutter Android uygulaması (5 sekme, harita, grafikler, çevrimdışı demo paketi).

> **Feragatname:** Bu uygulama EPDK, EPİAŞ, TEİAŞ, TCMB veya hiçbir kamu kurumuyla resmi bağlantılı değildir; kamuya açık kaynaklardan derlenen verileri sunan bağımsız bir analiz platformudur. Veriler bilgilendirme amaçlıdır, yatırım tavsiyesi değildir.

📱 **APK indir (v1.0.0, demo/çevrimdışı derleme):** [`releases/enerji-radar-tr-v1.0.0.apk`](releases/enerji-radar-tr-v1.0.0.apk) · SHA-256: [`releases/enerji-radar-tr-v1.0.0.apk.sha256`](releases/enerji-radar-tr-v1.0.0.apk.sha256)
🌐 **Gizlilik politikası:** https://jenjenrosso.github.io/turkiye-enerji-gunlugu/privacy.html

## Durum

| Faz | Kapsam | Durum |
| :--- | :--- | :---: |
| **Faz 0** | Monorepo, PostgreSQL şeması, Alembic, 81 il / 973 ilçe seed, Docker ($0 ARM uyumlu), sağlık uçları, CI | ✅ |
| **Faz 1** | EPİAŞ v2 istemcisi (CAS TGT + Redis + rate-limit), EPDK importer, TCMB EVDS, ENTSO-E, KF/EAK/Piyasa Yön Sinyali, APScheduler, R2 snapshot, `--mock` ETL | ✅ |
| **Faz 2** | Hava sağlayıcıları: `open_meteo_free` (reklamsız), `met_norway`, `open_data_grib` (ECMWF Open Data GRIB2 + eccodes + bilinear interpolasyon), lisans guard'ı, 6 saatlik/istek üzerine senkron | ✅ |
| **Faz 3** | REST API (`/api/v1`), Firebase Auth, FCM push + alarm motoru (cooldown + dedupe), favoriler, IP rate limit, hata zarfı, Redis cache | ✅ |
| **Faz 4–5** | Flutter uygulaması: Panel, Santraller, Rüzgar haritası + RİTM, Makro (gaz/baraj/tarife/Avrupa/portföy), Profil (favori/alarm/giriş/yasal), grafikler, karanlık mod, çevrimdışı demo paketi, AdMob soyutlaması, FCM | ✅ |
| **Faz 6** | $0/ay deploy rehberi, Google Play bireysel yayın paketi (TR/EN metinler, Data Safety, 12 testçi planı, review notes, gizlilik HTML), GitHub Actions Android CI + APK | ✅ |
| **Faz 7 (v2.0)** | LightGBM rüzgar güç eğrisi modeli (regresyon + 0.10/0.90 nicelem + konformal kalibrasyon, walk-forward doğrulama), PVGIS istemcisi + `/solar/yield`, portföy simülatörü + `/portfolio/simulate`, mobil arayüz entegrasyonu | ✅ |

## Monorepo Yapısı

```text
enerji-radar-tr/
├── backend/
│   ├── app/
│   │   ├── api/v1/          # dashboard, markets, plants, organizations, wind(+weather), macro, meta, me, solar(+portfolio)
│   │   ├── core/            # config, database, redis, errors, security (Firebase token), rate_limit
│   │   ├── models/          # SQLAlchemy 2.0 ORM (20 tablo)
│   │   ├── schemas/         # Pydantic v2 DTO'lar (api.py, health.py...)
│   │   ├── services/        # snapshot, alert_engine, fcm, cache, portfolio
│   │   ├── etl/             # epias_client, tcmb_client, entsoe_client, epdk_importer, pvgis_client, jobs, weather/*
│   │   ├── ml/              # dataset.py, wind_model.py (LightGBM)
│   │   └── main.py
│   ├── alembic/versions/    # 0001_initial_schema, 0002_phase1_etl, 0003_alerts_and_push
│   ├── scripts/             # build_seed_from_sources.py, export_demo_assets.py
│   ├── data/seed/           # provinces.json, districts.json, EPDK örnekleri
│   ├── tests/               # test_health, seed, migrations, analytics, etl, weather, alerts, api, ml
│   ├── Dockerfile · docker-compose.yml · Caddyfile · .env.example · requirements*.txt
├── mobile/                  # Flutter uygulaması (Android) + testler + demo assets
├── docs/                    # API, ETL, veri kaynakları, deploy, privacy.html, google_play/*
└── releases/                # CI tarafından üretilen APK + sha256
```

## Hızlı Başlangıç — Backend

Gereksinimler: Python 3.12+ (3.13 ile test edildi).

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

python -m ruff check app tests scripts alembic
pytest                                 # SQLite + fakeredis; harici servis gerekmez (143+ test)

# Seed doğrulama (DB'siz) ve PostgreSQL DDL (çevrimdışı)
python -m app.etl.seed_locations --dry-run
python -m alembic upgrade head --sql > schema.sql
```

Yerel SQLite ile uçtan uca mock ETL + API:

```powershell
$env:DATABASE_URL="sqlite+aiosqlite:///./demo.db"
python -m alembic upgrade head
python -m app.etl.seed_locations
python -m app.etl.jobs --mock --task all --days 1
uvicorn app.main:app --reload --port 8000      # http://127.0.0.1:8000/docs
```

### Docker Compose ($0 hedefi — Oracle Cloud Always Free ARM dahil)

```bash
cd backend
cp .env.example .env       # POSTGRES_PASSWORD, DOMAIN, ACME_EMAIL, API anahtarları, Firebase...
docker compose up -d --build
curl -k https://localhost/health/ready
```

Servisler: `db` (PostgreSQL 16, dışarıya kapalı) · `redis` (7, AOF+LRU, dışarıya kapalı) · `migrate` (`alembic upgrade head` + seed) · `api` (FastAPI + APScheduler) · `caddy` (otomatik HTTPS + güvenlik başlıkları). Üretim yerleşimi, Cloudflare, Firebase ve yedekleme: [`docs/deploy_zero_cost.md`](docs/deploy_zero_cost.md).

## API Özeti (Faz 3 & 7)

Ayrıntılı sözleşmeler: [`docs/api_faz3.md`](docs/api_faz3.md) · Swagger `/docs` · OpenAPI `/openapi.json`.

- **Anonim**: `/api/v1/dashboard/summary`, `/markets/prices`, `/markets/generation?data_type=realtime|uevm`, `/plants`, `/plants/leaderboard`, `/plants/{id}`, `/organizations/leaderboard`, `/wind/ritm`, `/weather/provinces`, `/weather/locations/{province|district}/{id}`, `/solar/yield/{province|district}/{id}`, `/gas/summary`, `/dams/summary`, `/tariffs`, `/europe/comparison`, `/meta/legal`, `POST /portfolio/simulate`.
- **Firebase ID token**: `POST /auth/sync`, `GET/POST /me/favorites`, `DELETE /me/favorites/{type}/{id}`, `GET/POST/PATCH/DELETE /me/alerts`.
- Hata zarfı: `{"error": {"code", "message", "details"}}` · IP rate limit: `240/minute` (429 + `Retry-After: 60`).
- Alarm türleri: `ptf_tomorrow_published`, `ptf_threshold`, `smf_threshold`, `plant_pms_outage`, `wind_threshold`; 6 saat cooldown + `(alert_id, dedupe_key)` tekilliği.

## Veri Kaynakları ve Lisans Kuralları

- **EPİAŞ Şeffaflık Platformu** (piyasa, üretim, tüketim, RİTM, santral, PMS, gaz, baraj) — kaynak gösterimi; uygulama EPİAŞ'e asla doğrudan istek atmaz, tüm trafik backend üzerinden gider.
- **EPDK** (lisans, işletmedeki güç MWe, perakende tarifeler).
- **TCMB EVDS** (USD/TRY, EUR/TRY), **ENTSO-E** (GR/BG/DE-LU fiyatları, TR→GR/BG akışları).
- **Hava**: `open_data_grib` = ECMWF Open Data (CC BY 4.0, GRIB2 100u/100v + eccodes + bilinear interpolasyon); `met_norway` = MET Norway Locationforecast (CC BY 4.0); `open_meteo_free` = Open-Meteo (CC BY 4.0, ticari kullanıma uygun değil).
- **Lisans guard'ı**: `ADS_ENABLED=true` + `WEATHER_PROVIDER=open_meteo_free` yasaktır (uygulama açılışta reddeder; fallback `met_norway`). MGM verisi hiçbir koşulda kullanılmaz.
- **GES**: EU JRC PVGIS v5.2 (CC BY 4.0) — istek üzerine, 24 saat cache; API anahtarı gerekmez.
- **Seed**: TurkiyeAPI + open-admin-data CC BY 4.0 (`docs/veri_kaynaklari_seed.md`).
- **Harita**: © OpenStreetMap katkıcıları (uygulamada atıf gösterilir).

### Metodoloji / Etiket kuralları
- **Kapasite faktörü** paydası EPDK **işletmedeki güç (`operational_mw`)**, sonuç %0–105 aralığına sıkıştırılır; EAK kullanımı paydası emre amade kapasite (`aic_mw`).
- **Gerçek Zamanlı Üretim** lisanslı SCADA (~1–2 saat gecikmeli, lisanssız hariç) ile **UEVM** (kesinleşmiş aylık, lisanssız dahil) arayüzde açıkça ayrı etiketlenir.
- **Piyasa Yön Sinyali** olasılıksal göstergedir; resmi SMF/sistem yönü değildir.

## Veritabanı Şeması (20 tablo)

Coğrafya: `provinces`, `districts` · Santraller: `power_plants`, `plant_outages_pms` · Piyasa: `hourly_market_prices`, `hourly_generation_by_source`, `hourly_consumption`, `hourly_plant_generation` · Meteoroloji: `wind_ritm_forecast`, `weather_forecasts` · Makro: `natural_gas_daily`, `dam_hydro_stats`, `epdk_tariffs`, `entsoe_spot_prices`, `exchange_rates_daily`, `yekdem_unit_costs` · Kullanıcı: `users`, `user_favorites`, `user_alerts`, `alert_logs`.

Migrasyonlar: `0001_initial_schema` → `0002_phase1_etl` (`power_plants.uevcb_id`, `yekdem_unit_costs`) → `0003_alerts_and_push` (`user_alerts.target_type`, `alert_logs`).

## Mobil Uygulama (Flutter)

Kaynak: [`mobile/`](mobile/) · ayrıntılar: [`mobile/README.md`](mobile/README.md).

```powershell
cd mobile
flutter pub get
flutter analyze           # 0 sorun
flutter test              # 9 test (repository + widget + demo akışları)
flutter build apk --release
# Canlı API ile derleme:
flutter build apk --release --dart-define=API_BASE_URL=https://api.enerjiradar.example
```

- **5 sekme**: Panel · Santraller (+ Şirketler) · Rüzgar (OSM haritası + RİTM) · Makro (Gaz/Baraj/Tarife/Avrupa/Portföy) · Profil (hesap, push, favoriler, alarmlar, yasal).
- **Çevrimdışı demo**: `API_BASE_URL` boşken (varsayılan) `assets/demo/` paketi kullanılır; üstte **DEMO VERİSİ** rozeti ve uyarı bulunur. Paket `backend/scripts/export_demo_assets.py` ile mock ETL'den üretilir (232 dosya, ~2 MB). Ağ hatasında uygulama otomatik demo moduna düşer.
- **Anonim kullanım**: Favoriler ve alarmlar cihazda (SharedPreferences) saklanır; Google girişi isteğe bağlıdır ve Firebase yapılandırılmadıysa uygulama çökmeden açıklayıcı mesaj gösterir.
- **Grafikler**: fl_chart (zaman serisi, bar, üretim karma çubuğu) · **Harita**: flutter_map + OpenStreetMap.
- **Android**: `applicationId tr.enerjiradar.enerji_radar`, minSdk 24, yalnızca `INTERNET` + `POST_NOTIFICATIONS`, cleartext kapalı, özel uygulama ikonu, release imzalama `android/key.properties` (yoksa debug anahtarıyla imzalanır).
- **APK**: GitHub Actions [`android-ci.yml`](.github/workflows/android-ci.yml) analyze + test + APK/AAB derler ve `releases/enerji-radar-tr-v1.0.0.apk` dosyasını repoya işler. Varsayılan APK **demo/çevrimdışı** derlemedir. Canlı sürüm için Actions → **Android CI & Release APK** → **Run workflow** ekranında `api_base_url` alanına HTTPS API adresinizi yazın; çıktı `releases/enerji-radar-tr-v1.0.0-live.apk` olur (ayrıntı: [`docs/canli_apk_rehberi.md`](docs/canli_apk_rehberi.md)).

## Testler

| Paket | Kapsam |
| :--- | :--- |
| Backend (`pytest`) | **143+ test**: sağlık, seed, migrasyonlar (upgrade/downgrade/PostgreSQL offline DDL), analitik, EPİAŞ/TCMB/ENTSO-E/EPDK/R2/snapshot/tam mock ETL + idempotentlik, hava sağlayıcıları & lisans guard'ı, Firebase token doğrulama, alarm motoru, tüm REST uçları (favori/alarm sahipliği, rate limit 429, hata zarfı, OpenAPI), ML veri seti + LightGBM + walk-forward, PVGIS parse/istemci, portföy simülatörü |
| Mobil (`flutter test`) | **9 test**: TR biçimlendirme, demo paketi sözleşmeleri, favori çözümleme, portföy matematiği, grafik çizimi, Panel→Santraller→Detay akışı, Makro gaz + portföy, Profil yerel alarm oluşturma/kapatma |

## Dokümantasyon

- [`docs/canli_apk_rehberi.md`](docs/canli_apk_rehberi.md) — canlı veriyle APK derleme (GitHub Actions ekranından `API_BASE_URL` girme) adım adım rehberi
- [`docs/api_faz3.md`](docs/api_faz3.md) — REST API sözleşmeleri
- [`docs/etl_faz1.md`](docs/etl_faz1.md) — ETL, mock modu, zamanlayıcı, analitik
- [`docs/veri_kaynaklari_seed.md`](docs/veri_kaynaklari_seed.md) — coğrafi seed kaynakları ve lisanslar
- [`docs/deploy_zero_cost.md`](docs/deploy_zero_cost.md) — $0/ay üretim kurulumu (Oracle Always Free + Cloudflare + Firebase)
- [`docs/privacy.html`](docs/privacy.html) — yayınlanan gizlilik politikası
- [`docs/google_play/`](docs/google_play/) — mağaza metinleri (TR/EN), Data Safety, 12 testçi planı, inceleme notları, yayın kontrol listesi
- [`mobile/README.md`](mobile/README.md) — Flutter mimarisi, derleme değişkenleri, imzalama, Firebase

## Güvenlik Notları

- `.env`, `key.properties`, `*.jks`, `google-services.json` ve servis hesabı JSON'ları `.gitignore` kapsamındadır.
- Konteynerler root olmayan kullanıcı (`appuser`, UID 10001) ile çalışır; PostgreSQL ve Redis host portu yayınlamaz; Caddy HSTS/X-Frame-Options/CSP-benzeri güvenlik başlıkları ekler.
- Mobil uygulama yalnızca HTTPS kullanır (`usesCleartextTraffic=false`), gereksiz izin istemez, reklam kimliği toplamaz.
- Rate limit, kimlik doğrulama hatalarında tek tip zarf ve maskelenmiş readiness çıktıları uygulanır.
