# Canlı Veri ile APK Derleme — Adım Adım Rehber

Uygulama normalde `API_BASE_URL` verilmeden derlenirse **demo/çevrimdışı** çalışır (üstte "DEMO VERİSİ" rozeti). Canlı veri için tek gereken, uygulamanın bağlanacağı **HTTPS adresli çalışan bir backend** ve bu adresin derlemeye `--dart-define=API_BASE_URL=...` olarak verilmesidir.

> Önemli: EPİAŞ, TCMB, ENTSO-E, hava sağlayıcıları gibi kaynaklara **uygulama değil, backend** bağlanır. Telefondaki uygulama yalnızca sizin API adresinizle konuşur. Bu yüzden EPİAŞ şifresi gibi gizli bilgileri `dart-define` içine **koymayın**; onlar backend `.env` dosyasında kalır.

---

## Adım 0 — Önce çalışan bir API adresi hazırlayın

### A) Kalıcı yayın (önerilen)
[`deploy_zero_cost.md`](deploy_zero_cost.md) rehberini izleyin:
1. Oracle Cloud Always Free VM + Docker Compose (`backend/docker-compose.yml`) + Caddy/HTTPS.
2. Cloudflare DNS'te `api.alanadiniz.com` A kaydı → VM IP (proxy açık, SSL Full strict).
3. `backend/.env`: `DOMAIN=api.alanadiniz.com`, `POSTGRES_PASSWORD`, `EPIAS_USERNAME/PASSWORD`, `TCMB_EVDS_API_KEY`, `ENTSOE_API_KEY` (ikisi opsiyonel), `WEATHER_PROVIDER` vb.
   - Reklam düşünmüyorsanız: `ADS_ENABLED=false`.
   - Reklam açacaksanız lisans kuralı: `ADS_ENABLED=true` yalnızca `WEATHER_PROVIDER=open_data_grib` veya `met_norway` ile.
4. `docker compose up -d --build` → `migrate` + `api` + `caddy` ayağa kalkar, APScheduler verileri toplamaya başlar.
5. **Kontrol:** Telefon tarayıcısından açın:
   - `https://api.alanadiniz.com/health/ready` → `{"status":"ok", ...}` dönmeli.
   - `https://api.alanadiniz.com/api/v1/dashboard/summary` → dolu bir JSON dönmeli (boş/0 ise ETL görevleri henüz çalışmamış veya EPİAŞ bilgileri eksik olabilir; `docker compose logs api` bakın).

### B) Sadece deneme için geçici adres (kurulumla uğraşmadan)
Bilgisayarınızda backend'i çalıştırıp geçici bir HTTPS tüneli açabilirsiniz:
```powershell
cd backend
$env:DATABASE_URL="sqlite+aiosqlite:///./demo.db"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.etl.seed_locations
.\.venv\Scripts\python.exe -m app.etl.jobs --mock --task all --days 1   # anahtar yoksa demo veri
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Başka bir terminalde Cloudflare Tunnel (ücretsiz, kurulum gerekmez):
```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```
Ekranda `https://rastgele-adi.trycloudflare.com` gibi bir adres çıkar. Bu adres bilgisayarınız açık olduğu sürece çalışır; kalıcı yayın için A seçeneğine geçin. (Kurumsal ağ dışarı tünele izin vermeyebilir.)

---

## Adım 1 — GitHub Actions ile canlı APK derleyin (önerilen yol)

Kolaylık eklendi: iş akışı artık `workflow_dispatch` girdileri alıyor.

