# Google Play — Data Safety Formu (Veri Güvenliği) Doldurma Rehberi

Play Console → **App content → Data safety**. Aşağıdaki cevaplar bu sürümün gerçek davranışına (reklamsız, anonim kullanımda veri toplamayan, isteğe bağlı Google girişli) göredir.

## Veri toplama ve paylaşma özeti

| Soru | Cevap | Gerekçe |
| :--- | :--- | :--- |
| Uygulama kullanıcı verisi topluyor mu? | **Evet** (yalnızca isteğe bağlı Google girişi yapıldığında) | Firebase Auth kimliği + favoriler + alarmlar + opsiyonel FCM token |
| Veriler üçüncü taraflarla paylaşılıyor mu? | **Hayır** | Google (Firebase) yalnızca **hizmet sağlayıcı** olarak veri işler; reklam/analitik/pazarlama amaçlı paylaşım yok |
| Veriler reklam/pazarlama amacıyla kullanılıyor mu? | **Hayır** | `ADS_ENABLED=false`; reklam SDK'sı başlatılmaz |
| Veriler transferde şifreli mi? | **Evet** | Yalnızca HTTPS/TLS; `usesCleartextTraffic=false`, `network_security_config.xml` |
| Kullanıcı veri silmeyi talep edebilir mi? | **Evet** | GitHub Issues üzerinden talep; ayrıca cihazda uygulamayı kaldırınca yerel veriler silinir |
| Çocuklara yönelik mi? | **Hayır** | Hedef kitle 18+ |

## Toplanan veri türleri (Play kategorileri)

| Kategori / tür | Toplanıyor | Paylaşılıyor | Zorunlu mu? | Amaç | Not |
| :--- | :---: | :---: | :---: | :--- | :--- |
| **Kişisel bilgiler → E-posta adresi** | Evet | Hayır | Hayır (isteğe bağlı) | Hesap yönetimi / uygulama işlevi | Google Sign-In sonrası Firebase UID + e-posta + görünen ad |
| **Kişisel bilgiler → Ad** | Evet | Hayır | Hayır (isteğe bağlı) | Hesap yönetimi | Google profil görünen adı (varsa) |
| **Uygulama etkinliği → Diğer uygulama içi eylemler** | Evet | Hayır | Hayır (isteğe bağlı) | Uygulama işlevi | Kullanıcının kaydettiği favoriler ve alarm kuralları |
| **Cihaz veya diğer kimlikler → Cihaz veya diğer kimlikler** | Evet | Hayır | Hayır (isteğe bağlı) | Uygulama işlevi (bildirim) | Yalnızca push etkinleştirilirse FCM cihaz token'ı |
| Konum | Hayır | — | — | — | Konum izni istenmez |
| Finansal bilgiler | Hayır | — | — | — | Ödeme/abonelik yok; portföy simülatörü yalnızca cihazda/sunucuda anlık hesaplama, kullanıcıya bağlanmaz |
| Sağlık / fitness, mesajlar, fotoğraflar, kişiler, takvim, ses | Hayır | — | — | — | Erişim yok |
| Reklam kimliği (AAID) | Hayır | — | — | — | Reklamlar kapalı; AdMob'un getirdiği `com.google.android.gms.permission.AD_ID` izni manifest birleştirmede `tools:node="remove"` ile kaldırılmıştır. Play Services'ın eklediği `ACCESS_ADSERVICES_*` imza düzeyi izinleri reklam SDK'sı başlatılmadığı için veri toplamaz |

> **Önemli:** Anonim kullanımda hiçbir veri toplanmaz. Formda "Veri toplama isteğe bağlıdır" (Veri toplama isteğe bağlı) seçeneği işaretlenir; silme talebi seçeneği "Evet" olarak işaretlenir ve gizlilik URL'si verilir.

## Güvenlik uygulamaları
- Veriler aktarımda şifrelenir: **Evet**
- Kullanıcı veri silmeyi talep edebilir: **Evet** (`https://github.com/jenjenrosso/turkiye-enerji-gunlugu/issues`)
- Bağımsız olarak doğrulanmış güvenlik standartları (örn. MASA): **Hayır** (bireysel geliştirici)
- Veriler silinmeden önce saklanır mı?: **Hayır** — silme talebi işlendiğinde hesap verileri kaldırılır; cihazdaki yerel veriler uygulama kaldırılınca silinir.

## Play Console'da tıklama sırası
1. **Data safety → Get started** → "Does your app collect or share any of the required user data types?" → **Yes**.
2. "Is all of the user data collected by your app encrypted in transit?" → **Yes**.
3. "Do you provide a way for users to request that their data is deleted?" → **Yes** → URL yukarıdaki GitHub Issues adresi.
4. "Is data collection optional?" → **Yes** (veri toplama isteğe bağlı).
5. Veri türleri: yalnızca yukarıdaki 4 türü seçin: E-posta adresi, Ad, Diğer uygulama içi eylemler, Cihaz veya diğer kimlikler.
   - Her biri için: Collected = **Yes**, Shared = **No**, Processed ephemerally = No,
     Purpose = **App functionality** (+ e-posta/ad için **Account management**),
     Required or optional = **Optional** (kullanıcı giriş yapmayı seçerse).
6. Kaydet ve özet ekranını kontrol et (toplam 4 tür).

## Gelecekte reklam eklenirse yapılacak güncellemeler
- AdMob SDK başlatılmadan önce Play Console'da "Reklam içerir" işaretlenir; Data Safety'de **Cihaz veya diğer kimlikler → Reklam kimliği** ve **Uygulama etkinliği** türleri eklenir.
- Hava sağlayıcısı mutlaka ticari kullanıma uygun olmalıdır (`WEATHER_PROVIDER=open_data_grib` / `met_norway`, `ADS_ENABLED=true`). Backend `ADS_ENABLED=true` + `open_meteo_free` kombinasyonunu reddeder.
- Gizlilik politikası (docs/privacy.html) reklam bölümüyle güncellenir ve Play Console'daki URL aynı kalır.
