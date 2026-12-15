# Enerji Radar TR

Türkiye enerji piyasası için **bağımsız** analiz platformu — Python/FastAPI backend, ETL işçileri ve Flutter mobil uygulaması (Google Play, bireysel geliştirici hesabı, reklam destekli, $0/ay altyapı hedefli).

> **Feragatname:** Bu uygulama EPDK, EPİAŞ, TEİAŞ veya hiçbir kamu kurumuyla resmi bağlantılı değildir; kamuya açık kaynaklardan derlenen verileri sunan bağımsız bir analiz platformudur.

## Durum

| Faz | Kapsam | Durum |
| :--- | :--- | :---: |
| **Faz 0** | Monorepo, PostgreSQL şeması, Alembic, 81 il / 973 ilçe seed, Docker ($0 ARM uyumlu), sağlık endpoint'leri, testler | ✅ Tamamlandı |
| **Faz 1** | EPİAŞ v2 (CAS TGT + Redis + rate-limit), EPDK master/tarife importer, TCMB EVDS, ENTSO-E, KF/EAK/Piyasa Yön Sinyali motoru, APScheduler, R2 snapshot, `--mock` ETL | ✅ Tamamlandı |
| Faz 2 | 100m/120m rüzgar & GES `WeatherProvider` katmanı (ticari uyumlu) | ⏳ Sırada |
| Faz 3 | FastAPI REST API, Firebase Auth, FCM alarm motoru | ⏳ |
| Faz 4 | Flutter çekirdek + Kokpit + Santral/KF Radarı | ⏳ |
| Faz 5 | Flutter harita, makro ekranlar, AdMob, push | ⏳ |
| Faz 6 | $0 deploy + Google Play bireysel yayın paketi | ⏳ |
| Faz 7 (v2.0) | Biriken veriyle ML üretim tahmini | ⏳ |

## Monorepo Yapısı

```text
enerji-radar-tr/
├── backend/
│   ├── app/
│   │   ├── api/v1/            # health router (Faz 3'te dashboard, markets, plants... eklenir)
│   │   ├── core/              # config, database, redis, constants, errors
│   │   ├── models/            # SQLAlchemy 2.0 ORM modelleri (19 tablo)
│   │   ├── schemas/           # Pydantic v2 DTO'ları (health + seed)
│   │   ├── services/          # analytics.py (KF/EAK/sinyal), snapshot.py, r2_storage.py
│   │   ├── etl/               # epias_client, tcmb_client, entsoe_client, epdk_importer,
│   │   │                      # jobs (görevler + scheduler + CLI), mock_data, fuel_mapping, db_utils
│   │   └── main.py            # FastAPI app factory (app.main:app)
│   ├── alembic/               # 0001_initial_schema + 0002_phase1_etl
│   ├── data/seed/             # provinces.json (81), districts.json (973),
│   │                          # epdk_sample_plants.csv, epdk_tariffs_sample.json
│   ├── scripts/               # build_seed_from_sources.py (açık veriden seed üretimi)
│   ├── tests/                 # pytest: health, seed, migration, analytics, etl (77 test)
│   ├── Dockerfile             # multi-arch (amd64 + arm64) Python 3.12
│   ├── docker-compose.yml     # db + redis + migrate + api + caddy
│   ├── Caddyfile              # otomatik HTTPS reverse proxy
│   └── .env.example           # tüm ortam değişkenleri
├── mobile/                    # Flutter uygulaması (Faz 4'te başlar)
├── docs/                      # veri kaynakları, deploy, KVKK, Google Play yayın paketi
└── .github/workflows/         # backend-ci.yml
```

## Hızlı Başlangıç — Backend (lokal)

Gereksinimler: Python 3.12+ (3.13 ile de test edildi).

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

# Testler (harici PostgreSQL/Redis gerekmez: SQLite + fakeredis kullanılır)
pytest

# Seed dosyalarını doğrula (DB'siz)
python -m app.etl.seed_locations --dry-run
```

PostgreSQL + Redis ile çalıştırmak için `backend/.env.example` dosyasını `.env` olarak kopyalayıp `DATABASE_URL` / `REDIS_URL` değerlerini düzenleyin:

```powershell
alembic upgrade head                       # 19 tabloyu oluşturur (2 migrasyon)
python -m app.etl.seed_locations           # 81 il + 973 ilçe (idempotent)

# Kimlik bilgisi olmadan uçtan uca ETL denemesi (mock veri kaynakları)
python -m app.etl.jobs --mock               # dün + bugün tüm görevler + snapshot'lar

