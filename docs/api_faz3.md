# Enerji Radar TR — REST API (Faz 3 / v1)

Base URL: `https://<DOMAIN>/api/v1` · OpenAPI: `/openapi.json`, Swagger: `/docs`, ReDoc: `/redoc`.

- Piyasa, santral, RİTM, hava, doğal gaz, baraj, tarife, Avrupa kıyas, GES (PVGIS) ve portföy uçları **anonim** ve ücretsizdir.
- Yalnızca `/api/v1/me/*` ve `/api/v1/auth/sync` uçları **Firebase ID token** ister: `Authorization: Bearer <idToken>` (Google Sign-In).
- Hata zarfı: `{"error": {"code": "...", "message": "...", "details": ...}}`.
- IP başına varsayılan hız sınırı: `240/minute` (`RATE_LIMIT_DEFAULT`); aşılırsa `429` + `Retry-After: 60`. Sağlık uçları muaftır.
- Sık okunan yanıtlar Redis'te kısa süre önbelleklenir (dashboard 60 sn, hava 10 dk, legal 1 saat, GES 24 saat).
- Tüm zaman damgaları UTC ISO-8601 (`Z` / `+00:00`); uygulama kullanıcıya Europe/Istanbul (UTC+3) olarak gösterir.

## Genel / Meta / Sağlık

| Metot | Yol | Açıklama |
| :--- | :--- | :--- |
| GET | `/health` | Liveness (bağımlılıklara dokunmaz) |
| GET | `/health/ready` | PostgreSQL + Redis readiness |
| GET | `/api/v1/meta/legal` | Feragatname, bağımsızlık beyanı, kaynak listesi, veri gecikmeleri, hava lisansları, gizlilik URL'si, minimum sürüm |

## Piyasa

| Metot | Yol | Parametreler | Açıklama |
| :--- | :--- | :--- | :--- |
| GET | `/dashboard/summary` | — | Güncel PTF (TL/USD/EUR), SMF, sistem yönü, GİP AOF, YAL/YAT, son kesinleşen saat, yarınki PTF özeti, piyasa yön sinyali, gerçek zamanlı üretim karması, tüketim, tazelik, kaynaklar |
| GET | `/markets/prices` | `start`, `end` (YYYY-MM-DD, TR günü; varsayılan son 48 saat; aralık ≤ 31 gün) | Saatlik PTF/SMF/GİP AOF/YAL/YAT/dengesizlik fiyatları. Gelecekteki yayımlanmış PTF satırlarında SMF/dengesizlik `null` olur |
| GET | `/markets/generation` | `data_type=realtime\|uevm` (varsayılan `realtime`), `start`, `end` | Kaynak bazlı saatlik üretim + tüketim/yük tahmini/UECM. `realtime` = lisanslı SCADA (~1–2 saat gecikmeli, lisanssız hariç); `uevm` = kesinleşmiş aylık üretim (lisanssız dahil, ay kapanışında kesinleşir) |

## Santraller ve Şirketler

| Metot | Yol | Parametreler | Açıklama |
| :--- | :--- | :--- | :--- |
| GET | `/plants` | `q`, `fuel_type`, `province_id`, `organization`, `is_yekdem`, `has_active_outage`, `sort` (`generation_desc\|cf_desc\|operational_mw_desc\|name_asc`), `period` (`24h\|7d\|30d`), `page`, `page_size` (≤100) | Santral listesi: üretim, kapasite faktörü (payda EPDK işletmedeki güç, %0–105), EAK kullanımı, aktif PMS arıza MW |
| GET | `/plants/leaderboard` | `period`, `fuel_type`, `limit` | Üretim liderlik tablosu |
| GET | `/plants/{plant_id}` | `range` (`24h\|7d\|30d`) | Santral detayı: özet, saatlik seri (üretim, KGÜP, AIC, KF, EAK kullanımı, KGÜP sapması), PMS arızaları, 48 saatlik hava özeti, etiketler |
| GET | `/organizations/leaderboard` | `range`, `limit` | Şirket bazında üretim/kapasite/KF sıralaması |

## Rüzgar, Hava ve Güneş

