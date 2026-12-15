# Seed Verisi: 81 İl / 973 İlçe

`backend/data/seed/provinces.json` ve `backend/data/seed/districts.json` dosyaları, `backend/scripts/build_seed_from_sources.py` ile açık veri kaynaklarından üretilir ve depoya commit edilir. Çalışma zamanında dış kaynağa ihtiyaç duyulmaz.

## 1. Kaynaklar ve Lisanslar

| Veri Alanı | Kaynak | Lisans / Atıf |
| :--- | :--- | :--- |
| İl adı, plaka kodu (id), coğrafi bölge, il merkez koordinatı, ilçe adı ve ilçe id'si | **TurkiyeAPI** — `https://turkiyeapi.dev/api/v1/provinces` | Ücretsiz açık API. Atıf: *Province/district reference data: TurkiyeAPI (https://turkiyeapi.dev)* |
| 973 ilçenin koordinatı (WGS84) | **open-admin-data/turkey-administrative-divisions** — `data/all-district.json` | **CC BY 4.0** — © 2026 jakkrapongt, https://github.com/open-admin-data/turkey-administrative-divisions |

> CC BY 4.0 gereği uygulamanın "Hakkında & Veri Kaynakları" ekranında (Faz 5) open-admin-data atfı ve lisans bağlantısı gösterilmelidir. Değişiklik yapıldığı (Merkez ilçelerinin il adıyla eşleştirilmesi ve `is_priority_energy_zone` alanı eklenmesi) belirtilmiştir.

## 2. Üretim Yöntemi

```bash
cd backend
python scripts/build_seed_from_sources.py \
  --turkiye-api https://turkiyeapi.dev/api/v1/provinces \
  --open-admin https://raw.githubusercontent.com/open-admin-data/turkey-administrative-divisions/master/data/all-district.json \
  --out-dir data/seed
```

- Her iki argüman yerel dosya yolu da kabul eder (çevrimdışı yeniden üretim için).
- **Eşleştirme:** İl ve ilçe adları Türkçe karakter/aksan duyarsız normalize edilerek `(il, ilçe)` anahtarıyla eşleştirilir.
  - 922 ilçe doğrudan eşleşir.
  - TurkiyeAPI'nin `Merkez` olarak adlandırdığı 51 merkez ilçe, koordinat kaynağında il adıyla geçtiği için (ör. `Adıyaman / Merkez` ↔ `Adıyaman`) il adı üzerinden eşleştirilir.
  - Toplam **973 / 973** ilçe koordinatı eşleşir; eksik veya çakışan kayıt varsa script hata verir ve dosya yazmaz.
- **Doğrulamalar (script içinde):** 81 il, 973 ilçe, plaka kodları 1–81, tekil il/ilçe adları, tüm koordinatlar Türkiye sınır kutusunda (`lat 35.5–42.5`, `lon 25.5–45.5`), her ilde en az 1 ilçe, 7 bölge dağılımı.

## 3. Kaynak Hatalarına Yapılan Düzeltmeler

TurkiyeAPI v1 yanıtında iki ilin coğrafi bölgesi hatalı etiketlenmiştir:

| İl | Kaynaktaki Bölge | Düzeltilmiş Bölge | Gerekçe |
| :--- | :--- | :--- | :--- |
| Çankırı | Marmara | **İç Anadolu** | Çankırı İç Anadolu Bölgesi'ndedir (kuzey ilçeleri Karadeniz'e geçiş gösterir) |
| Hakkari | Güneydoğu Anadolu | **Doğu Anadolu** | Hakkari Doğu Anadolu Bölgesi'nin güneydoğusundadır |

Düzeltme sonrası bölge dağılımı: Akdeniz 8, Doğu Anadolu 14, Ege 8, Güneydoğu Anadolu 9, Karadeniz 18, Marmara 11, İç Anadolu 13 → **81**.

Düzeltmeler `provinces.json` metadata'sındaki `region_corrections_applied` alanında kayıtlıdır.

## 4. Öncelikli Enerji Bölgeleri (`is_priority_energy_zone`)

973 ilçenin **230'u** (%23,6) enerji açısından öncelikli işaretlenmiştir. Kriterler (uzman değerlendirmesi):

