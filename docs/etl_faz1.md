# Faz 1 — Kurumsal Enerji ETL Motoru

Faz 1; EPİAŞ Şeffaflık Platformu v2, TCMB EVDS, ENTSO-E, EPDK master/tarife içe aktarma, analitik motoru, zamanlanmış görevler ve Cloudflare R2 snapshot ihracını kapsar.

```mermaid
flowchart LR
    subgraph Kaynaklar["Veri Kaynakları"]
        EPIAS["EPİAŞ Şeffaflık v2<br/>(CAS TGT + Redis cache)"]
        EPDK["EPDK EPVYS Excel/CSV<br/>+ Tarife JSON/CSV"]
        TCMB["TCMB EVDS"]
        ENTSOE["ENTSO-E A44/A11"]
    end

    subgraph ETL["app/etl/"]
        CLIENT["epias_client.py<br/>TokenBucket + Semaphore<br/>401 retry · 429 backoff"]
        JOBS["jobs.py<br/>senkron görevler + APScheduler + CLI"]
        IMP["epdk_importer.py"]
        TCMBC["tcmb_client.py"]
        ENTS["entsoe_client.py"]
        MOCK["mock_data.py<br/>(--mock)"]
    end

    subgraph DB["PostgreSQL / SQLite"]
        T1["hourly_market_prices<br/>hourly_generation_by_source<br/>hourly_consumption"]
        T2["power_plants · plant_outages_pms<br/>hourly_plant_generation"]
        T3["wind_ritm_forecast · natural_gas_daily<br/>dam_hydro_stats · epdk_tariffs<br/>entsoe_spot_prices · exchange_rates_daily<br/>yekdem_unit_costs"]
    end

    subgraph Out["Çıktı"]
        AN["services/analytics.py<br/>KF · EAK · KGÜP · Piyasa Yön Sinyali"]
        SNAP["services/snapshot.py<br/>dashboard.json · plants_leaderboard.json · ritm_latest.json"]
        R2["Cloudflare R2 (SigV4)<br/>R2_ENABLED=true"]
    end

    EPIAS --> CLIENT --> JOBS
    EPDK --> IMP
    TCMB --> TCMBC --> JOBS
    ENTSOE --> ENTS --> JOBS
    MOCK -.-> JOBS
    JOBS --> T1 & T2 & T3
    IMP --> T2 & T3
    T1 & T2 & T3 --> AN --> SNAP --> R2
```

## 1. EPİAŞ Şeffaflık v2 İstemcisi (`app/etl/epias_client.py`)

| Konu | Uygulama |
| :--- | :--- |
| CAS girişi | `POST {EPIAS_CAS_URL}` — `application/x-www-form-urlencoded` gövde (`username`, `password`), `Accept: text/plain`; yanıt `TGT-...` metni (JSON `tgt`/`ticket` alanı da desteklenir) |
| TGT kullanımı | Tüm veri isteklerinde `TGT` başlığı; `Content-Type: application/json` |
| Redis önbelleği | `epias:cas:tgt:<sha256(username)[:16]>` anahtarında `{"tgt", "expires_at"}` JSON'u, TTL = `EPIAS_TGT_TTL_SECONDS` (varsayılan 6000 sn); süre dolmadan 60 sn önce otomatik yenileme; Redis erişilemezse bellek içi TGT ile devam |
| 401/403 | TGT geçersiz sayılır (bellek + Redis silinir), **tek seferlik** yeni CAS girişi ve istek tekrarı; yine reddedilirse `EpiasAuthError` |
| 429 | Exponential backoff (`0.5, 1, 2, 4…` sn, ±%10 jitter, `EPIAS_MAX_RETRIES`); `Retry-After` başlığı varsa ona uyulur; tükenirse `EpiasRateLimitError` |
| 5xx / ağ hataları | Aynı backoff ile tekrar denenir; 4xx (400 vb.) tekrar denenmez |
| Rate limit koruması | `TokenBucket` (saniyede `EPIAS_RATE_LIMIT_PER_SECOND` token, başlangıçta dolu) + `asyncio.Semaphore(EPIAS_MAX_CONCURRENCY)` eşzamanlı istek sınırı |
| Hata mesajları | Kimlik bilgileri loglara/yanıtlara yazılmaz; HTTP hata gövdeleri kısaltılır |
| Test edilebilirlik | `http_client` (httpx.MockTransport), `redis`, `sleep`, `clock`, `wall_clock`, `random_source`, `rate_limiter` enjeksiyonu |

