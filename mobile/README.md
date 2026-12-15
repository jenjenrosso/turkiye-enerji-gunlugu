# Enerji Radar TR — Mobil Uygulama (Flutter)

Bu klasör, Faz 4'te başlayacak Flutter uygulamasının kök dizinidir. Faz 0 kapsamında yalnızca monorepo iskeleti oluşturulmuştur; uygulama kodu Faz 4 ve Faz 5'te eklenecektir.

## Planlanan Yapı (Faz 4–5)

```text
mobile/
├── lib/
│   ├── core/                # tema (Material 3, koyu varsayılan), renkler, Dio istemcisi, Hive offline cache,
│   │                        # AdMob + UMP rıza, FCM, feragatname, tabular figures
│   ├── features/
│   │   ├── dashboard/       # Canlı Piyasa Kokpiti
│   │   ├── plants/          # Santral & Şirket Üretim + KF + EAK + PMS Radarı
│   │   ├── wind_weather/    # RİTM RES Tahmini + 81 İl / 973 İlçe 100m Harita & Grafik
│   │   ├── macro_markets/   # Doğalgaz, Baraj Doluluk, EPDK Tarifeler, ENTSO-E Avrupa Kıyas
│   │   └── alerts_profile/  # Google Sign-In, Favoriler, Push Alarmlar, Hakkında/Kaynaklar
│   └── main.dart
├── android/                 # release signing, ProGuard, FCM & AdMob manifest, network_security_config
└── test/                    # widget & unit testleri
```

## Mimari Kurallar (özet)

- State: `flutter_riverpod` · Routing: `go_router` · HTTP: `dio` · Grafik: `fl_chart` · Harita: `flutter_map`
- Uygulama **asla** EPİAŞ / TCMB / ENTSO-E / meteoroloji API'lerine doğrudan bağlanmaz; yalnızca backend (`/api/v1/...`) ve opsiyonel R2 CDN snapshot'larını tüketir.
- Giriş zorunlu değildir: tüm piyasa/santral/rüzgar verileri anonim izlenir; Google Sign-In yalnızca favori ve push alarmlar içindir.
- Gerçek zamanlı üretim (lisanslı SCADA, ~1–2 saat gecikmeli) ile kesinleşmiş aylık üretim (UEVM) her ekranda açıkça ayrılır.