- Büyük rüzgar santrali (RES) kümeleri ve yüksek rüzgar kaynağı ilçeleri (ör. Çeşme, Karaburun, Bandırma, Ezine, Ayvacık, Akhisar, Soma, Çine, Datça),
- Büyük güneş santrali (GES/YEKA) alanları (ör. Karapınar, Ereğli, Cihanbeyli, Kulu, Altınekin, Acıgöl, Kızıltepe, Suruç, Elmalı),
- Büyük hidroelektrik barajlar (ör. Yusufeli, Borçka, Keban, Bozova/Atatürk, Birecik, Güçlükonak/Ilısu, Boyabat, Manavgat/Oymapınar, Kadirli/Aslantaş, Kırşehir Merkez/Hirfanlı),
- Jeotermal sahalar (ör. Sarayköy, Germencik, Alaşehir, Salihli, Kozaklı, Tuzluca, Afyonkarahisar Merkez),
- Büyük termik / doğalgaz santralleri ve enerji lojistik bölgeleri (ör. Afşin, Elbistan, Soma, Çan, Biga, Yatağan, Milas, İskenderun, Dörtyol, Erzin, Payas, Gebze, Dilovası, Marmaraereğlisi, Kilimli/Çatalağzı, Zonguldak Ereğli, Amasra, Nallıhan/Çayırhan).

Bu işaretleme Faz 2'de enerji odaklı meteoroloji güncelleme sıklığını (6 saatlik öncelikli ilçe yenilemeleri) ve Faz 3'te varsayılan ilçe listelerini yönlendirir. Liste `scripts/build_seed_from_sources.py` içindeki `PRIORITY_DISTRICTS` sabitindedir; değiştirildiğinde seed yeniden üretilmelidir.

## 5. Kurulu Güç Alanları

`provinces.installed_wind_mw` ve `provinces.installed_solar_mw` alanları seed'de `0.0` başlangıç değeriyle yer alır. Bu alanlar Faz 1'deki EPDK/EPİAŞ ETL işleri tarafından güncellenir. `python -m app.etl.seed_locations` komutu upsert sırasında bu iki sütunu **bilinçli olarak güncellemez**; böylece seed komutunun tekrar çalıştırılması ETL verisini sıfırlamaz.

## 6. Seed Dosya Şeması

`provinces.json`:

```json
{
  "metadata": { "record_count": 81, "retrieved_at": "2026-12-15", "...": "..." },
  "provinces": [
    { "id": 1, "plate_code": 1, "name": "Adana", "region": "Akdeniz",
      "lat": 37.001667, "lon": 35.328889, "installed_wind_mw": 0.0, "installed_solar_mw": 0.0 }
  ]
}
```

`districts.json`:

```json
{
  "metadata": { "record_count": 973, "priority_energy_zone_count": 230, "...": "..." },
  "districts": [
    { "id": 1757, "province_id": 1, "name": "Aladağ", "lat": 37.534, "lon": 35.309,
      "is_priority_energy_zone": false }
  ]
}
```

İlçe id'leri TurkiyeAPI'nin kararlı ilçe kimlikleridir (ör. Aladağ = 1757). `provinces.id == plate_code` (1–81) kuralı geçerlidir.

## 7. Doğrulama

```bash
cd backend
python -m app.etl.seed_locations --dry-run
pytest tests/test_seed_locations.py
```

## 8. Faz 1 Örnek EPDK Dosyaları (`backend/data/seed/`)

| Dosya | İçerik | Not |
| :--- | :--- | :--- |
| `epdk_sample_plants.csv` | 13 satırlık örnek EPDK EPVYS üretim lisansı dökümü (`Lisans No;Tesis Adı;Lisans Sahibi;EIC;İl;İlçe;Kaynak Türü;Lisans Gücü (MWm/MWe);İşletmedeki Güç (MWm/MWe);Hibrit;YEKDEM;Lisans Durumu`) | Mock santrallerin 12'si EIC kodu veya fuzzy isimle eşleşir; 1 satır (`EPDK-MOCK-9001`) kasıtlı olarak eşleşmez ve inceleme raporuna düşer. `MWm`/`MWe` ayrımı ve hibrit bayrağı testleri için hazırlanmıştır. Resmi veri değildir. |
| `epdk_tariffs_sample.json` | 8 satırlık örnek elektrik tarife tablosu (mesken, ticarethane, sanayi, tarımsal, sokak aydınlatma; tek/iki/üç zamanlı; kuruş/kWh) | Birim fiyatlar **örnektir**, resmi EPDK tarifesi değildir. Gerçek tablo `epdk.gov.tr` karar yayımlarından aynı şemayla hazırlanıp `python -m app.etl.epdk_importer --tariffs-file ...` ile yüklenir. |

Kullanım ve eşleştirme kuralları: [`etl_faz1.md`](etl_faz1.md).