### Kullanılan EPİAŞ uçları

Tüm `POST` gövdeleri EPİAŞ'in beklediği camelCase anahtarlarla ve `YYYY-MM-DDT00:00:00+03:00` biçimli Türkiye saati tarih parametreleriyle (`startDate`, `endDate`, `date`) gönderilir; kimlik listeleri string dizisi olarak iletilir (`powerPlantIds`, `uevcbIds`).

| Grup | Metot | Yol (base sonrası) | DB hedefi |
| :--- | :--- | :--- | :--- |
| PTF (GÖP) | `fetch_mcp` | `electricity-service/v1/markets/dam/data/mcp` | `hourly_market_prices.ptf_try/usd/eur` |
| GİP AOF | `fetch_wap` | `markets/idm/data/weighted-average-price` | `gip_aof_try` |
| SMF | `fetch_smp` | `markets/bpm/data/system-marginal-price` | `smf_try` |
| Sistem Yönü | `fetch_system_direction` | `markets/bpm/data/system-direction` | `system_direction` (`deficit`/`surplus`/`balanced`) |
| YAL / YAT | `fetch_bpm_up` / `fetch_bpm_down` | `markets/bpm/data/order-summary-up` / `order-summary-down` | `yal_mwh` / `yat_mwh` |
| Poz./Neg. Dengesizlik | `fetch_ptf_smf_imbalance` | **reporting** `data/ptf-smf-sdf` | `pos_imbalance_try`, `neg_imbalance_try` (+ PTF/SMF/yön yedek kaynağı) |
| Kaynak bazlı üretim | `fetch_generation_realtime` | `generation/data/realtime-generation` | `hourly_generation_by_source` (`realtime`) |
| Santral listesi | `fetch_plant_list` | `generation/data/powerplant-list-for-date-range` | `power_plants` |
| Organizasyon listesi | `fetch_organization_list` | `generation/data/organization-list` | `power_plants.organization_name` eşlemesi |
| Toplu gerçek zamanlı üretim | `fetch_realtime_generation_bulk` | `generation/data/realtime-generation-bulk` | `hourly_plant_generation.generation_mwh` |
| KGÜP | `fetch_kgup_bulk` | `generation/data/dpp-bulk` | `kgup_mwh` (+ `ruzgar` → sinyal girdisi) |
| EAK | `fetch_aic` | `generation/data/aic` | `aic_mw` |
| UEVM | `fetch_uevm` | `generation/data/injection-quantity` | `hourly_generation_by_source` (`uevm`, kaynak bazlı) |
| PMS Arıza/Bakım | `fetch_pms_messages` | `markets/data/market-message-system` | `plant_outages_pms` |
| Gerçek zamanlı tüketim | `fetch_realtime_consumption` | `consumption/data/realtime-consumption` | `hourly_consumption.realtime_mwh` |
| Yük tahmin planı | `fetch_load_plan` | `consumption/data/load-estimation-plan` | `load_forecast_mwh` |
| UEÇM | `fetch_uecm` | `consumption/data/uecm` | `uecm_mwh` |
| RİTM RES üretim + tahmin | `fetch_res_generation_forecast` | `renewables/data/res-generation-and-forecast` | `wind_ritm_forecast` (Q5/Q25/Q75/Q95) |
| YEKDEM birim maliyeti | `fetch_yekdem_unit_cost` | `renewables/data/unit-cost` | `yekdem_unit_costs` (YEKBED) |
| Baraj doluluk | `fetch_dams_active_fullness` | `dams/data/active-fullness` | `dam_hydro_stats.active_fill_pct`, `prev_year_fill_pct` |
| Baraj enerji karşılığı | `fetch_dams_water_energy_provision` | `dams/data/water-energy-provision` | `energy_equivalent_gwh` |
| Baraj debi | `fetch_dams_flow_rate` | `dams/data/flow-rate-and-installed-power` | `inflow_m3s` |
| Doğal gaz GRF / spot | `fetch_ng_daily_reference_price`, `fetch_ng_spot_prices` | `natural-gas-service/v1/markets/sgp/data/daily-reference-price`, `.../sgp-price` | `natural_gas_daily.grf_try_1000sm3`, `grf_usd_1000sm3` |
| Doğal gaz hacim | `fetch_ng_trade_volume` | `markets/sgp/data/daily-trade-volume` | `trade_volume_sm3` |
| Doğal gaz giriş/çıkış | `fetch_ng_entry_amount`, `fetch_ng_exit_amount` | `transmission/data/realization-entry-amount`, `.../exit-amount` | `total_entry_sm3`, `total_exit_sm3` (günlük toplam) |
| Depolama stoğu | `fetch_ng_stock_amount` | `transmission/data/stock-amount` | `storage_stock_sm3` (tesis bazlı toplam) |