| Metot | Yol | Parametreler | Açıklama |
| :--- | :--- | :--- | :--- |
| GET | `/wind/ritm` | `range` (`24h\|72h`) | 10 dk çözünürlüklü RİTM rüzgar tahmini (P5/P25/P75/P95) + son gerçekleşen |
| GET | `/weather/provinces` | — | 81 il için anlık 100 m rüzgar, rejim, 24s zirve, GHI, potansiyel endeksi, kurulu rüzgar/güneş gücü, model çalıştırma |
| GET | `/weather/locations/{province\|district}/{id}` | `hours` (1–240) | Saatlik tahmin: 10/80/100/120 m rüzgar, yön, hamle, GHI, sıcaklık, rejim; fırtına uyarısı. Öncelikli bölgelerde önceden senkron; diğer ilçelerde istek üzerine sağlayıcıdan çekilip önbelleklenir |
| GET | `/solar/yield/{province\|district}/{id}` | — | 1 MW GES için PVGIS v5.2 yıllık/aylık üretim (kWh/kWp, GWh), optimum eğim/azimut; 24 saat cache |
| POST | `/portfolio/simulate` | gövde: `positions[]`, `imbalance_penalty_factor` | Tahmini günlük enerji geliri + dengesizlik maliyeti (PTF/SMF son 24 saat ortalaması, YEKDEM için YEKBED). Yatırım tavsiyesi değildir |

## Makro

| Metot | Yol | Parametreler | Açıklama |
| :--- | :--- | :--- | :--- |
| GET | `/gas/summary` | `days` (1–180, varsayılan 30) | Günlük GRF TL/USD, işlem hacmi, giriş/çıkış, net akış, depolama stoku |
| GET | `/dams/summary` | — | Son tarihli baraj aktif doluluk oranları, yıllık değişim (puan), giriş debisi, enerji eşdeğeri |
| GET | `/tariffs` | `consumer_group` (opsiyonel) | EPDK perakende tarifeleri (kr/kWh, KDV hariç) + güncel/geçmiş YEKBED |
| GET | `/europe/comparison` | `days` (1–30, varsayılan 7) | TR (€/MWh, TCMB kuru), GR, BG, DE-LU gün öncesi fiyatları, TR→GR/BG fiziksel akışlar (pozitif = ihracat), ortalamalar ve güncel makaslar |

## Kimlik, Favoriler ve Alarmlar (Firebase ID token zorunlu)

| Metot | Yol | Açıklama |
| :--- | :--- | :--- |
| POST | `/auth/sync` | Kullanıcıyı Firebase UID ile upsert eder; opsiyonel `fcm_token` ve `display_name` günceller |
| GET | `/me/favorites` | Favoriler (plant / province / district adlarıyla) |
| POST | `/me/favorites` | `{"entity_type": "plant\|province\|district", "entity_id": 123}` — idempotent |
| DELETE | `/me/favorites/{entity_type}/{entity_id}` | Favori sil |
| GET | `/me/alerts` | Alarm kuralları (etiketleriyle) |
| POST | `/me/alerts` | Kural oluştur |
| PATCH | `/me/alerts/{id}` | `is_enabled`, `threshold_value`, `operator`, `target_id` güncelle (sahiplik kontrolü) |
| DELETE | `/me/alerts/{id}` | Kural sil (sahiplik kontrolü) |

### Alarm türleri

| `alert_type` | Gerekli alanlar | Koşul |
| :--- | :--- | :--- |
| `ptf_tomorrow_published` | — | Yarınki PTF ilk kez yayımlandığında (14:00 TRT civarı) |
| `ptf_threshold` | `threshold_value` (>0), `operator` (`gt\|gte\|lt\|lte`) | Son PTF eşiği karşıladığında |
| `smf_threshold` | `threshold_value` (>0), `operator` | Son SMF eşiği karşıladığında |
| `plant_pms_outage` | `target_id` = santral id (`target_type=plant`) | Santral için yeni aktif PMS arıza/bakım duyurusu |
| `wind_threshold` | `target_id` + `target_type=province\|district`, `threshold_value` (m/s) | 100 m rüzgar eşiği aştığında veya fırtına/cut-out rejiminde |

- Değerlendirme `alerts` ETL göreviyle periyodik çalışır; `(alert_id, dedupe_key)` tekilliği ve `ALERTS_COOLDOWN_HOURS` (varsayılan 6 saat) ile tekrar bildirim engellenir.
- FCM gönderimi `FCM_ENABLED=true` + `FIREBASE_CREDENTIALS_FILE` gerektirir; aksi halde alarmlar `alert_logs`'a yazılır, push atlanır.

## Hız Sınırı ve Demo / Çevrimdışı Mod

- `429` yanıtı: `{"error": {"code": "rate_limited", "message": "İstek hızı sınırı aşıldı..."}}` + `Retry-After`.
- Mobil uygulama `API_BASE_URL` derleme değişkeni boş bırakıldığında (varsayılan) tamamen çevrimdışı **demo verisi** ile çalışır; `API_BASE_URL` verilse bile ağ hatasında otomatik olarak demo paketine düşer ve üstte "DEMO VERİSİ" rozeti gösterir. Demo paketi `backend/scripts/export_demo_assets.py` ile deterministik mock ETL'den üretilir.
