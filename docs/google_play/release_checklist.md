# Yayın Kontrol Listesi — Enerji Radar TR v1.0.0

## 1. Kod ve test
- [x] Backend: `ruff check app tests scripts alembic` temiz, `pytest` tümü geçiyor (143+ test; SQLite + fakeredis).
- [x] Backend: `alembic upgrade head --sql` PostgreSQL DDL üretiyor (0001–0003).
- [x] Mobil: `flutter analyze` temiz (0 sorun).
- [x] Mobil: `flutter test` tümü geçiyor (repository + widget + demo akışları).
- [x] Demo veri paketi güncel: `backend/scripts/export_demo_assets.py` → `mobile/assets/demo/` (232 dosya, ~2 MB).
- [x] Lisans guard testi: `ADS_ENABLED=true` + `open_meteo_free` reddediliyor.

## 2. Derleme
- [ ] `flutter build appbundle --release --build-name 1.0.0 --build-number 1` (Play için AAB, upload key ile imli).
- [ ] `flutter build apk --release` (sideload/APK paylaşımı; `releases/enerji-radar-tr-v1.0.0.apk`).
- [ ] Sürüm notları `CHANGELOG` / Play "What's new" girildi.
- [ ] `applicationId` doğru: `tr.enerjiradar.enerji_radar`; `versionName=1.0.0`, `versionCode=1`.
- [ ] İmza doğrulandı: `apksigner verify --print-certs <apk>` (Play AAB upload key ile).
- [ ] `usesCleartextTraffic=false` ve `network_security_config.xml` aktif; INTERNET + POST_NOTIFICATIONS dışında izin yok.

## 3. Play Console içerik formları
- [ ] Mağaza kaydı: `store_listing_tr.md` (+ isteğe bağlı `store_listing_en.md`).
- [ ] Kısa açıklama ≤ 80, tam açıklama ≤ 4000 karakter.
- [ ] Uygulama ikonu 512×512 (`mobile/assets/branding/app_icon_512.png`), feature graphic 1024×500, en az 2 telefon ekran görüntüsü (öneri: 6).
- [ ] Gizlilik politikası URL'si erişilebilir: `https://jenjenrosso.github.io/turkiye-enerji-gunlugu/privacy.html` (GitHub Pages `/docs`).
- [ ] Data Safety formu `data_safety.md`'ye göre dolduruldu.
- [ ] İçerik derecelendirmesi anketi tamamlandı (PEGI 3 / Herkes; hedef kitle 18+).
- [ ] "Reklam içerir" = **Hayır** (ADS_ENABLED=false).
- [ ] App access: tüm içerik anonim erişilebilir; ek talimat yok.
- [ ] Uygulama erişilebilirliği / diğer beyanlar: finansal özellik yok, kullanıcı içeriği yok, konum yok.

## 4. Bireysel hesap 12 testçi süreci
- [ ] Closed testing track oluşturuldu, 12+ testçi e-posta listesi eklendi.
- [ ] Opt-in bağlantısı 12 testçiye gönderildi; en az 12 "opted-in" doğrulandı (`testing_12_testers.md`).
- [ ] 14 gün kesintisiz test tamamlandı; geri bildirimler toplandı ve kritik hatalar kapatıldı.
- [ ] Üretim erişimi başvurusu yapıldı (`review_notes.md` özetiyle).

## 5. Yayın sonrası
- [ ] Üretim tracks: 1.0.0 staged rollout (%20 → %100).
- [ ] `API_BASE_URL` ile canlı derleme yayımlandı mı? (Demo derlemesi mağazada "DEMO VERİSİ" rozetiyle çalışır; canlı veri için backend `.env` ve Firebase yapılandırması tamamlanıp yeni sürüm derlenmeli.)
- [ ] İzleme: `/health/ready`, Android vitals (ANR/crash) takibi.
- [ ] Yedekleme ve `pg_dump` cron görevi doğrulandı.