> **Alan adları:** EPİAŞ yanıtları Türkçe/İngilizce alan adlarını karışık kullanır (`mcp` → `price`, `priceUsd`, `priceEur`; `smp` → `systemMarginalPrice`; `wap` → `wap`; `rt-gen` → `wind`, `sun`, `naturalGas`, `dammedHydro`, `lignite`, `importCoal`…; `dpp-bulk` → `toplam`, `ruzgar`, `uevcbId`; `rt-cons` → `consumption`; `load-plan` → `lep`; `uecm` → `swv`). ETL katmanı her alan için birden fazla olası anahtarı (`pick`/`first_float`) kabul eder; kaynak türleri `app/etl/fuel_mapping.py` içindeki eşleme tablosuyla kanonik slug'lara (`wind`, `solar`, `hydro`, `natural_gas`, `coal`, `geothermal`, `biomass`, `oil`, `other`) çevrilir. `rt-gen` içindeki `total` ve `importExport` kaynak olarak kaydedilmez (toplam ve net dış ticaret).

### Santral ↔ KGÜP/EAK eşlemesi

KGÜP (`dpp-bulk`) ve EAK (`aic`) uçları santrali **UEVÇB kimliği** (`uevcbId`) ile tanımlar; gerçek zamanlı üretim ise `powerPlantId` kullanır. Bu nedenle `0002_phase1_etl` migrasyonu `power_plants.uevcb_id` sütununu ve indeksini ekler. `plants` görevi santral listesindeki `uevcbId` alanını bu sütuna yazar; `plant_generation` görevi KGÜP/EAK satırlarını `uevcb_id` (veya varsa `powerPlantId`) üzerinden santrale bağlar.

## 2. ETL Görevleri (`app/etl/jobs.py`)

