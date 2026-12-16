# Dokümantasyon

| Belge | İçerik | Durum |
| :--- | :--- | :---: |
| [`veri_kaynaklari_seed.md`](veri_kaynaklari_seed.md) | 81 il / 973 ilçe seed verisinin kaynakları, lisansları, eşleştirme yöntemi, düzeltmeler, öncelikli enerji bölgeleri ve örnek EPDK/tarife dosyaları | ✅ Faz 0–1 |
| [`etl_faz1.md`](etl_faz1.md) | EPİAŞ v2 istemcisi (CAS TGT + Redis + rate-limit), ETL görevleri, CLI/mock modu, zamanlayıcı, KF/EAK/Piyasa Yön Sinyali, EPDK importer, TCMB/ENTSO-E, R2 snapshot ve `0002_phase1_etl` migrasyonu | ✅ Faz 1 |
| [`api_faz3.md`](api_faz3.md) | `/api/v1` REST API sözleşmeleri: piyasa, santral, RİTM, hava, PVGIS GES, portföy, makro, auth/favori/alarm, hata zarfı, rate limit, demo/çevrimdışı davranış | ✅ Faz 3 & 7 |
| [`canli_apk_rehberi.md`](canli_apk_rehberi.md) | Çalışan API adresi hazırlama, GitHub Actions ekranından `API_BASE_URL` girerek canlı APK derleme, kurulum, sorun giderme ve isteğe bağlı Firebase kurulumu | ✅ |
| [`deploy_zero_cost.md`](deploy_zero_cost.md) | Oracle Cloud Always Free ARM VM + Docker Compose/Caddy + Cloudflare + Firebase + GitHub Pages ile $0/ay üretim kurulumu, izleme ve yedekleme | ✅ Faz 6 |
| [`privacy.html`](privacy.html) | Yayınlanan gizlilik politikası (GitHub Pages: `/privacy.html`) | ✅ Faz 6 |
| [`google_play/`](google_play/) | Mağaza metinleri ([TR](google_play/store_listing_tr.md) / [EN](google_play/store_listing_en.md)), [Data Safety](google_play/data_safety.md), [12 testçi / 14 gün kapalı test planı](google_play/testing_12_testers.md), [inceleme notları](google_play/review_notes.md), [yayın kontrol listesi](google_play/release_checklist.md) | ✅ Faz 6 |

## Hızlı bağlantılar

- API dokümantasyonu (canlı): `https://<DOMAIN>/docs` · OpenAPI: `https://<DOMAIN>/openapi.json`
- Mobil uygulama README: [`../mobile/README.md`](../mobile/README.md)
- Backend ortam değişkenleri: [`../backend/.env.example`](../backend/.env.example)
- Faz 7 (v2.0) modülleri: `backend/app/ml/` (LightGBM rüzgar güç eğrisi modeli + walk-forward doğrulama), `backend/app/etl/pvgis_client.py` (PVGIS), `backend/app/services/portfolio.py` (portföy simülatörü) ve `backend/tests/test_ml.py`.