uvicorn app.main:app --reload --port 8000
# http://127.0.0.1:8000/docs
```

## Hızlı Başlangıç — Docker Compose (Oracle Cloud Always Free ARM dahil)

```bash
cd backend
cp .env.example .env       # POSTGRES_PASSWORD, DOMAIN, ACME_EMAIL ve API anahtarlarını düzenleyin
docker compose up -d --build
docker compose ps
```

Servisler:

| Servis | İmaj | Görev |
| :--- | :--- | :--- |
| `db` | `postgres:16-alpine` | PostgreSQL 16 — **dışarıya port açmaz**, yalnızca compose ağı |
| `redis` | `redis:7-alpine` | Redis 7 (AOF + LRU) — dışarıya kapalı |
| `migrate` | backend imajı | `alembic upgrade head && python -m app.etl.seed_locations` (tek seferlik) |
| `api` | backend imajı | FastAPI / Uvicorn (`:8000`, yalnızca iç ağ) |
| `caddy` | `caddy:2-alpine` | 80/443 reverse proxy + otomatik HTTPS (Let's Encrypt) + güvenlik başlıkları |

- `DOMAIN=localhost` (varsayılan) iken Caddy kendinden imzalı sertifika üretir: `curl -k https://localhost/health/ready`.
- Gerçek alan adında (`DOMAIN=api.ornek.com`) Caddy otomatik olarak Let's Encrypt sertifikası alır.
- Tüm imajlar `linux/arm64` ve `linux/amd64` destekler (Oracle Ampere A1 ARM VM uyumlu).
- `docker compose` çalıştırılırken `.env` yoksa geliştirme varsayılanları kullanılır; **üretimde mutlaka güçlü bir `POSTGRES_PASSWORD` ve gerçek `DOMAIN` ayarlayın.**

## Faz 1 — ETL, Mock Modu ve Zamanlayıcı

Ayrıntılı dokümantasyon: [`docs/etl_faz1.md`](docs/etl_faz1.md).

```powershell
cd backend
# Tüm mock ETL (dün + bugün; 22 mock santral, piyasa, üretim, RİTM, gaz, baraj, FX, ENTSO-E, EPDK örnekleri, snapshot)
python -m app.etl.jobs --mock

# Tek görev / tek gün
python -m app.etl.jobs --mock --date 2026-12-15 --task plant_generation
python -m app.etl.jobs --mock --task ritm
python -m app.etl.jobs --mock --task snapshots

# Canlı mod (.env: EPIAS_USERNAME/EPIAS_PASSWORD, TCMB_EVDS_API_KEY, ENTSOE_API_KEY)
python -m app.etl.jobs --task all
python -m app.etl.jobs --task dgp --date 2026-12-16
python -m app.etl.jobs --schedule            # APScheduler ile sürekli çalışma

# EPDK EPVYS Excel/CSV + tarife içe aktarma
python -m app.etl.epdk_importer --file data/seed/epdk_sample_plants.csv --report unmatched_report.csv
python -m app.etl.epdk_importer --tariffs-file data/seed/epdk_tariffs_sample.json
python -m app.etl.epdk_importer --sample --dry-run
```

| Bileşen | Özet |
| :--- | :--- |
| `epias_client.py` | CAS TGT (Redis cache + otomatik yenileme), 401/403 tek seferlik yeniden giriş, 429 exponential backoff + `Retry-After`, `TokenBucket` + `Semaphore` |
| `jobs.py` | 15 görev: `markets`, `dgp`, `generation`, `consumption`, `ritm`, `plants`, `plant_generation`, `pms`, `uevm`, `renewables`, `dams`, `gas`, `fx`, `entsoe`, `snapshots` |
| Zamanlayıcı | 10 dk RİTM · 15 dk PMS/DGP · saatlik piyasa/üretim/santral KF · günlük 14:15 ertesi gün PTF + gaz + baraj + FX + ENTSO-E + UEVM + YEKBED |
| `analytics.py` | KF (`üretim / operational_mw × 100`, %0–105 sınırı), EAK kullanım (`üretim / aic_mw × 100`), KGÜP sapması, Piyasa Yön Sinyali (olasılıksal; RİTM−KGÜP rüzgar + yük sapması − aktif PMS MW) |
| `tcmb_client.py` | EVDS `key` başlığı, `TP.DK.USD.A` / `TP.DK.EUR.A`; PTF USD/EUR dönüşümü Türkiye yerel günü + carry-forward |
| `entsoe_client.py` | GR/BG/DE-LU A44 fiyatları + TR→GR/BG A11 fiziksel akışları; API anahtarı yoksa atlanır |
| `epdk_importer.py` | EIC → fuzzy isim + kaynak türü eşleştirmesi; MWe tercihi; hibrit/YEKDEM; eşleşmeyenler için `;` ayraçlı inceleme CSV'si; JSON/CSV tarife içe aktarma |
| R2 snapshot | `dashboard.json`, `plants_leaderboard.json`, `ritm_latest.json`; SigV4 `PUT` (ek bağımlılık yok); `R2_ENABLED=false` iken yalnızca üretilir |