| Görev | Kaynak çağrıları | Yazdığı tablo(lar) | Not |
| :--- | :--- | :--- | :--- |
| `markets` | mcp, wap, smp, system-direction, bpm-up, bpm-down, ptf-smf-sdf | `hourly_market_prices` | Gün sonu 2 saatten eski saatler `is_finalized=true`; mevcut satırlarla alan bazlı birleştirme (eksik alanlar silinmez) |
| `dgp` | smp, system-direction, bpm-up/down, ptf-smf-sdf | `hourly_market_prices` | 15 dk'lık görev; **PTF/USD/EUR alanlarına dokunmaz** |
| `generation` | realtime-generation | `hourly_generation_by_source` (`realtime`) | Kaynak eşlemesi + aynı kaynağa düşen kalemlerin toplanması (örn. `lignite` + `importCoal` + `blackCoal` → `coal`) |
| `consumption` | realtime-consumption, load-estimation-plan, uecm | `hourly_consumption` | Alan bazlı birleştirme |
| `ritm` | res-generation-and-forecast | `wind_ritm_forecast` | Son 24 saat + bugünün kalanı; 10 dk çözünürlük |
| `plants` | powerplant-list-for-date-range, organization-list | `power_plants` | Organizasyon adı eşlemesi, il/ilçe adı → `province_id`/`district_id`, `uevcb_id`, hibrit/YEKDEM bayrakları |
| `plant_generation` | realtime-generation-bulk, dpp-bulk, aic | `hourly_plant_generation` | 500'lük ID grupları; KF/EAK/sapma metrikleri anında hesaplanır; `kgup_wind_avg_mw` sinyal için döndürülür |
| `pms` | market-message-system | `plant_outages_pms` | `faultDetails` açılır; santral adı/ID eşlemesi; süresi geçen kayıtlar `is_active=false` yapılır |
| `uevm` | injection-quantity | `hourly_generation_by_source` (`uevm`) | Önceki ayın tamamı; lisanssız üretim dahil kaynak bazlı saatlik seri |
| `renewables` | unit-cost | `yekdem_unit_costs` | Ay başına YEKBED (TL/MWh); önceki ay + cari ay |
| `dams` | active-fullness, water-energy-provision, flow-rate-and-installed-power | `dam_hydro_stats` | Üç uç baraj adı + tarih üzerinden birleştirilir |
| `gas` | daily-reference-price, sgp-price, daily-trade-volume, entry/exit, stock-amount | `natural_gas_daily` | Son 30 gün; hacim/giriş/çıkış/stok aynı güne toplanır; fiyatlar ilk değer |
| `fx` | TCMB EVDS + `apply_fx_to_market_prices` | `exchange_rates_daily`, `hourly_market_prices.ptf_usd/eur` | Saatin **Türkiye yerel tarihi** kullanılır; o gün kur yoksa önceki en yakın iş günü kuru (carry-forward) |
| `entsoe` | A44 (GR, BG, DE-LU) + A11 (TR→GR, TR→BG) | `entsoe_spot_prices` | Son 7 gün; API anahtarı yoksa atlanır |
| `snapshots` | DB + `SnapshotExporter` | `dashboard.json`, `plants_leaderboard.json`, `ritm_latest.json` | `R2_ENABLED=true` ise R2'ye yüklenir; değilse yalnızca üretilir |

Tüm upsert'ler `ON CONFLICT DO UPDATE` (PostgreSQL & SQLite) ile yapılır; satırlar çakışma anahtarında tekilleştirilir. Görevler tekrar çalıştırıldığında satır sayısı artmaz.

## 3. CLI Kullanımı ve Mock Modu

```powershell
cd backend
# 1) Tam mock ETL (dün + bugün; bugün için yarının PTF'si dahil). Kimlik bilgisi / ağ gerekmez.
python -m app.etl.jobs --mock

# 2) Belirli gün veya belirli görev
python -m app.etl.jobs --mock --date 2026-12-15
python -m app.etl.jobs --mock --task ritm
python -m app.etl.jobs --mock --task plant_generation --date 2026-12-15
python -m app.etl.jobs --mock --task snapshots

# 3) Canlı mod (.env içinde EPIAS_USERNAME/EPIAS_PASSWORD, TCMB_EVDS_API_KEY, ENTSOE_API_KEY)
python -m app.etl.jobs --task all            # bugün
python -m app.etl.jobs --task dgp            # 15 dk'lık görev için
python -m app.etl.jobs --task markets --date 2026-12-16

# 4) Zamanlayıcı (APScheduler)
python -m app.etl.jobs --schedule             # canlı
python -m app.etl.jobs --schedule --mock      # mock ile sürekli

# 5) Veritabanı hedefini geçici olarak değiştirme
python -m app.etl.jobs --mock --database-url sqlite+aiosqlite:///./local_mock.db
```

