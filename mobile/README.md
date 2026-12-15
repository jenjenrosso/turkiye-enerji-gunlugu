# Enerji Radar TR — Flutter Mobil Uygulama (Android)

Türkiye enerji piyasası için bağımsız analiz uygulaması. **5 sekme**: Panel, Santraller, Rüzgar (harita + RİTM), Makro (gaz, baraj, tarife, Avrupa, portföy), Profil (favoriler, alarmlar, giriş, yasal).

- Teknoloji: Flutter 3.50 (Dart 3.14), Riverpod 3, GoRouter 18, Dio, fl_chart, flutter_map (OpenStreetMap), SharedPreferences; isteğe bağlı Firebase Auth/FCM, Google Sign-In ve AdMob.
- Tamamen Türkçe arayüz, açık/koyu tema, Material 3.
- **Çevrimdışı demo modu**: `API_BASE_URL` verilmezse (varsayılan) uygulama `assets/demo/` altındaki deterministik demo paketiyle çalışır. Üstte "DEMO VERİSİ" rozeti ve açıklayıcı uyarı görünür. `API_BASE_URL` verilip ağ erişilemezse otomatik olarak demo moduna düşer.
- **Anonim kullanım**: Tüm veriler giriş gerektirmeden görüntülenir; favoriler ve alarmlar cihazda saklanır. Google ile giriş isteğe bağlıdır (Firebase yapılandırıldıysa `/api/v1/me/*` ile senkronize eder).
- **Reklamlar**: Varsayılan kapalı (`ADS_ENABLED=false`). Lisans kuralı: reklamlar yalnızca ticari kullanıma uygun hava sağlayıcısıyla (ECMWF Open Data / MET Norway) açılabilir; `open_meteo_free` ile yasaktır.

## Ekranlar

| Sekme | İçerik |
| :--- | :--- |
| **Panel** | PTF hero kartı (TL/USD/EUR, kesinleşti/geçici), SMF, sistem yönü, GİP AOF, YAL/YAT, yarınki PTF, olasılıksal piyasa yön sinyali + sürücüler, 48 saatlik PTF/SMF grafiği, gerçek zamanlı üretim karması, tüketim/yük tahmini, veri tazeliği, kaynaklar ve feragatname |
| **Santraller** | Arama, yakıt filtresi, dönem (24s/7g/30g), sıralama, YEKDEM/arıza filtreleri, favori kalbi; santral detayında üretim & KGÜP, kapasite faktörü & EAK kullanımı grafikleri, PMS arızaları, 48 saatlik hava, yöntem etiketleri. "Şirketler" segmenti ile organizasyon sıralaması |
| **Rüzgar** | 81 il için OpenStreetMap tabanlı rüzgar haritası (rejim rengi, potansiyel boyutu), il seçici, anlık rüzgar kartı, potansiyel sıralaması; RİTM sekmesinde 72 saatlik tahmin + P5–P95 bantları + gerçekleşen. İl/ilçe detayında saatlik rüzgar/GHI/sıcaklık grafikleri, fırtına uyarısı, tahmin tablosu ve PVGIS 1 MW GES yıllık üretim kartı (aylık bar grafik) |
| **Makro** | Doğal Gaz (GRF TL/USD, net akış, depolama, 30 günlük grafikler), Barajlar (doluluk, yıllık değişim, bar grafik), Tarifeler (EPDK grupları, YEKBED), Avrupa (TR/GR/BG/DE-LU fiyat karşılaştırması, makaslar, sınır akışları), Portföy (gelir & dengesizlik simülatörü) |
| **Profil** | Hesap kartı (misafir / Google), FCM bildirim kartı, favoriler (santral/il/ilçe ekleme), alarmlar (5 tür, aç/kapat/sil), reklam alanı (yalnız ADS_ENABLED=true), yasal uyarı & kaynaklar ekranı |

## Geliştirme

```bash
cd mobile
flutter pub get
flutter analyze
flutter test
flutter run                       # varsayılan: çevrimdışı demo verisi
flutter run --dart-define=API_BASE_URL=https://api.enerjiradar.example
```

Demo veri paketini yeniden üretmek için (backend klasöründe):

```bash
python scripts/export_demo_assets.py
```

> Not: `assets/demo/` alt klasörleri `pubspec.yaml` içinde tek tek listelenmelidir (`plants/`, `weather/provinces/`, `weather/districts/`, `solar/`).

