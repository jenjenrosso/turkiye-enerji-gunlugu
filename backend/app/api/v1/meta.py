"""Legal / meta endpoint: disclaimer, sources, data delays, minimum app version."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Request

from app.api.deps import get_now
from app.schemas.api import DataDelayNote, LegalResponse, SourceAttribution
from app.services.cache import cached_json
from app.services.snapshot import DISCLAIMER, SOURCE_ATTRIBUTIONS

router = APIRouter(prefix="/meta", tags=["meta"])

INDEPENDENCE_STATEMENT = (
    "Bu uygulama EPDK, EPİAŞ, TEİAŞ, TCMB, BOTAŞ, DSİ veya hiçbir kamu kurumuyla resmi bağlantılı, ortak veya "
    "onlar tarafından yetkilendirilmiş değildir. Kamuya açık kaynaklardan ve açık lisanslı veri servislerinden "
    "derlenen verileri sunan bağımsız bir analiz platformudur. Resmi veriler için ilgili kurumların kendi "
    "kanallarına başvurulmalıdır."
)

DATA_DELAYS: list[DataDelayNote] = [
    DataDelayNote(
        dataset="Gerçek Zamanlı Üretim (Lisanslı SCADA)",
        delay="~1–2 saat",
        description="EPİAŞ realtime-generation yalnızca lisanslı santralleri kapsar, saatliktir ve yaklaşık 1–2 saat gecikmelidir.",
    ),
    DataDelayNote(
        dataset="Kesinleşmiş Aylık Üretim (UEVM)",
        delay="Ay kapanışını takiben",
        description="Lisanssız santraller dahil kesinleşmiş üretimdir; gerçek zamanlı serilerle karıştırılmamalıdır.",
    ),
    DataDelayNote(
        dataset="Gün Öncesi Piyasa PTF",
        delay="Her gün ~14:00 (TSİ)",
        description="Ertesi günün saatlik PTF değerleri gün öncesi piyasa kapanışının ardından yayımlanır.",
    ),
    DataDelayNote(
        dataset="DGP / SMF / Sistem Yönü / Dengesizlik",
        delay="Saatlik, ~15 dakikada bir güncellenir",
        description="Gerçekleşen saatler için EPİAŞ'tan resmi olarak çekilir; ileri saatler için Piyasa Yön Sinyali olasılıksal göstergedir.",
    ),
    DataDelayNote(
        dataset="RİTM RES Üretim ve Tahmin",
        delay="10 dakika",
        description="Q5/Q25/Q75/Q95 bantları olasılıksal tahmin aralıklarıdır; resmi TEİAŞ/TÜBİTAK MAM verisidir.",
    ),
    DataDelayNote(
        dataset="Meteoroloji (100m/120m rüzgar, GES)",
        delay="6 saatte bir (00/06/12/18Z + ~3 saat)",
        description="ECMWF Open Data (CC BY 4.0), MET Norway (CC BY 4.0) veya reklamsız geliştirme ortamında Open-Meteo ücretsiz katmanı.",
    ),
    DataDelayNote(
        dataset="Doğal gaz, baraj ve Avrupa fiyatları",
        delay="Günlük / saatlik",
        description="EPİAŞ doğal gaz servisi, EPİAŞ baraj verileri, TCMB EVDS kurları ve ENTSO-E Transparency Platform.",
    ),
    DataDelayNote(
        dataset="EPDK Lisans ve Tarifeler",
        delay="Haftalık / karar bazlı",
        description="EPDK EPVYS dışa aktarımları ve tarife tabloları periyodik içe aktarma ile güncellenir.",
    ),
]

WEATHER_LICENSES: dict[str, str] = {
    "open_data_grib": "ECMWF Open Data (IFS 0.25°) — CC BY 4.0; 'Contains modified Copernicus Climate Change Service information (ECMWF)'",
    "met_norway": "MET Norway Locationforecast 2.0 — CC BY 4.0 (kaynak gösterimi ve önbellekleme zorunlu)",
    "open_meteo_free": "Open-Meteo ücretsiz API — yalnızca ticari olmayan kullanım (ADS_ENABLED=false iken)",
    "epias": "Veriler EPİAŞ Şeffaflık Platformu'ndan alınmıştır (kaynak gösterimi).",
    "seed_coordinates": "İlçe koordinatları: © 2026 jakkrapongt, open-admin-data/turkey-administrative-divisions — CC BY 4.0",
}


@router.get(
    "/legal",
    response_model=LegalResponse,
    summary="Yasal feragatname, veri kaynakları, gecikme açıklamaları ve minimum uygulama sürümü",
    description="Yanıt 3600 saniye Redis'te önbelleklenir. İlk açılış feragatnamesi ve Hakkında ekranı bu uçtan beslenir.",
)
async def meta_legal(request: Request, now: datetime = Depends(get_now)) -> LegalResponse:
    settings = request.app.state.settings

    async def produce() -> dict:
        payload = LegalResponse(
            app_name="Enerji Radar TR",
            disclaimer=DISCLAIMER,
            independence_statement=INDEPENDENCE_STATEMENT,
            sources=[SourceAttribution(**source) for source in SOURCE_ATTRIBUTIONS],
            data_delays=DATA_DELAYS,
            weather_licenses=WEATHER_LICENSES,
            privacy_policy_url=settings.privacy_policy_url,
            minimum_app_version=settings.min_app_version,
            contact="https://github.com/jenjenrosso/turkiye-enerji-gunlugu/issues",
            generated_at_utc=now,
        )
        return payload.model_dump(mode="json")

    data = await cached_json(request, "api:meta:legal", 3600, produce)
    return data
