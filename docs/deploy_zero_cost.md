# Faz 6 — $0/ay Üretim Yerleşimi (Oracle Cloud Always Free + Cloudflare + Firebase + GitHub)

Hedef: 81 il + 973 ilçe hava verisi, saatlik piyasa/üretim ETL'i, alarm motoru ve mobil uygulamayı **aylık 0 $** altyapı maliyetiyle yayında tutmak.

## Bileşenler ve ücretsiz katmanlar

| Bileşen | Seçim | Ücretsiz katman / not |
| :--- | :--- | :--- |
| Sunucu | Oracle Cloud **Always Free** Ampere A1 (ARM, 4 OCPU / 24 GB RAM'e kadar) + 200 GB blok depolama | 1 küçük VM (2 OCPU / 8 GB) tüm yığın için fazlasıyla yeterli |
| DNS / CDN / WAF | Cloudflare Free | Proxy (turuncu bulut) + Universal SSL + Bot Fight Mode |
| HTTPS | Caddy (VM üzerinde) | Let's Encrypt otomatik sertifika; Cloudflare SSL modu **Full (strict)** |
| Veritabanı + Redis | Docker Compose içinde PostgreSQL 16 + Redis 7 | Aynı VM, dışarıya port açılmaz |
| Snapshot CDN (opsiyonel) | Cloudflare R2 (10 GB depolama + 1 M sınıf A + 10 M sınıf B / ay ücretsiz) | `R2_ENABLED=true`; `dashboard.json`, `plants_leaderboard.json`, `ritm_latest.json` |
| Kimlik + Push | Firebase Auth (Google Sign-In, Spark) + FCM (Spark, sınırsız) | Ücretsiz; servis hesabı ile Admin SDK token doğrulama |
| Hava verisi | ECMWF Open Data (`open_data_grib`, CC BY 4.0) veya `met_norway` | `ADS_ENABLED=true` ise `open_meteo_free` yasak (lisans kuralı; kod guard'ı vardır) |
| Mobil dağıtım | GitHub Releases / `releases/` klasörü + Google Play (tek seferlik 25 $, aylık ücret yok) | Gizlilik politikası GitHub Pages (`docs/privacy.html`) |
| CI/CD | GitHub Actions | Public repoda ücretsiz: backend pytest + Android analyze/test/APK |

> Not: Google Play geliştirici hesabı tek seferlik **25 $** kayıt ücretidir; altyapı aylık işletme maliyeti 0 $'dır. Reklam geliri (AdMob) yalnızca ticari kullanıma uygun hava sağlayıcısı seçildiğinde açılabilir (`ADS_ENABLED=true` + `WEATHER_PROVIDER=open_data_grib` veya `met_norway`; backend açılışta ihlali reddeder).

## 1) VM ve Docker kurulumu (Oracle Always Free ARM)

1. Oracle Cloud konsolunda **Compute → Instances → Create instance**:
   - Image: Ubuntu 24.04 (aarch64), Shape: `VM.Standard.A1.Flex` (Always Free: 2 OCPU / 8 GB önerilir).
   - SSH anahtarını ekleyin; güvenlik listesinde yalnızca 22, 80, 443 portlarını açın.
2. Sunucuya bağlanıp Docker + Compose plugin + git kurun:

```bash
sudo apt-get update && sudo apt-get install -y git curl ca-certificates
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER && newgrp docker
```

3. Repoyu çekin ve yapılandırın:

```bash
git clone https://github.com/jenjenrosso/turkiye-enerji-gunlugu.git enerji-radar-tr
cd enerji-radar-tr/backend
cp .env.example .env
nano .env
```

Zorunlu/önerilen `.env` alanları:

```dotenv
APP_ENV=prod
DOMAIN=api.enerjiradar.example        # Cloudflare'de A kaydı → VM IP (proxy açık)
ACME_EMAIL=siz@example.com
POSTGRES_PASSWORD=<güçlü-rastgele-şifre>
ADS_ENABLED=false
WEATHER_PROVIDER=open_meteo_free      # gelir hedefleniyorsa: open_data_grib (ECMWF Open Data, CC BY 4.0)
EPIAS_USERNAME=<EPİAŞ hesabı>
EPIAS_PASSWORD=<EPİAŞ şifresi>
TCMB_EVDS_API_KEY=<EVDS anahtarı>
ENTSOE_API_KEY=<ENTSO-E anahtarı>
FIREBASE_PROJECT_ID=<firebase-proje-id>
# Firebase servis hesabı JSON'unu VM'de /opt/secrets/firebase.json olarak tutun (git'e girmez):
FIREBASE_CREDENTIALS_FILE=/run/secrets/firebase-service-account.json
FCM_ENABLED=true
FIREBASE_CERTS_URL=https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com
```

`docker-compose.yml`'e servis hesabı dosyasını salt-okunur bağlamak için (git'e girmeyen `docker-compose.override.yml`):

```yaml
services:
  api:
    volumes:
      - /opt/secrets/firebase.json:/run/secrets/firebase-service-account.json:ro
```

4. Başlatın:

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f api --tail=50
curl -fsS https://api.enerjiradar.example/health/ready
```

İlk açılışta `migrate` servisi `alembic upgrade head` (0001–0003) ve 81 il / 973 ilçe seed'ini çalıştırır. `api` konteyneri APScheduler ile tüm ETL görevlerini (RİTM 10 dk, PMS/DGP 15 dk, saatlik piyasa/üretim, 6 saatlik hava, günlük 14:15 ertesi gün PTF vb.) otomatik yürütür.

### Canlı veri öncesi doğrulama

```bash
docker compose exec api python -m app.etl.jobs --task markets --date 2026-12-15
docker compose exec api python -m app.etl.jobs --task weather
curl -fsS https://api.enerjiradar.example/api/v1/dashboard/summary | head -c 400
```

EPİAŞ/TCMB/ENTSO-E kimlik bilgileri yoksa uçlar boş döner; `--mock` yalnızca geliştirme/test içindir. Mobil uygulama varsayılan olarak demo paketiyle çalışır; canlı API için `--dart-define=API_BASE_URL=https://api.enerjiradar.example` ile derlenmelidir.

## 2) Cloudflare DNS + HTTPS

1. Alan adını Cloudflare'e ekleyin (ücretsiz plan).
2. `A` kaydı: `api` → VM IP, **Proxied**.
3. SSL/TLS → Overview: **Full (strict)**. Edge Certificates: Always Use HTTPS açık.
4. (Önerilir) Caching → Cache Rules: `/api/v1/weather/provinces`, `/api/v1/meta/legal`, `/api/v1/solar/*` için kısa edge cache (uygulama zaten Redis cache kullanır; edge cache opsiyoneldir). `/api/v1/me/*` ve `/api/v1/auth/*` için cache bypass kuralı ekleyin.
5. Caddy `DOMAIN=api.enerjiradar.example` ile Let's Encrypt sertifikasını HTTP-01 üzerinden otomatik alır (Cloudflare proxy arkasında çalışır).

## 3) Firebase (Auth + FCM)

1. [Firebase Console](https://console.firebase.google.com) → proje oluşturun (Spark, ücretsiz).
2. **Authentication → Sign-in method → Google**'ı etkinleştirin; destek e-postası seçin.
3. **Project settings → General → Your apps → Android** uygulaması ekleyin:
   - Android package name: `tr.enerjiradar.enerji_radar`
   - SHA-1 / SHA-256 parmak izleri: release keystore'unuzdan alın (`keytool -list -v -keystore ...`); Google Sign-In için zorunlu.
   - `google-services.json` dosyasını indirip `mobile/android/app/google-services.json` konumuna koyun (gitignore'da).
4. Google Sign-In için **Web client ID**'yi kopyalayın (Credentials → OAuth 2.0 Client IDs → Web client).
5. **Project settings → Service accounts → Generate new private key** → JSON'u VM'de `/opt/secrets/firebase.json` yapın.
6. Mobil derleme:

```bash
cd mobile
flutter build apk --release \
  --dart-define=API_BASE_URL=https://api.enerjiradar.example \
  --dart-define=GOOGLE_SERVER_CLIENT_ID=<web-client-id>.apps.googleusercontent.com
```

`google-services.json` yoksa uygulama çökmez: giriş ve push devre dışı kalır, uygulama anonim/çevrimdışı çalışmaya devam eder (demo derlemesi böyledir).

## 4) GitHub Pages — Gizlilik Politikası

Repo → Settings → Pages → Source: **Deploy from a branch** → Branch: `main`, klasör: `/docs`.
Yayın adresi: `https://jenjenrosso.github.io/turkiye-enerji-gunlugu/privacy.html` (bu adres backend varsayılanı ve Play başvurusuyla aynıdır).
`docs/.nojekyll` sayesinde statik dosyalar doğrudan sunulur.

## 5) İzleme, Yedekleme ve Güncelleme

- Sağlık: harici ücretsiz izleme (UptimeRobot / Better Stack ücretsiz plan) → `https://api.../health/ready` 5 dk aralıkla.
- Log: `docker compose logs api --tail=200`; hata bildirimleri için GitHub Issues.
- Yedek: günlük `pg_dump` → R2 (ücretsiz 10 GB) veya VM dışı disk:

```bash
docker compose exec -T db pg_dump -U enerji enerji_radar | gzip > /var/backups/enerji_$(date +%F).sql.gz
```

- Güncelleme: `git pull && docker compose up -d --build` (migrate servisi yeni Alembic sürümlerini uygular).
- Sunucu güvenliği: yalnızca 22/80/443 açık, `ufw` ile doğrulayın; `.env`, `key.properties`, `*.jks` ve servis hesabı JSON'ları asla repoya eklenmez.
- Kaynak koruma: Redis `maxmemory-policy allkeys-lru` ile yapılandırılmıştır; ETL rate limit'leri (`EPIAS_RATE_LIMIT_PER_SECOND`, `EPIAS_MAX_CONCURRENCY`) EPİAŞ kurallarına uyacak şekilde muhafazakârdır.

## 6) Maliyet özeti

| Kalem | Aylık |
| :--- | ---: |
| Oracle Always Free VM + blok depolama | 0 $ |
| Cloudflare DNS / proxy / R2 ücretsiz kota | 0 $ |
| Firebase Auth + FCM (Spark) | 0 $ |
| GitHub + Actions (public repo) | 0 $ |
| Let's Encrypt | 0 $ |
| **Toplam altyapı** | **0 $** |
| Google Play geliştirici kaydı (tek seferlik) | 25 $ |