## Derleme seçenekleri (`--dart-define`)

| Değişken | Varsayılan | Açıklama |
| :--- | :--- | :--- |
| `API_BASE_URL` | boş | Backend kök adresi (örn. `https://api.enerjiradar.example`). Boşsa demo modu |
| `FORCE_DEMO` | `false` | `true` ise API URL verilse bile demo paketi kullanılır |
| `ADS_ENABLED` | `false` | AdMob banner'ı etkinleştirir (lisans kuralına dikkat) |
| `ADMOB_BANNER_UNIT_ID` | Google test banner ID | AdMob banner birim kimliği |
| `GOOGLE_SERVER_CLIENT_ID` | boş | Google Sign-In Web client ID |

## Release imzalama

`android/key.properties` (gitignore'da) yoksa release derlemesi debug anahtarıyla imzalanır (sideload APK'lar için yeterlidir, **Play'e yüklenemez**). Play için:

```bash
keytool -genkeypair -v -keystore android/app/upload-keystore.jks -storetype PKCS12 \
  -keyalg RSA -keysize 2048 -validity 10000 -alias upload
cp android/key.properties.example android/key.properties   # storeFile/storePassword/keyAlias/keyPassword doldurun
flutter build appbundle --release                         # Play upload AAB
flutter build apk --release                               # sideload APK
```

Yerel depoda `android/app/enerji-radar-release.jks` ile imzalama için hazırlanmış `android/key.properties` bulunur (repoya **girmez**). Play Console'a yüklenecek AAB kendi upload anahtarınızla imzalanmalıdır.

## Firebase (isteğe bağlı)

1. Firebase projesinde `tr.enerjiradar.enerji_radar` Android uygulaması oluşturun; SHA-1/SHA-256 ekleyin.
2. `google-services.json` dosyasını `android/app/google-services.json` konumuna koyun (gitignore'da). Gradle eklentisi `com.google.gms.google-services` şu an uygulanmıyor; `Firebase.initializeApp()` çalışma anında `google-services.json` kaynakları olmadan başarısız olur ve uygulama otomatik olarak anonim moda düşer. Tam Firebase entegrasyonu için `android/settings.gradle.kts` ve `android/app/build.gradle.kts` içine Google Services eklentisini ekleyin (bkz. FlutterFire dokümantasyonu) ve derlemeye `--dart-define=GOOGLE_SERVER_CLIENT_ID=...` ekleyin.
3. Backend'de `FIREBASE_PROJECT_ID`, `FIREBASE_CREDENTIALS_FILE`, `FCM_ENABLED=true` ayarlayın.

## Android yapılandırması

- `applicationId`: `tr.enerjiradar.enerji_radar` · `minSdk 24` · `targetSdk/compileSdk`: Flutter varsayılanı (36).
- İzinler: `INTERNET`, `POST_NOTIFICATIONS` (Android 13+) ve eklentilerden gelen normal izinler (WAKE_LOCK, ACCESS_NETWORK_STATE, c2dm RECEIVE, Google Sign-In için biyometrik). Reklamsız sürümde `AD_ID` izni manifest birleştirmede kaldırılır. Konum/kamera/kişiler izni yoktur.
- `usesCleartextTraffic=false` + `res/xml/network_security_config.xml` (yalnızca HTTPS).
- AdMob uygulama kimliği manifest'te Google'ın resmi test kimliğidir (`ca-app-pub-3940256099942544~3347511713`); canlıda kendi AdMob kimliğinizle değiştirin.
- `android/allowBackup="false"` (yerel favori/alarm yedeklerinin bulut yedeğine taşınmaması için).

## Testler

- `test/repository_test.dart`: TR biçimlendirme, demo paketi sözleşme testleri (dashboard, santral filtre/detay, hava/RİTM/makro/PVGIS, favori çözümleme, portföy simülatörü).
- `test/widget_test.dart`: grafik çizim testi + uygulama akışları (Panel → Santraller arama → detay; Makro gaz & portföy; Profil yerel alarm oluşturma/kapatma).
- Asset yükleme testlerinde `rootBundle.clear()` kullanılır (test bölgeleri arası asset önbelleği izolasyonu).

## Yayın

- `releases/enerji-radar-tr-v1.0.0.apk` (GitHub Actions Android CI tarafından üretilir; demo/çevrimdışı varsayılan derleme).
- Play paketi: `../docs/google_play/`.