## API Endpoint'leri (Faz 0)

| Metot | Yol | Açıklama |
| :--- | :--- | :--- |
| `GET` | `/` | Servis bilgisi ve doküman bağlantıları |
| `GET` | `/health` | Liveness: süreç ayakta mı? (bağımlılıklara dokunmaz) |
| `GET` | `/health/ready` | Readiness: PostgreSQL `SELECT 1` + Redis `PING`. İkisi de sağlıklıysa `200`, değilse `503` + bileşen bazlı hata/gecikme raporu |
| `GET` | `/docs` | Swagger UI (OpenAPI) |
| `GET` | `/redoc` | ReDoc |
| `GET` | `/openapi.json` | OpenAPI şeması |

Hata yanıtları tek bir zarf kullanır: `{"error": {"code": "...", "message": "...", "details": ...}}`.
`/health/ready` hata mesajlarında bağlantı adreslerindeki kimlik bilgileri maskelenir.

## Veritabanı Şeması (19 tablo)

| Grup | Tablolar |
| :--- | :--- |
| Coğrafya | `provinces`, `districts` |
| Santraller | `power_plants` (+ `uevcb_id` — Faz 1), `plant_outages_pms` |
| Piyasa zaman serileri | `hourly_market_prices`, `hourly_generation_by_source`, `hourly_consumption`, `hourly_plant_generation` |
| Meteoroloji | `wind_ritm_forecast`, `weather_forecasts` |
| Makro | `natural_gas_daily`, `dam_hydro_stats`, `epdk_tariffs`, `entsoe_spot_prices`, `exchange_rates_daily`, `yekdem_unit_costs` (Faz 1 — YEKBED) |
| Kullanıcı | `users`, `user_favorites`, `user_alerts` |

- Tüm zaman damgaları `TIMESTAMPTZ` (UTC) olarak tutulur.
- Bileşik PK'lar: `hourly_generation_by_source (timestamp_utc, source_type, data_type)`, `hourly_plant_generation (timestamp_utc, power_plant_id)`, `weather_forecasts (forecast_for_utc, location_type, location_id, provider, model_run_utc)`, `dam_hydro_stats (stat_date, basin_or_dam_name)`, `entsoe_spot_prices (timestamp_utc, country_code)`, `user_favorites (user_id, entity_type, entity_id)`.
- Sorgu indeksleri: `(power_plant_id, timestamp_utc)`, `(location_type, location_id, forecast_for_utc)`, `(provider, model_run_utc)`, `(source_type, timestamp_utc)`, `(country_code, timestamp_utc)`, kısmi indeks `districts(is_priority_energy_zone) WHERE true` ve diğerleri.
- CHECK kısıtları: kapasite faktörü `0–105%`, rüzgar yönü `[0, 360)`, doluluk oranı `0–100%`, kaynak türü / sistem yönü / veri tipi / alarm türü enum kümeleri, `end_utc >= start_utc`, negatif olmayan kapasite ve hacimler.
- Şema, TimescaleDB'ye taşınmaya uygun bileşik zaman indeksleriyle tasarlandı (TimescaleDB `create_hypertable` çağrıları ileride opsiyonel bir migrasyonla eklenebilir).

## Seed Verisi

- **81 il** (plaka kodu 1–81, 7 coğrafi bölge, il merkez koordinatı) ve **973 ilçe** (koordinat + `is_priority_energy_zone`).
- **230 öncelikli enerji bölgesi** ilçesi (RES/GES/HES/jeotermal/termik yoğunluğu yüksek ilçeler) 6 saatlik enerji odaklı meteoroloji güncellemeleri için işaretlendi.
- Kaynaklar, lisanslar (TurkiyeAPI + open-admin-data CC BY 4.0), yapılan düzeltmeler ve üretim yöntemi: [`docs/veri_kaynaklari_seed.md`](docs/veri_kaynaklari_seed.md).
- `python -m app.etl.seed_locations` idempotent upsert yapar; `installed_wind_mw` / `installed_solar_mw` sütunlarına dokunmaz (bu alanlar ETL tarafından güncellenir).
- Seed'i açık veri kaynaklarından yeniden üretmek için: `python scripts/build_seed_from_sources.py --out-dir data/seed`.

## Testler

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