`--mock` modunda `app/etl/mock_data.py` deterministik (seed = 20260701) veri üretir: 22 santral (RES/GES/HES/doğalgaz/kömür/jeotermal/biyokütle + 1 hibrit), 16 şirket, gerçekçi saatlik üretim profilleri (güneşte gece 0, puant saatlerde doğalgaz artışı), 3 aktif + 1 geçmiş PMS kaydı, RİTM 10 dk serisi + Q5–Q95 bantları, PTF/SMF/GİP AOF/dengesizlik/YAL-YAT, 30 günlük doğal gaz & kur serisi, 10 baraj, 7 günlük ENTSO-E ve 2 aylık YEKBED. Üretilen yanıtlar gerçek uçların alan adlarını taşır; böylece parser'lar uçtan uca test edilir.

Tam `--mock` akışı sırasıyla şunları da yapar: yarının PTF'si (`markets_tomorrow`, yalnızca GÖP), EPDK örnek santral CSV'si (`data/seed/epdk_sample_plants.csv` → 12 eşleşme, 1 eşleşmeyen), örnek tarife JSON'u (`data/seed/epdk_tariffs_sample.json` → 8 tarife) ve son olarak 3 snapshot.

### Zamanlayıcı planı (`build_schedule_plan`)

| Job ID | Tetikleyici | Görevler |
| :--- | :--- | :--- |
| `ritm_10min` | her 10 dakika | `ritm` |
| `pms_dgp_15min` | her 15 dakika | `pms`, `dgp` |
| `hourly_pipeline` | saat başı :05 | `markets`, `generation`, `consumption`, `plant_generation`, `snapshots` |
| `daily_1415` | her gün 14:15 (UTC+3) | `markets`, `markets_tomorrow`, `gas`, `dams`, `fx`, `entsoe`, `uevm`, `renewables`, `snapshots` |

Zamanlayıcı `max_instances=1`, `coalesce=True`, `misfire_grace_time=300` kullanır; her görev güncel `EtlContext` ile açılır ve kaynak istemcileri iş bitiminde kapatılır.

## 4. Analitik Motor (`app/services/analytics.py`)

| Metrik | Formül | Kural |
| :--- | :--- | :--- |
| Kapasite Faktörü (`capacity_factor_pct`) | `üretim_mwh / operational_mw × 100` | Payda **EPDK İşletmedeki Güç** (lisans gücü değil); sonuç `[0, 105]` aralığına sınırlanır; `operational_mw` yok/0 ise `NULL` |
| EAK Kullanım (`aic_utilization_pct`) | `üretim_mwh / aic_mw × 100` | `aic_mw` yok/0 ise `NULL`; negatif üretim 0'a çekilir |
| KGÜP Sapması (`kgup_deviation_mwh`) | `üretim_mwh − kgup_mwh` | İkisinden biri yoksa `NULL` |
| Piyasa Yön Sinyali | `net = (RİTM rüzgar tahmini − KGÜP rüzgar planı) + (yük tahmini − gerçekleşen tüketim) − aktif plansız PMS MW` | `net ≥ eşik` → `surplus_risk`; `net ≤ −eşik` → `deficit_risk`; aksi halde `balanced` (varsayılan eşik 500 MW) |

**Piyasa Yön Sinyali** her zaman `is_probabilistic=true` ve metodoloji notuyla döner; resmi SMF/Sistem Yönü değildir. Güven değeri: dengede 0.30–0.55, risk sinyalinde 0.55–0.95 (baskı büyüklüğü ile artar). Üç sürücü (`ritm_wind_deviation`, `load_forecast_gap`, `pms_outage_loss`) `drivers` listesinde etiket, `impact_mw` ve yön ile raporlanır. `kgup_wind_mw` yoksa rüzgar sürücüsü nötr işaretlenir. `collect_market_signal()` veritabanından RİTM tahmin ortalamasını (önümüzdeki 24 saat), son 24 saatin yük tahmini sapmasını ve aktif PMS MW toplamını toplar.

