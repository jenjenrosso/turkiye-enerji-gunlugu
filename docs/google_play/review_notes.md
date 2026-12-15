# Google Play İnceleme Notları (Review Notes) — Enerji Radar TR

Play Console → **App content → App access** ve inceleme ekibine iletilecek notlar.

## Erişim
- **Tüm veriler anonim/ücretsizdir.** İnceleme ekibinin uygulamayı tam olarak değerlendirmesi için herhangi bir giriş bilgisi gerekmez.
- Google ile giriş isteğe bağlıdır ve yalnızca favori/alarm senkronizasyonu içindir. İnceleme sırasında giriş yapılmasına gerek yoktur.
- Bu sürümde reklam yoktur, uygulama içi satın alma yoktur, dış ödeme yönlendirmesi yoktur.

## Uygulama davranışı
- Uygulama açılışta **çevrimdışı demo veri paketi** ile çalışır (üstte "DEMO VERİSİ" rozeti). Bu, inceleme sırasında sunucu erişimi gerekmeden tüm ekranların gezilmesini sağlar. Demo veriler `--mock` ETL ile üretilmiş deterministik örneklerdir; gerçek piyasa verisi olduğu iddia edilmez.
- Canlı API derleme sırasında `API_BASE_URL` ile etkinleştirilir; ağ yoksa/erişilemezse uygulama otomatik olarak demo moduna düşer ve rozet görünür.
- Konum izni istenmez; kamera, mikrofona erişim yoktur. Yalnızca `INTERNET` ve Android 13+ için `POST_NOTIFICATIONS` izinleri vardır.
- Bildirim izni yalnızca kullanıcı Profil ekranında "Etkinleştir"e bastığında istenir; FCM yapılandırılmamışsa açıklayıcı bir mesaj gösterilir.
- Uygulama içi web görünümü yoktur; oturum açma için harici tarayıcı/Google Sign-In akışı kullanılır (yapılandırıldığında).

## Finansal içerik ve feragatname
- Uygulama yatırım tavsiyesi, alım-satım veya aracılık hizmeti sunmaz; herhangi bir finansal ürün satmaz.
- Panel, Yasal Uyarı ekranı ve mağaza açıklamasında "bağımsız analiz platformu — resmi kurumlarla bağlantılı değildir, yatırım tavsiyesi değildir" feragatnamesi açıkça yer alır.
- "Piyasa Yön Sinyali" olasılıksal gösterge olarak etiketlenmiştir; resmi SMF/sistem yönü olmadığı belirtilir.
- Veri kaynakları ve lisanslar (EPİAŞ kaynak gösterimi, EPDK, TCMB EVDS, ENTSO-E, ECMWF Open Data CC BY 4.0, MET Norway CC BY 4.0, Open-Meteo CC BY 4.0 — reklamsız sürüm, OpenStreetMap katkıcıları) uygulama içinde ve dokümantasyonda listelenmiştir.
- Uygulama hiçbir kamu kurumunun adını/kurumsal logosunu kullanmaz; resmi bir devlet uygulaması izlenimi vermez.

## Gizlilik
- Gizlilik politikası: `https://jenjenrosso.github.io/turkiye-enerji-gunlugu/privacy.html`
- Data Safety formu `docs/google_play/data_safety.md` ile uyumludur: reklam kimliği toplanmaz, konum toplanmaz, anonim kullanımda veri toplanmaz; Google giriş yalnızca isteğe bağlı hesap/e-posta + favori/alarm + FCM token'ı işler.

## İletişim
- Geliştirici e-postası Play Console hesabında doğrulanmıştır; hata/geri bildirim için GitHub Issues adresi uygulama içinde ve gizlilik sayfasında yer alır.