1. GitHub'da repoyu açın: `https://github.com/jenjenrosso/turkiye-enerji-gunlugu`
2. **Actions** sekmesi → sol listede **“Android CI & Release APK”** → sağda **“Run workflow”**.
3. Formu doldurun:
   - **Use workflow from:** `Branch: main`
   - **api_base_url:** `https://api.alanadiniz.com` (sonda `/` olmadan, **https:// ile**; ör. tünel adresi `https://rastgele-adi.trycloudflare.com`)
   - **google_server_client_id:** boş bırakın (yalnızca Firebase ile Google girişi kurduysanız doldurun; aşağıdaki nota bakın)
4. **Run workflow** butonuna basın. İş akışı şunları yapar (~8–10 dk):
   - `flutter analyze` + `flutter test`
   - `flutter build apk --release --dart-define=API_BASE_URL=<adresiniz>`
   - `flutter build appbundle --release ...` (AAB)
   - APK'yı `releases/enerji-radar-tr-v1.0.0-live.apk` olarak repoya commit eder.
5. Yeşil tik gelince APK'yı indirin:
   - **Repo içinden:** `releases/enerji-radar-tr-v1.0.0-live.apk` (yanında `.sha256` dosyası var)
     `https://github.com/jenjenrosso/turkiye-enerji-gunlugu/blob/main/releases/enerji-radar-tr-v1.0.0-live.apk`
   - veya Actions çalışmasının altındaki **Artifacts → enerji-radar-tr-v1.0.0-live-apk**.
   - Dosyayı telefona indirip açın; Android “bilinmeyen kaynaklardan yükleme” izni isterse bu APK için izin verin.
6. Uygulamayı açın: sağ üstte yeşil **CANLI** rozeti görünmeli. Eğer **DEMO VERİSİ** görünüyorsa uygulama API'ye ulaşamamış ve otomatik demo moduna düşmüştür → Adım 4'e bakın.

> Notlar:
> - `api_base_url` boş bırakılırsa eski davranış aynen çalışır: demo derlemesi üretilir ve `releases/enerji-radar-tr-v1.0.0.apk` dosyası güncellenir. Canlı derleme ayrı dosya adı (`-live`) kullandığı için demo APK'sını bozmaz.
> - Bu APK'lar CI'da **debug anahtarıyla** imzalanır (sideload/paylaşım için yeterli). Google Play'e yüklemek için kendi **upload key**'inizle imzalanmış AAB gerekir (`mobile/README.md` → Release imzalama).
> - Sürüm numarasını büyütmek için `.github/workflows/android-ci.yml` içindeki `--build-name 1.0.0 --build-number 1` değerlerini değiştirin (ör. `1.0.1` / `2`).

---

## Adım 2 — (Alternatif) Kendi bilgisayarınızda canlı APK derleme

Bu makinede kurumsal güvenlik duvarı Gradle dağıtımını (`gradle-9.5.0-*.zip`) engellediği için derleme GitHub Actions'ta yapıldı. Yine de kendi bilgisayarınızda denemek isterseniz:

1. **JDK 21** gerekir (AGP 9.3.1'in lint adımı JDK 17'de `NoSuchMethodError` veriyor; JDK 21 kurun ve `JAVA_HOME` olarak ayarlayın).
2. Android SDK (`ANDROID_HOME`) ve Flutter 3.50.3 PATH'te olmalı; Flutter'a SDK'yı tanıtın: `flutter config --android-sdk <SDK yolu>`.
3. Gradle'ın engellenmediği bir ağdaysanız (ev/ofis dışı vb.) doğrudan derleyin:
   ```powershell
   cd mobile
   flutter pub get
   flutter build apk --release --dart-define=API_BASE_URL=https://api.alanadiniz.com
   ```
   Çıktı: `mobile/build/app/outputs/flutter-apk/app-release.apk`
4. Proxy/engel nedeniyle Gradle indirilemiyorsa GitHub Actions yolunu (Adım 1) kullanın; en pratik ve tekrarlanabilir yöntem budur.

İsteğe bağlı ek parametreler:
```powershell
flutter build apk --release `
  --dart-define=API_BASE_URL=https://api.alanadiniz.com `
  --dart-define=ADS_ENABLED=true `
  --dart-define=ADMOB_BANNER_UNIT_ID=ca-app-pub-XXXX/YYYY `
  --dart-define=GOOGLE_SERVER_CLIENT_ID=xxxxx.apps.googleusercontent.com
```

---

## Adım 3 — Backend'in canlı veri üretmesi için `.env` kontrol listesi

Canlı APK'nın gösterdiği veriler backend'in topladığı verilerdir. En az kontrol edilmesi gerekenler:

| Değişken | Açıklama |
| :--- | :--- |
| `DOMAIN` / `ACME_EMAIL` | HTTPS alan adınız ve Let's Encrypt e-postası |
| `EPIAS_USERNAME` / `EPIAS_PASSWORD` | EPİAŞ Şeffaflık Platformu hesabı (ptf/smf/üretim/tüketim/pms/ritm/baraj/gaz) |
| `EPIAS_RATE_LIMIT_PER_SECOND` / `EPIAS_MAX_CONCURRENCY` | Varsayılan `5` / `4` (EPİAŞ sınırlarına saygılı) |
| `TCMB_EVDS_API_KEY` | EVDS kurları (PTF USD/EUR çevrimi için) |
| `ENTSOE_API_KEY` | Avrupa fiyatları ve sınır akışları (yoksa bu bölüm boş kalır) |
| `WEATHER_PROVIDER` | `open_data_grib` (ECMWF Open Data, CC BY 4.0), `met_norway` veya `open_meteo_free` (reklamsızsa) |
| `ADS_ENABLED` | Varsayılan `false`. `true` ise `WEATHER_PROVIDER=open_meteo_free` olamaz (uygulama açılışta reddeder) |
| `FIREBASE_PROJECT_ID` / `FIREBASE_CREDENTIALS_FILE` / `FCM_ENABLED` | Google girişi ve push için (opsiyonel) |

İlk verinin gelmesi için `migrate` + `api` açıldıktan sonra ETL görevlerinin çalışmasını bekleyin veya elle tetikleyin:
```bash
docker compose exec api python -m app.etl.jobs --task all
```
Ardından `https://api.alanadiniz.com/api/v1/dashboard/summary` çıktısında `ptf_try` gibi alanların dolu olduğunu kontrol edin.

---

## Adım 4 — Sorun giderme

| Belirti | Olası neden / çözüm |
| :--- | :--- |
| APK açılınca üstte **DEMO VERİSİ** görünüyor | Uygulama API'ye ulaşamadı. Telefon tarayıcısında `https://api.alanadiniz.com/api/v1/meta/legal` açılıyor mu? HTTPS sertifikası geçerli mi? Cloudflare proxy + DNS doğru mu? API URL'de yazım hatası var mı? |
| Canlı rozet var ama değerler boş/0 | Backend ETL'i çalışmamış veya EPİAŞ/TCMB/ENTSO-E anahtarları eksik. `docker compose logs api` ve `python -m app.etl.jobs --task all` çalıştırın. |
| Actions'da “api_base_url https:// ile baslamali” hatası | URL'yi `https://` ile yazın; `http://` kabul edilmez (uygulama cleartext trafiği engeller). |
| Actions build başarısız | Log'u açın; workflow JDK 21 kullanıyor. Yerel derlemede JDK 17 kullanıyorsanız lint hatası alırsınız. |
| APK telefona yüklenmiyor | “Bilinmeyen kaynaklardan yükleme” iznini verin; eski bir aynı paket yüklüyse kaldırıp tekrar deneyin. |
| Google ile Giriş / push çalışmıyor | Bu derlemede Firebase yapılandırılmadıkça giriş ve bulut senkronizasyonu kapalıdır; uygulama anonim çalışır, favori/alarmlar cihazda kalır. Aşağıya bakın. |

---

## Adım 5 — Firebase (Google ile giriş + push) — isteğe bağlı, ayrı kurulum

Canlı piyasa/hava/makro verileri **Firebase olmadan** çalışır. Firebase yalnızca şunlar için gerekir: Google hesabıyla giriş, favorilerin/alarmların hesaplar arası bulut senkronizasyonu ve FCM anlık bildirimleri.

Bunu etkinleştirmek için `API_BASE_URL`'den fazlası gerekir:
1. Firebase Console'da proje + Android uygulaması (`tr.enerjiradar.enerji_radar`) oluşturun; imza parmak izlerini (SHA-1/SHA-256) ekleyin; `google-services.json` indirin.
2. `google-services.json` dosyasını repoya **koymayın** (gitignore'da). CI'a GitHub Secrets üzerinden base64 olarak ekleyip workflow'da `mobile/android/app/google-services.json` konumuna çözecek bir adım eklemek gerekir.
3. `android/settings.gradle.kts` + `android/app/build.gradle.kts` içine Google Services Gradle eklentisini (`com.google.gms.google-services`) ekleyin; `mobile/README.md`'deki nota bakın.
4. Web client ID'yi Adım 1'deki `google_server_client_id` alanına yazın (ör. `xxxxx.apps.googleusercontent.com`).
5. Backend `.env`: `FIREBASE_PROJECT_ID`, `FIREBASE_CREDENTIALS_FILE` (servis hesabı JSON'u, VM'de `/opt/secrets/firebase.json`), `FCM_ENABLED=true`; compose override ile dosyayı `/run/secrets/firebase-service-account.json` olarak bağlayın (`deploy_zero_cost.md` bölüm 3).

Bu adımlar yapılmadıkça canlı APK'da "Google ile Giriş Yap" butonu açıklayıcı bir mesaj gösterir, uygulama çökmez; favoriler ve alarm kuralları cihazda çalışmaya devam eder.