- `tests/test_health.py`: liveness, readiness (başarılı / Redis arızası / DB arızası / ikisi birden), kimlik bilgisi maskeleme, OpenAPI dokümanı, tutarlı hata zarfı.
- `tests/test_seed_locations.py`: 81 il + 973 ilçe doğrulaması, bölge dağılımı, koordinat sınırları, öncelikli bölgeler, idempotent seed, kurulu gücün korunması, bozuk seed reddi, CLI `--dry-run`.
- `tests/test_migrations.py`: Alembic `upgrade head` → 19 tablo + model sütun eşleşmesi + bileşik PK'lar; `downgrade base`; CHECK ve `ON DELETE CASCADE` davranışları; PostgreSQL çevrimdışı DDL + 63 karakter tanımlayıcı sınırı.
- `tests/test_analytics.py`: kapasite faktörü (operational MW, %0–105), EAK kullanım, KGÜP sapması, DB metrik güncelleme, Piyasa Yön Sinyali senaryoları.
- `tests/test_etl.py`: TokenBucket, EPİAŞ CAS/TGT/Redis/401/429/5xx davranışları, tüm uç URL & gövdeleri, TCMB EVDS, FX dönüşümü, ENTSO-E XML, R2 SigV4, snapshot'lar, EPDK CSV/Excel eşleştirme & tarifeler ve **tam mock ETL uçtan uca + idempotentlik**. Toplam **77 test**.

> Testler Docker gerektirmez: bellek içi SQLite (aiosqlite) + fakeredis kullanır. Üretim PostgreSQL DDL'i `alembic upgrade head --sql` ile çevrimdışı doğrulanır.

## Ortam Değişkenleri

Tümü ve açıklamaları için [`backend/.env.example`](backend/.env.example). Öne çıkanlar:

| Değişken | Varsayılan | Açıklama |
| :--- | :--- | :--- |
| `APP_ENV` | `dev` | `dev` / `test` / `prod` |
| `DATABASE_URL` | `postgresql+asyncpg://enerji:...@localhost:5432/enerji_radar` | Compose içinde otomatik olarak `db:5432`'ye yönlendirilir |
| `REDIS_URL` | `redis://localhost:6379/0` | Compose içinde `redis:6379/0` |
| `POSTGRES_PASSWORD` | — | Compose DB şifresi (üretimde mutlaka değiştirin) |
| `DOMAIN` / `ACME_EMAIL` | `localhost` / boş | Caddy otomatik HTTPS |
| `ADS_ENABLED` / `WEATHER_PROVIDER` | `false` / `open_meteo_free` | Lisans kuralları Faz 2'de uygulanır |
| `EPIAS_USERNAME` / `EPIAS_PASSWORD` | boş | EPİAŞ CAS TGT (boşsa canlı mod `EpiasConfigError` verir; `--mock` kullanın) |
| `EPIAS_REPORTING_BASE_URL` | `.../reporting-service/v1` | PTF/SMF/pozitif-negatif dengesizlik raporu (`ptf-smf-sdf`) |
| `EPIAS_RATE_LIMIT_PER_SECOND` / `EPIAS_MAX_CONCURRENCY` / `EPIAS_MAX_RETRIES` | `5` / `4` / `4` | Token bucket, eşzamanlı istek ve 429/5xx deneme sınırları |
| `EPIAS_TGT_TTL_SECONDS` / `EPIAS_REQUEST_TIMEOUT_SECONDS` | `6000` / `30` | TGT Redis önbellek süresi ve HTTP zaman aşımı |
| `TCMB_EVDS_API_KEY`, `TCMB_EVDS_SERIES` | boş, `TP.DK.USD.A-TP.DK.EUR.A` | TCMB EVDS kurları (anahtar yoksa atlanır) |
| `ENTSOE_API_KEY` | boş | ENTSO-E A44/A11 (anahtar yoksa atlanır) |
| `R2_ENABLED`, `R2_*` | `false`, boş | Cloudflare R2 JSON snapshot CDN (`dashboard.json`, `plants_leaderboard.json`, `ritm_latest.json`) |

## Güvenlik Notları

- `.env`, keystore ve servis hesabı dosyaları `.gitignore` ve `.dockerignore` kapsamındadır.
- Konteyner root olmayan `appuser` (UID 10001) ile çalışır; PostgreSQL ve Redis host portu yayınlamaz.
- Caddy güvenlik başlıkları ekler (`X-Content-Type-Options`, `X-Frame-Options`, `HSTS`, `Referrer-Policy`).
- Seed/CLI hata çıktıları tam SQL veya parametre dökmez; readiness hata mesajları kimlik bilgilerini maskeler.

## Sonraki Adım

**Faz 2:** Ticari lisans uyumlu `WeatherProvider` katmanı — `open_meteo_free` (yalnızca `ADS_ENABLED=false` iken; aksi halde güvenlik hatası), `open_data_grib` (ECMWF Open Data `100u/100v` + DWD ICON-EU / NOAA GFS GRIB2'lerinden 81 il + 973 ilçeye bilinear interpolasyon, 100m hız/yön ve 120m güç profili, rüzgar rejimi sınıflandırması, ağırlıklı potansiyel endeksi), `met_norway` yedeği, 6 saatlik akıllı güncelleme ve testler.