## 5. EPDK Master & Tarife İçe Aktarıcı (`app/etl/epdk_importer.py`)

```powershell
# Tesis listesi (.xlsx veya .csv) — eşleşmeyenler için inceleme raporu
python -m app.etl.epdk_importer --file data/seed/epdk_sample_plants.csv --report unmatched_report.csv

# Tarife tablosu (JSON veya CSV)
python -m app.etl.epdk_importer --tariffs-file data/seed/epdk_tariffs_sample.json

# İkisini birlikte (depodaki örnek dosyalar) / yazmadan deneme
python -m app.etl.epdk_importer --sample
python -m app.etl.epdk_importer --sample --dry-run

# Eşleşmeyenleri yeni santral olarak ekle, eşiği değiştir
python -m app.etl.epdk_importer --file epvys.xlsx --create-unmatched --threshold 0.9
```

- **Başlık tespiti:** İlk 20 satır taranır; "Tesis Adı" içeren başlık satırı bulunur (EPDK Excel'lerindeki üst başlık/rapor tarihi satırları sorun olmaz). Türkçe başlık eşanlamlıları desteklenir (`Lisans No`, `Lisans Sahibi`, `EIC`, `İl`, `İlçe`, `Kaynak Türü`, `Hibrit`, `YEKDEM`, `Lisans Durumu`…).
- **Güç sütunları:** Aynı alan için `MWm` ve `MWe` birlikte varsa **MWe** tercih edilir; yoksa genel `MW`, o da yoksa `MWm`. `licensed_mw` ve `operational_mw` ayrı okunur (kısmi devreye alma).
- **Hibrit:** "Hibrit" sütunu (`Evet/Var/True/1`) veya tesis adında "Hibrit" geçmesi.
- **Eşleştirme:** (1) normalize EIC kodu birebir ve tek aday ise `eic`; (2) aynı kanonik kaynak türündeki santrallerle isim benzerliği — normalize edit benzerliği (%60) + anlamlı token Jaccard (%40); "Santrali, Enerji, Üretim, RES, GES, HES" gibi genel kelimeler token skorunda yok sayılır; `A`/`B` gibi ünite harfleri farklıysa benzerlik eşiğin altına düşer. Varsayılan eşik **0.86** (`--threshold`).
- **Güncelleme:** `epdk_license_no`, `licensed_mw`, `operational_mw`, `is_hybrid` (true ise), `is_yekdem`, boşsa `organization_name`/`eic_code`, boşsa il/ilçe (+ ilçe koordinatı). Eşleşmeyen kayıtlar varsayılan olarak **yeni santral oluşturulmaz**; `;` ayraçlı, UTF-8 BOM'lu inceleme CSV'sine yazılır (`--create-unmatched` ile oluşturulabilir).
- **Tarifeler:** JSON (`{"effective_from", "source_url", "tariffs": [...]}` veya liste) ya da CSV; Türkçe abone grubu/zaman tipi eşanlamlıları (`Mesken`→`residential`, `Ticarethane`→`commercial`, `Sanayi`→`industrial`, `Tarımsal`→`agricultural`, `Tek/İki/Üç Zamanlı`→`single/double/triple`). `total_kr_kwh` boşsa enerji + dağıtım toplamı hesaplanır. `(effective_from, consumer_group, voltage_level, time_type)` benzersiz anahtarıyla idempotent upsert yapılır.
- **Örnek dosyalar:** `data/seed/epdk_sample_plants.csv` (mock santrallere EIC ve fuzzy isimle eşlenen 13 satır: 12 eşleşme + 1 kasıtlı eşleşmeyen) ve `data/seed/epdk_tariffs_sample.json` (8 satırlık **örnek** tarife tablosu; resmi fiyat değildir, EPDK karar tablolarıyla değiştirilmelidir).

## 6. TCMB EVDS & ENTSO-E

- **TCMB EVDS (`app/etl/tcmb_client.py`):** `GET {TCMB_EVDS_BASE_URL}/series=TP.DK.USD.A-TP.DK.EUR.A&startDate=DD-MM-YYYY&endDate=DD-MM-YYYY&type=json`, API anahtarı `key` başlığında. JSON `items` içindeki `Tarih`, `TP_DK_USD_A`, `TP_DK_EUR_A` alanları okunur; "Yok"/eksik satırlar atlanır. Anahtar yoksa loglanıp boş liste döner; 403'te `TcmbAuthError`.
- **PTF dönüşümü:** `apply_fx_to_market_prices` her saat için `ptf_usd = ptf_try / usd_try`, `ptf_eur = ptf_try / eur_try` hesaplar. Saatin **Europe/Istanbul yerel tarihi** (UTC+3 sabit) esas alınır; örn. 2026-12-14 22:00 UTC = 2026-12-15 01:00 TRT → 15 Aralık kuru. O gün kur yoksa önceki en yakın kur kullanılır.
- **ENTSO-E (`app/etl/entsoe_client.py`):** A44 gün öncesi fiyatları GR (`10YGR-HTSO-----V`), BG (`10YCA-BULGARIA-R`), DE-LU (`10Y1001A1001A82H`); A11 fiziksel akışları `out_Domain=TR (10YTR-TEIAS----W) → GR/BG` yönünde çekilir. `cross_border_flow_mw` pozitifse Türkiye'den ilgili ülkeye net ihracat. XML'ler namespace bağımsız ayrıştırılır (`PT60M`, `PT15M`, `PT30M`, `PT1H` çözünürlükleri). `ENTSOE_API_KEY` yoksa istemci hiç istek atmadan boş liste döner ve görev `skipped=true` ile tamamlanır; 400/404 "veri yok" yanıtları hata sayılmaz.

## 7. Cloudflare R2 Snapshot İhracı (`app/services/snapshot.py`, `r2_storage.py`)

`R2_ENABLED=true` ve `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` doluysa üç JSON dosyası R2'ye `PUT` edilir (AWS SigV4, `region=auto`, `service=s3`, path-style `https://{account_id}.r2.cloudflarestorage.com/{bucket}/{key}`; ek bağımlılık yoktur). `R2_PUBLIC_BASE_URL` verilirse dönüş URL'si CDN adresi olur.

| Dosya | İçerik |
| :--- | :--- |
| `dashboard.json` | Güncel PTF (TL/USD/EUR), son kesinleşmiş saat, son SMF, sistem yönü, GİP AOF, dengesizlik fiyatları, YAL/YAT, yarının PTF ortalaması (adet/min/maks), Piyasa Yön Sinyali, anlık kaynak bazlı üretim karması (MW & %), anlık tüketim, veri tazelik zaman damgaları, kaynak atıfları, feragatname |
| `plants_leaderboard.json` | Son 24 saatte en çok üretim yapan ilk 50 santral: sıra, ad, şirket, kaynak, il, işletmedeki MW, üretim MWh, saat sayısı, ort. KF %, ort. EAK %, aktif PMS arıza bayrağı |
| `ritm_latest.json` | Son 24 saat + gelecek 12 saat 10 dk'lık RİTM serisi (gerçekleşen, tahmin, Q5/Q25/Q75/Q95), son gözlem ve son gerçekleşen değer |

`R2_ENABLED=false` iken snapshot'lar yine üretilir (CLI `--task snapshots` çıktısında dosya boyutları görünür), yükleme atlanır ve neden raporlanır.

## 8. Veritabanı Değişiklikleri (`0002_phase1_etl`)

- `power_plants.uevcb_id VARCHAR(64)` + `ix_power_plants_uevcb_id` — KGÜP/EAK eşlemesi.
- `yekdem_unit_costs` — `period_date` (PK), `yekbed_try_mwh`, `source` (varsayılan `'epias'`), `updated_at`; `yekbed_try_mwh >= 0` CHECK kısıtı.

Migration, PostgreSQL 16 için çevrimdışı DDL (`alembic upgrade head --sql`) ile doğrulanır; tüm kısıt ve indeks adları 63 karakter sınırının altındadır ve ORM metadata'sı ile birebir eşleşir.

## 9. Testler

| Dosya | Kapsam |
| :--- | :--- |
| `tests/test_etl.py` | TokenBucket; EPİAŞ CAS/TGT (form gövdesi, Redis cache, TGT yenileme, 401 tekrarı, 429 backoff & Retry-After, 5xx/4xx, eksik kimlik bilgisi); tüm uç URL/gövdeleri; TCMB EVDS ayrıştırma/istek/403/anahtarsız atlama; FX dönüşümü + TRT gün dönümü + carry-forward; ENTSO-E XML ayrıştırma/parametreler/anahtarsız atlama; R2 SigV4 imza & yükleme; snapshot üreticileri; EPDK CSV/Excel ayrıştırma, MWe tercihi, eşleştirme kuralları, rapor CSV, dry-run, create-unmatched, tarife JSON/CSV, idempotentlik; kısmi DGP senkronu; **tam mock ETL uçtan uca + tekrar çalıştırma idempotentliği** |
| `tests/test_analytics.py` | KF (operational MW, 0–105 sınırı, geçersiz girdiler), EAK kullanım, KGÜP sapması, `recompute_plant_metrics`, Piyasa Yön Sinyali (fazla/açık/denge, güven aralığı, sürücüler, KGÜP'siz senaryo, eşik doğrulaması, DB'den toplama) |
| `tests/test_migrations.py` | `upgrade head` (18+1 tablo, sütun eşleşmesi, bileşik PK'lar), `downgrade base`, CHECK/`ON DELETE CASCADE`, **PostgreSQL çevrimdışı DDL + 63 karakterlik tanımlayıcı sınırı** |

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q          # 77 test
.\.venv\Scripts\python.exe -m ruff check app tests scripts alembic
```

## 10. Bilinen Sınırlar ve Notlar

- Canlı EPİAŞ/TCMB/ENTSO-E uçları bu geliştirme ortamında gerçek kimlik bilgileriyle çağrılmadı; istemciler gerçek yol/gövde/başlık kurallarına göre yazıldı ve HTTP mock'ları + gerçek yanıt örneklerindeki alan adlarıyla test edildi. İlk canlı çalıştırmada (`python -m app.etl.jobs`) uç yanıtlarında alan adı farkı olursa `_safe_fetch` ilgili kaynağı `errors` listesinde raporlar, diğer görevler devam eder.
- EPİAŞ'in `dpp-bulk` ve `aic` yanıtları `uevcbId` kullanır; canlı santral listesinde `uevcbId` bulunmuyorsa `power_plants.uevcb_id` boş kalır ve KGÜP/EAK satırları santrale bağlanamaz (gerçek zamanlı üretim yine işlenir). Gerekirse `gen-uevcb` listesiyle eşleme genişletilebilir.
- Piyasa Yön Sinyali'ndeki KGÜP rüzgar bileşeni `dpp-bulk` yanıtındaki `ruzgar` alanının ortalamasıdır; görev çalışmadıysa sürücü nötr kalır. Sinyal olasılıksaldır, yatırım tavsiyesi veya resmi sistem yönü değildir.
- `epdk_tariffs_sample.json` içindeki birim fiyatlar örnektir; resmi EPDK tarife tablosu yayımlandıkça aynı şemayla değiştirilmelidir.
- `uygulama` içinde EPİAŞ verileri için kaynak atfı (dashboard snapshot'larındaki `sources` alanı), open-admin-data için CC BY 4.0 atfı korunur.
