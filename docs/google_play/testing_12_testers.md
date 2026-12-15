# Google Play — Bireysel Geliştirici Hesabı için 12 Test Kullanıcısı Planı (Kapalı Test)

Google, 2023 sonrası açılan **bireysel (personal)** geliştirici hesaplarında üretim erişiminden önce uygulamanın **en az 12 test kullanıcısı tarafından 14 gün kesintisiz (opt-in) test edilmesini** ister. Bu dosya süreci ve test görevlerini özetler.

## Ön koşullar
1. Play Console'da uygulama oluşturuldu: paket adı `tr.enerjiradar.enerji_radar`, varsayılan dil Türkçe.
2. **Internal testing** yerine önce uygulama içerik formları dolduruldu: gizlilik URL'si, Data Safety, içerik derecelendirmesi, reklamlar = hayır, hedef kitle 18+.
3. Release AAB, **upload key** ile imzalandı: `flutter build appbundle --release` (bkz. `mobile/README.md` → Release Signing). Play App Signing açılır.
4. `docs/google_play/release_checklist.md` tamamlandı.

## 12 testçi nasıl bulunur?
- E-posta adresleri Google hesaplarına bağlı 12 kişi yeterlidir (aile, arkadaş, meslektaş — ancak aynı geliştirici hesabının kendi diğer hesapları sayılmaz).
- Play Console → **Testing → Closed testing** → **Create track**:
  - Test adı: `Kapalı Test 1.0`
  - Test kullanıcı listesi: 12–15 e-posta adresi (yedek 3 kişi ekleyin, biri bırakırsa 12'nin altına düşmeyin).
  - Ülke/bölge: Türkiye.
  - Test bağlantısı (opt-in URL) oluşturulduktan sonra 12 kişiye gönderilir.
- Her testçi bağlantıya gidip **"Testlere katıl"** (become a tester) der, uygulamayı Play'den indirir ve **14 gün boyunca uygulamayı silmeden** tutar.
- Play Console → Closed testing → **Testers** sayfasında "12 testers opted-in" sayacını takip edin. 14 gün dolmadan testçilerin opt-out olmaması gerekir.
- 14 gün sonunda **Apply for production access** formunu doldurun: test geri bildirimleri, çözülen sorunlar, uygulama özeti, ekran kaydı bağlantısı.

## Test görev listesi (her testçiye gönderilecek kısa yönerge)

1. Uygulamayı Play test bağlantısından indir ve aç. Üstteki **DEMO VERİSİ** rozetini gör (canlı API yayında değilse beklenen budur).
2. **Panel**: Güncel PTF, USD/EUR karşılığı, SMF, sistem yönü, yarınki PTF kartını kontrol et; "Piyasa Yön Sinyali" kartını oku; aşağı kaydırıp fiyat grafiğini ve üretim karmasını gör.
3. **Üretim Detayı**: Panel'deki "Kaynak Bazlı Üretim ve UEVM Karşılaştırması" butonuna bas; "Gerçek Zamanlı (SCADA)" ↔ "UEVM" geçişini dene.
4. **Santraller**: Arama kutusuna `Karaburun` yaz; santral kartını aç, üretim/KGÜP grafiğini, arıza kartını, hava tahmini kartını kontrol et; kalp ikonuna basıp favorilere ekle.
5. **Şirketler**: Üstteki segmentten "Şirketler" sekmesine geç, sıralamayı kontrol et.
6. **Rüzgar**: Haritada il seç (ör. İzmir), 100 m rüzgar kartını incele; "48 Saatlik Tahmin & GES" ekranında grafik metriklerini (Rüzgar / Güneş / Sıcaklık) değiştir; GES yıllık üretim kartını gör. "RİTM Tahmini" sekmesine geç.
7. **Makro**: Doğal Gaz, Barajlar, Tarifeler, Avrupa sekmelerini gez; **Portföy** sekmesinde bir pozisyon ekle, sil, dengesizlik katsayısını değiştirip "Yeniden Simüle Et"e bas.
8. **Profil**: Misafir kullanıcı olarak Favori Ekle (santral / il / ilçe) ve Alarm Oluştur (örn. "Yarınki PTF yayımlandığında" ve "PTF ≥ 3000 TL/MWh"). Alarmı aç/kapat, sil.
9. "Google ile Giriş Yap" butonuna bas: yapılandırma yoksa açıklayıcı mesaj çıkmalı (çökme olmamalı).
10. **Yasal Uyarı ve Kaynaklar** ekranını aç, gizlilik politikası bağlantısını oku.
11. Karanlık modu aç (cihaz ayarı), uygulamayı yeniden başlat, favori/alarmların korunduğunu doğrula.
12. Bir sorun bulursan ekran görüntüsü + cihaz modeli + Android sürümü ile bildir.

## Geri bildirim toplama
- Basit bir Google Form veya GitHub Issues şablonu: cihaz, Android sürümü, ekran, beklenen/gerçekleşen, ekran görüntüsü.
- 14 gün sonunda formu özetleyin: kaç testçi katıldı, hangi hatalar bulundu, hangileri düzeltildi (sürüm notu), bir sonraki sürüme kalanlar. Play "production access" formunda bu özet kullanılır.

## Sık yapılan hatalar
- 12 testçinin 14 gün boyunca **opt-in** kalması gerekir; uygulamayı silmeleri veya testten çıkmaları sayacı düşürür.
- Internal testing kullanıcıları bu 12 sayısına sayılmaz; mutlaka **Closed testing** kullanılmalıdır.
- Testçilerin Play Store hesabı ülke ayarı Türkiye olmalıdır.
- Üretim erişimi başvurusu ancak 14 gün dolduktan sonra yapılabilir.
