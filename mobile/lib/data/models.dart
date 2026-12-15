/// Typed models mirroring the Enerji Radar TR REST API JSON contracts.
library;

double? _d(dynamic v) {
  if (v == null) return null;
  if (v is num) return v.toDouble();
  return double.tryParse(v.toString());
}

int? _i(dynamic v) {
  if (v == null) return null;
  if (v is int) return v;
  if (v is num) return v.toInt();
  return int.tryParse(v.toString());
}

String? _s(dynamic v) => v?.toString();

DateTime? _dt(dynamic v) {
  if (v == null) return null;
  if (v is DateTime) return v.toUtc();
  return DateTime.tryParse(v.toString())?.toUtc();
}

Map<String, dynamic> _m(dynamic v) =>
    v is Map ? Map<String, dynamic>.from(v) : <String, dynamic>{};

List<Map<String, dynamic>> _list(dynamic v) =>
    v is List ? v.map((e) => _m(e)).toList() : <Map<String, dynamic>>[];

// ---------------------------------------------------------------------------
// Common
// ---------------------------------------------------------------------------
class SourceInfo {
  final String name;
  final String url;
  final String usage;
  const SourceInfo({required this.name, required this.url, required this.usage});

  factory SourceInfo.fromJson(Map<String, dynamic> json) => SourceInfo(
        name: _s(json['name']) ?? '',
        url: _s(json['url']) ?? '',
        usage: _s(json['usage']) ?? '',
      );
}

class DataDelayNote {
  final String dataset;
  final String delay;
  final String description;
  const DataDelayNote({required this.dataset, required this.delay, required this.description});

  factory DataDelayNote.fromJson(Map<String, dynamic> json) => DataDelayNote(
        dataset: _s(json['dataset']) ?? '',
        delay: _s(json['delay']) ?? '',
        description: _s(json['description']) ?? '',
      );
}

// ---------------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------------
class CurrentPrices {
  final DateTime? timestampUtc;
  final double? ptfTry;
  final double? ptfUsd;
  final double? ptfEur;
  final double? smfTry;
  final double? gipAofTry;
  final String? systemDirection;
  final double? posImbalanceTry;
  final double? negImbalanceTry;
  final double? yalMwh;
  final double? yatMwh;
  final bool isFinalized;

  const CurrentPrices({
    this.timestampUtc,
    this.ptfTry,
    this.ptfUsd,
    this.ptfEur,
    this.smfTry,
    this.gipAofTry,
    this.systemDirection,
    this.posImbalanceTry,
    this.negImbalanceTry,
    this.yalMwh,
    this.yatMwh,
    this.isFinalized = false,
  });

  factory CurrentPrices.fromJson(Map<String, dynamic> json) => CurrentPrices(
        timestampUtc: _dt(json['timestamp_utc']),
        ptfTry: _d(json['ptf_try']),
        ptfUsd: _d(json['ptf_usd']),
        ptfEur: _d(json['ptf_eur']),
        smfTry: _d(json['smf_try']),
        gipAofTry: _d(json['gip_aof_try']),
        systemDirection: _s(json['system_direction']),
        posImbalanceTry: _d(json['pos_imbalance_try']),
        negImbalanceTry: _d(json['neg_imbalance_try']),
        yalMwh: _d(json['yal_mwh']),
        yatMwh: _d(json['yat_mwh']),
        isFinalized: json['is_finalized'] == true,
      );
}

class TomorrowPtf {
  final String? date;
  final double? averageTry;
  final double? minTry;
  final double? maxTry;
  final int hourCount;
  const TomorrowPtf({this.date, this.averageTry, this.minTry, this.maxTry, this.hourCount = 0});

  factory TomorrowPtf.fromJson(Map<String, dynamic> json) => TomorrowPtf(
        date: _s(json['date']),
        averageTry: _d(json['average_try']),
        minTry: _d(json['min_try']),
        maxTry: _d(json['max_try']),
        hourCount: _i(json['hour_count']) ?? 0,
      );
}

class SignalDriver {
  final String code;
  final String label;
  final double? impactMw;
  final String? direction;
  const SignalDriver({required this.code, required this.label, this.impactMw, this.direction});

  factory SignalDriver.fromJson(Map<String, dynamic> json) => SignalDriver(
        code: _s(json['code']) ?? '',
        label: _s(json['label']) ?? '',
        impactMw: _d(json['impact_mw']),
        direction: _s(json['direction']),
      );
}

class MarketSignal {
  final String signal;
  final double? confidence;
  final double? netPressureMw;
  final double? thresholdMw;
  final List<SignalDriver> drivers;
  final String? methodologyNote;
  final DateTime? computedAtUtc;

  const MarketSignal({
    required this.signal,
    this.confidence,
    this.netPressureMw,
    this.thresholdMw,
    this.drivers = const [],
    this.methodologyNote,
    this.computedAtUtc,
  });

  factory MarketSignal.fromJson(Map<String, dynamic> json) => MarketSignal(
        signal: _s(json['signal']) ?? 'balanced',
        confidence: _d(json['confidence']),
        netPressureMw: _d(json['net_pressure_mw']),
        thresholdMw: _d(json['threshold_mw']),
        drivers: _list(json['drivers']).map(SignalDriver.fromJson).toList(),
        methodologyNote: _s(json['methodology_note']),
        computedAtUtc: _dt(json['computed_at_utc']),
      );
}

class MixItem {
  final String sourceType;
  final double? generationMw;
  final double? sharePct;
  const MixItem({required this.sourceType, this.generationMw, this.sharePct});

  factory MixItem.fromJson(Map<String, dynamic> json) => MixItem(
        sourceType: _s(json['source_type']) ?? 'other',
        generationMw: _d(json['generation_mw']),
        sharePct: _d(json['share_pct']),
      );
}

class GenerationMix {
  final DateTime? timestampUtc;
  final double totalMw;
  final String? label;
  final List<MixItem> items;
  const GenerationMix({this.timestampUtc, this.totalMw = 0, this.label, this.items = const []});

  factory GenerationMix.fromJson(Map<String, dynamic> json) => GenerationMix(
        timestampUtc: _dt(json['timestamp_utc']),
        totalMw: _d(json['total_mw']) ?? 0,
        label: _s(json['label']),
        items: _list(json['items']).map(MixItem.fromJson).toList(),
      );
}

class ConsumptionSnapshot {
  final DateTime? timestampUtc;
  final double? realtimeMwh;
  final double? loadForecastMwh;
  final double? uecmMwh;
  const ConsumptionSnapshot({this.timestampUtc, this.realtimeMwh, this.loadForecastMwh, this.uecmMwh});

  factory ConsumptionSnapshot.fromJson(Map<String, dynamic> json) => ConsumptionSnapshot(
        timestampUtc: _dt(json['timestamp_utc']),
        realtimeMwh: _d(json['realtime_mwh']),
        loadForecastMwh: _d(json['load_forecast_mwh']),
        uecmMwh: _d(json['uecm_mwh']),
      );

  double? get forecastGap => (loadForecastMwh != null && realtimeMwh != null) ? loadForecastMwh! - realtimeMwh! : null;
}

class DashboardData {
  final DateTime? generatedAtUtc;
  final DateTime? asOfUtc;
  final String disclaimer;
  final CurrentPrices currentPrices;
  final CurrentPrices? lastFinalizedPrices;
  final CurrentPrices? lastSmf;
  final TomorrowPtf? tomorrowPtf;
  final MarketSignal marketSignal;
  final GenerationMix generationMix;
  final ConsumptionSnapshot consumption;
  final Map<String, dynamic> freshness;
  final List<SourceInfo> sources;

  const DashboardData({
    this.generatedAtUtc,
    this.asOfUtc,
    required this.disclaimer,
    required this.currentPrices,
    this.lastFinalizedPrices,
    this.lastSmf,
    this.tomorrowPtf,
    required this.marketSignal,
    required this.generationMix,
    required this.consumption,
    this.freshness = const {},
    this.sources = const [],
  });

  factory DashboardData.fromJson(Map<String, dynamic> json) => DashboardData(
        generatedAtUtc: _dt(json['generated_at_utc']),
        asOfUtc: _dt(json['as_of_utc']),
        disclaimer: _s(json['disclaimer']) ?? '',
        currentPrices: CurrentPrices.fromJson(_m(json['current_prices'])),
        lastFinalizedPrices: json['last_finalized_prices'] == null
            ? null
            : CurrentPrices.fromJson(_m(json['last_finalized_prices'])),
        lastSmf: json['last_smf'] == null ? null : CurrentPrices.fromJson(_m(json['last_smf'])),
        tomorrowPtf: json['tomorrow_ptf'] == null ? null : TomorrowPtf.fromJson(_m(json['tomorrow_ptf'])),
        marketSignal: MarketSignal.fromJson(_m(json['market_direction_signal'])),
        generationMix: GenerationMix.fromJson(_m(json['generation_mix_realtime'])),
        consumption: ConsumptionSnapshot.fromJson(_m(json['consumption'])),
        freshness: _m(json['freshness']),
        sources: _list(json['sources']).map(SourceInfo.fromJson).toList(),
      );
}

// ---------------------------------------------------------------------------
// Markets
// ---------------------------------------------------------------------------
class MarketPricePoint {
  final DateTime timestampUtc;
  final double? ptfTry;
  final double? ptfUsd;
  final double? ptfEur;
  final double? smfTry;
  final String? systemDirection;
  final double? posImbalanceTry;
  final double? negImbalanceTry;
  final double? gipAofTry;
  final double? yalMwh;
  final double? yatMwh;
  final bool isFinalized;

  const MarketPricePoint({
    required this.timestampUtc,
    this.ptfTry,
    this.ptfUsd,
    this.ptfEur,
    this.smfTry,
    this.systemDirection,
    this.posImbalanceTry,
    this.negImbalanceTry,
    this.gipAofTry,
    this.yalMwh,
    this.yatMwh,
    this.isFinalized = false,
  });

  factory MarketPricePoint.fromJson(Map<String, dynamic> json) => MarketPricePoint(
        timestampUtc: _dt(json['timestamp_utc']) ?? DateTime.fromMillisecondsSinceEpoch(0, isUtc: true),
        ptfTry: _d(json['ptf_try']),
        ptfUsd: _d(json['ptf_usd']),
        ptfEur: _d(json['ptf_eur']),
        smfTry: _d(json['smf_try']),
        systemDirection: _s(json['system_direction']),
        posImbalanceTry: _d(json['pos_imbalance_try']),
        negImbalanceTry: _d(json['neg_imbalance_try']),
        gipAofTry: _d(json['gip_aof_try']),
        yalMwh: _d(json['yal_mwh']),
        yatMwh: _d(json['yat_mwh']),
        isFinalized: json['is_finalized'] == true,
      );
}

class MarketPricesData {
  final DateTime? startUtc;
  final DateTime? endUtc;
  final int count;
  final List<MarketPricePoint> items;
  final List<SourceInfo> sources;

  const MarketPricesData({
    this.startUtc,
    this.endUtc,
    this.count = 0,
    this.items = const [],
    this.sources = const [],
  });

  factory MarketPricesData.fromJson(Map<String, dynamic> json) => MarketPricesData(
        startUtc: _dt(json['start_utc']),
        endUtc: _dt(json['end_utc']),
        count: _i(json['count']) ?? 0,
        items: _list(json['items']).map(MarketPricePoint.fromJson).toList(),
        sources: _list(json['sources']).map(SourceInfo.fromJson).toList(),
      );
}

class SourceGenerationPoint {
  final DateTime timestampUtc;
  final String sourceType;
  final double? generationMwh;
  const SourceGenerationPoint({required this.timestampUtc, required this.sourceType, this.generationMwh});

  factory SourceGenerationPoint.fromJson(Map<String, dynamic> json) => SourceGenerationPoint(
        timestampUtc: _dt(json['timestamp_utc']) ?? DateTime.fromMillisecondsSinceEpoch(0, isUtc: true),
        sourceType: _s(json['source_type']) ?? 'other',
        generationMwh: _d(json['generation_mwh']),
      );
}

class ConsumptionPoint {
  final DateTime timestampUtc;
  final double? realtimeMwh;
  final double? loadForecastMwh;
  final double? uecmMwh;
  const ConsumptionPoint({required this.timestampUtc, this.realtimeMwh, this.loadForecastMwh, this.uecmMwh});

  factory ConsumptionPoint.fromJson(Map<String, dynamic> json) => ConsumptionPoint(
        timestampUtc: _dt(json['timestamp_utc']) ?? DateTime.fromMillisecondsSinceEpoch(0, isUtc: true),
        realtimeMwh: _d(json['realtime_mwh']),
        loadForecastMwh: _d(json['load_forecast_mwh']),
        uecmMwh: _d(json['uecm_mwh']),
      );
}

class GenerationData {
  final String dataType;
  final String label;
  final int count;
  final List<SourceGenerationPoint> items;
  final List<ConsumptionPoint> consumption;
  const GenerationData({
    required this.dataType,
    required this.label,
    this.count = 0,
    this.items = const [],
    this.consumption = const [],
  });

  factory GenerationData.fromJson(Map<String, dynamic> json) => GenerationData(
        dataType: _s(json['data_type']) ?? 'realtime',
        label: _s(json['label']) ?? '',
        count: _i(json['count']) ?? 0,
        items: _list(json['items']).map(SourceGenerationPoint.fromJson).toList(),
        consumption: _list(json['consumption']).map(ConsumptionPoint.fromJson).toList(),
      );
}

// ---------------------------------------------------------------------------
// Plants & organizations
// ---------------------------------------------------------------------------
class Plant {
  final int id;
  final String? epiasPlantId;
  final String name;
  final String? organizationName;
  final String fuelType;
  final double? licensedMw;
  final double? operationalMw;
  final bool isHybrid;
  final bool isYekdem;
  final int? provinceId;
  final String? provinceName;
  final int? districtId;
  final String? districtName;
  final bool isActive;
  final double totalGenerationMwh;
  final double? avgCapacityFactorPct;
  final double? avgAicUtilizationPct;
  final int hourCount;
  final bool hasActiveOutage;
  final double? activeOutageMw;

  const Plant({
    required this.id,
    this.epiasPlantId,
    required this.name,
    this.organizationName,
    required this.fuelType,
    this.licensedMw,
    this.operationalMw,
    this.isHybrid = false,
    this.isYekdem = false,
    this.provinceId,
    this.provinceName,
    this.districtId,
    this.districtName,
    this.isActive = true,
    this.totalGenerationMwh = 0,
    this.avgCapacityFactorPct,
    this.avgAicUtilizationPct,
    this.hourCount = 0,
    this.hasActiveOutage = false,
    this.activeOutageMw,
  });

  factory Plant.fromJson(Map<String, dynamic> json) => Plant(
        id: _i(json['id']) ?? 0,
        epiasPlantId: _s(json['epias_plant_id']),
        name: _s(json['name']) ?? 'İsimsiz Santral',
        organizationName: _s(json['organization_name']),
        fuelType: _s(json['fuel_type']) ?? 'other',
        licensedMw: _d(json['licensed_mw']),
        operationalMw: _d(json['operational_mw']),
        isHybrid: json['is_hybrid'] == true,
        isYekdem: json['is_yekdem'] == true,
        provinceId: _i(json['province_id']),
        provinceName: _s(json['province_name']),
        districtId: _i(json['district_id']),
        districtName: _s(json['district_name']),
        isActive: json['is_active'] != false,
        totalGenerationMwh: _d(json['total_generation_mwh']) ?? 0,
        avgCapacityFactorPct: _d(json['avg_capacity_factor_pct']),
        avgAicUtilizationPct: _d(json['avg_aic_utilization_pct']),
        hourCount: _i(json['hour_count']) ?? 0,
        hasActiveOutage: json['has_active_outage'] == true,
        activeOutageMw: _d(json['active_outage_mw']),
      );

  String get locationLabel {
    final parts = [districtName, provinceName].whereType<String>().where((e) => e.isNotEmpty).toList();
    return parts.isEmpty ? 'Konum bilgisi yok' : parts.join(', ');
  }
}

class PlantListData {
  final int total;
  final int page;
  final int pageSize;
  final String period;
  final List<Plant> items;
  const PlantListData({required this.total, required this.page, required this.pageSize, required this.period, required this.items});

  factory PlantListData.fromJson(Map<String, dynamic> json) => PlantListData(
        total: _i(json['total']) ?? 0,
        page: _i(json['page']) ?? 1,
        pageSize: _i(json['page_size']) ?? 20,
        period: _s(json['period']) ?? '24h',
        items: _list(json['items']).map(Plant.fromJson).toList(),
      );
}

class LeaderboardItem {
  final int rank;
  final int plantId;
  final String name;
  final String? organizationName;
  final String fuelType;
  final String? province;
  final double? operationalMw;
  final double generationMwh;
  final double? avgCapacityFactorPct;
  final bool hasActiveOutage;

  const LeaderboardItem({
    required this.rank,
    required this.plantId,
    required this.name,
    this.organizationName,
    required this.fuelType,
    this.province,
    this.operationalMw,
    required this.generationMwh,
    this.avgCapacityFactorPct,
    this.hasActiveOutage = false,
  });

  factory LeaderboardItem.fromJson(Map<String, dynamic> json) => LeaderboardItem(
        rank: _i(json['rank']) ?? 0,
        plantId: _i(json['plant_id']) ?? 0,
        name: _s(json['name']) ?? '',
        organizationName: _s(json['organization_name']),
        fuelType: _s(json['fuel_type']) ?? 'other',
        province: _s(json['province']),
        operationalMw: _d(json['operational_mw']),
        generationMwh: _d(json['generation_mwh']) ?? 0,
        avgCapacityFactorPct: _d(json['avg_capacity_factor_pct']),
        hasActiveOutage: json['has_active_outage'] == true,
      );
}

class LeaderboardData {
  final String period;
  final int windowHours;
  final String metric;
  final List<LeaderboardItem> items;
  const LeaderboardData({required this.period, required this.windowHours, required this.metric, required this.items});

  factory LeaderboardData.fromJson(Map<String, dynamic> json) => LeaderboardData(
        period: _s(json['period']) ?? '24h',
        windowHours: _i(json['window_hours']) ?? 24,
        metric: _s(json['metric']) ?? '',
        items: _list(json['items']).map(LeaderboardItem.fromJson).toList(),
      );
}

class PlantSeriesPoint {
  final DateTime timestampUtc;
  final double? generationMwh;
  final double? kgupMwh;
  final double? aicMw;
  final double? capacityFactorPct;
  final double? aicUtilizationPct;
  final double? kgupDeviationMwh;

  const PlantSeriesPoint({
    required this.timestampUtc,
    this.generationMwh,
    this.kgupMwh,
    this.aicMw,
    this.capacityFactorPct,
    this.aicUtilizationPct,
    this.kgupDeviationMwh,
  });

  factory PlantSeriesPoint.fromJson(Map<String, dynamic> json) => PlantSeriesPoint(
        timestampUtc: _dt(json['timestamp_utc']) ?? DateTime.fromMillisecondsSinceEpoch(0, isUtc: true),
        generationMwh: _d(json['generation_mwh']),
        kgupMwh: _d(json['kgup_mwh']),
        aicMw: _d(json['aic_mw']),
        capacityFactorPct: _d(json['capacity_factor_pct']),
        aicUtilizationPct: _d(json['aic_utilization_pct']),
        kgupDeviationMwh: _d(json['kgup_deviation_mwh']),
      );
}

class PlantOutage {
  final String? faultType;
  final double? unavailableMw;
  final DateTime? startUtc;
  final DateTime? endUtc;
  final String? description;
  final bool isActive;
  final String? organizationName;

  const PlantOutage({
    this.faultType,
    this.unavailableMw,
    this.startUtc,
    this.endUtc,
    this.description,
    this.isActive = false,
    this.organizationName,
  });

  factory PlantOutage.fromJson(Map<String, dynamic> json) => PlantOutage(
        faultType: _s(json['fault_type']),
        unavailableMw: _d(json['unavailable_mw']),
        startUtc: _dt(json['start_utc']),
        endUtc: _dt(json['end_utc']),
        description: _s(json['description']),
        isActive: json['is_active'] == true,
        organizationName: _s(json['organization_name']),
      );
}

class WeatherPoint {
  final DateTime? forecastForUtc;
  final double? wind10m;
  final double? wind80m;
  final double? wind100m;
  final double? wind120m;
  final double? windDir100m;
  final double? windGust;
  final double? ghi;
  final double? tempC;
  final String? windRegime;

  const WeatherPoint({
    this.forecastForUtc,
    this.wind10m,
    this.wind80m,
    this.wind100m,
    this.wind120m,
    this.windDir100m,
    this.windGust,
    this.ghi,
    this.tempC,
    this.windRegime,
  });

  factory WeatherPoint.fromJson(Map<String, dynamic> json) => WeatherPoint(
        forecastForUtc: _dt(json['forecast_for_utc'] ?? json['timestamp_utc']),
        wind10m: _d(json['wind_10m_ms']),
        wind80m: _d(json['wind_80m_ms']),
        wind100m: _d(json['wind_100m_ms']),
        wind120m: _d(json['wind_120m_ms']),
        windDir100m: _d(json['wind_dir_100m_deg']),
        windGust: _d(json['wind_gust_ms']),
        ghi: _d(json['ghi_wm2']),
        tempC: _d(json['temp_c']),
        windRegime: _s(json['wind_regime']),
      );
}

class PlantWeatherSummary {
  final String? locationType;
  final int? locationId;
  final String name;
  final int hours;
  final List<WeatherPoint> items;
  final double? maxWind100m;
  final double? avgGhiWm2;

  const PlantWeatherSummary({
    this.locationType,
    this.locationId,
    required this.name,
    this.hours = 48,
    this.items = const [],
    this.maxWind100m,
    this.avgGhiWm2,
  });

  factory PlantWeatherSummary.fromJson(Map<String, dynamic> json) => PlantWeatherSummary(
        locationType: _s(json['location_type']),
        locationId: _i(json['location_id']),
        name: _s(json['name']) ?? '',
        hours: _i(json['hours']) ?? 48,
        items: _list(json['items']).map(WeatherPoint.fromJson).toList(),
        maxWind100m: _d(json['max_wind_100m_ms']),
        avgGhiWm2: _d(json['avg_ghi_wm2']),
      );
}

class PlantDetail {
  final int id;
  final String? epiasPlantId;
  final String? eicCode;
  final String? epdkLicenseNo;
  final String name;
  final String? organizationName;
  final String fuelType;
  final double? licensedMw;
  final double? operationalMw;
  final bool isHybrid;
  final bool isYekdem;
  final int? provinceId;
  final String? provinceName;
  final int? districtId;
  final String? districtName;
  final double? lat;
  final double? lon;
  final bool isActive;
  final String range;
  final Map<String, dynamic> summary;
  final List<PlantSeriesPoint> series;
  final List<PlantOutage> outages;
  final PlantWeatherSummary? weather48h;
  final Map<String, String> labels;

  const PlantDetail({
    required this.id,
    this.epiasPlantId,
    this.eicCode,
    this.epdkLicenseNo,
    required this.name,
    this.organizationName,
    required this.fuelType,
    this.licensedMw,
    this.operationalMw,
    this.isHybrid = false,
    this.isYekdem = false,
    this.provinceId,
    this.provinceName,
    this.districtId,
    this.districtName,
    this.lat,
    this.lon,
    this.isActive = true,
    this.range = '24h',
    this.summary = const {},
    this.series = const [],
    this.outages = const [],
    this.weather48h,
    this.labels = const {},
  });

  double? get totalGenerationMwh => _d(summary['total_generation_mwh']);
  double? get avgCapacityFactorPct => _d(summary['avg_capacity_factor_pct']);
  double? get avgAicUtilizationPct => _d(summary['avg_aic_utilization_pct']);

  String get locationLabel {
    final parts = [districtName, provinceName].whereType<String>().where((e) => e.isNotEmpty).toList();
    return parts.isEmpty ? '—' : parts.join(', ');
  }

  factory PlantDetail.fromJson(Map<String, dynamic> json) => PlantDetail(
        id: _i(json['id']) ?? 0,
        epiasPlantId: _s(json['epias_plant_id']),
        eicCode: _s(json['eic_code']),
        epdkLicenseNo: _s(json['epdk_license_no']),
        name: _s(json['name']) ?? '',
        organizationName: _s(json['organization_name']),
        fuelType: _s(json['fuel_type']) ?? 'other',
        licensedMw: _d(json['licensed_mw']),
        operationalMw: _d(json['operational_mw']),
        isHybrid: json['is_hybrid'] == true,
        isYekdem: json['is_yekdem'] == true,
        provinceId: _i(json['province_id']),
        provinceName: _s(json['province_name']),
        districtId: _i(json['district_id']),
        districtName: _s(json['district_name']),
        lat: _d(json['lat']),
        lon: _d(json['lon']),
        isActive: json['is_active'] != false,
        range: _s(json['range']) ?? '24h',
        summary: _m(json['summary']),
        series: _list(json['series']).map(PlantSeriesPoint.fromJson).toList(),
        outages: _list(json['outages']).map(PlantOutage.fromJson).toList(),
        weather48h: json['weather_48h'] == null ? null : PlantWeatherSummary.fromJson(_m(json['weather_48h'])),
        labels: _m(json['labels']).map((key, value) => MapEntry(key, value.toString())),
      );
}

class OrganizationLeaderboardItem {
  final int rank;
  final String organizationName;
  final int plantCount;
  final double capacityMw;
  final double totalGenerationMwh;
  final double? avgCapacityFactorPct;

  const OrganizationLeaderboardItem({
    required this.rank,
    required this.organizationName,
    required this.plantCount,
    required this.capacityMw,
    required this.totalGenerationMwh,
    this.avgCapacityFactorPct,
  });

  factory OrganizationLeaderboardItem.fromJson(Map<String, dynamic> json) => OrganizationLeaderboardItem(
        rank: _i(json['rank']) ?? 0,
        organizationName: _s(json['organization_name']) ?? '',
        plantCount: _i(json['plant_count']) ?? 0,
        capacityMw: _d(json['capacity_mw']) ?? 0,
        totalGenerationMwh: _d(json['total_generation_mwh']) ?? 0,
        avgCapacityFactorPct: _d(json['avg_capacity_factor_pct']),
      );
}

// ---------------------------------------------------------------------------
// Wind & weather
// ---------------------------------------------------------------------------
class RitmItem {
  final DateTime timestampUtc;
  final double? actualMw;
  final double? forecastMw;
  final double? q5Mw;
  final double? q25Mw;
  final double? q75Mw;
  final double? q95Mw;
  const RitmItem({required this.timestampUtc, this.actualMw, this.forecastMw, this.q5Mw, this.q25Mw, this.q75Mw, this.q95Mw});

  factory RitmItem.fromJson(Map<String, dynamic> json) => RitmItem(
        timestampUtc: _dt(json['timestamp_utc']) ?? DateTime.fromMillisecondsSinceEpoch(0, isUtc: true),
        actualMw: _d(json['actual_mw']),
        forecastMw: _d(json['forecast_mw']),
        q5Mw: _d(json['q5_mw']),
        q25Mw: _d(json['q25_mw']),
        q75Mw: _d(json['q75_mw']),
        q95Mw: _d(json['q95_mw']),
      );
}

class RitmData {
  final String range;
  final int resolutionMinutes;
  final int count;
  final RitmItem? lastActual;
  final RitmItem? latest;
  final List<RitmItem> items;
  final String source;
  const RitmData({
    required this.range,
    this.resolutionMinutes = 10,
    this.count = 0,
    this.lastActual,
    this.latest,
    this.items = const [],
    this.source = '',
  });

  factory RitmData.fromJson(Map<String, dynamic> json) => RitmData(
        range: _s(json['range']) ?? '24h',
        resolutionMinutes: _i(json['resolution_minutes']) ?? 10,
        count: _i(json['count']) ?? 0,
        lastActual: json['last_actual'] == null ? null : RitmItem.fromJson(_m(json['last_actual'])),
        latest: json['latest'] == null ? null : RitmItem.fromJson(_m(json['latest'])),
        items: _list(json['items']).map(RitmItem.fromJson).toList(),
        source: _s(json['source']) ?? '',
      );
}

class ProvinceWeather {
  final int provinceId;
  final int plateCode;
  final String name;
  final String region;
  final double lat;
  final double lon;
  final double installedWindMw;
  final double installedSolarMw;
  final WeatherPoint? current;
  final double? peak24hWind100m;
  final double? avg24hGhi;
  final double? windPotentialIndex;
  final double? heatValue;
  final DateTime? modelRunUtc;
  final String? provider;

  const ProvinceWeather({
    required this.provinceId,
    required this.plateCode,
    required this.name,
    required this.region,
    required this.lat,
    required this.lon,
    this.installedWindMw = 0,
    this.installedSolarMw = 0,
    this.current,
    this.peak24hWind100m,
    this.avg24hGhi,
    this.windPotentialIndex,
    this.heatValue,
    this.modelRunUtc,
    this.provider,
  });

  double get currentWind100m => current?.wind100m ?? 0;
  String get regime => current?.windRegime ?? 'below_cut_in';

  factory ProvinceWeather.fromJson(Map<String, dynamic> json) => ProvinceWeather(
        provinceId: _i(json['province_id']) ?? 0,
        plateCode: _i(json['plate_code']) ?? 0,
        name: _s(json['name']) ?? '',
        region: _s(json['region']) ?? '',
        lat: _d(json['lat']) ?? 39.0,
        lon: _d(json['lon']) ?? 35.0,
        installedWindMw: _d(json['installed_wind_mw']) ?? 0,
        installedSolarMw: _d(json['installed_solar_mw']) ?? 0,
        current: json['current'] == null ? null : WeatherPoint.fromJson(_m(json['current'])),
        peak24hWind100m: _d(json['peak_24h_wind_100m_ms']),
        avg24hGhi: _d(json['avg_24h_ghi_wm2']),
        windPotentialIndex: _d(json['wind_potential_index']),
        heatValue: _d(json['heat_value']),
        modelRunUtc: _dt(json['model_run_utc']),
        provider: _s(json['provider']),
      );
}

class WeatherProvincesData {
  final DateTime? generatedAtUtc;
  final DateTime? asOfUtc;
  final List<ProvinceWeather> items;
  final Map<String, String> legend;
  const WeatherProvincesData({this.generatedAtUtc, this.asOfUtc, this.items = const [], this.legend = const {}});

  factory WeatherProvincesData.fromJson(Map<String, dynamic> json) => WeatherProvincesData(
        generatedAtUtc: _dt(json['generated_at_utc']),
        asOfUtc: _dt(json['as_of_utc']),
        items: _list(json['items']).map(ProvinceWeather.fromJson).toList(),
        legend: _m(json['legend']).map((key, value) => MapEntry(key, value.toString())),
      );
}

class LocationInfo {
  final String locationType;
  final int locationId;
  final String name;
  final int? provinceId;
  final String? provinceName;
  final double lat;
  final double lon;
  const LocationInfo({
    required this.locationType,
    required this.locationId,
    required this.name,
    this.provinceId,
    this.provinceName,
    this.lat = 39.0,
    this.lon = 35.0,
  });

  factory LocationInfo.fromJson(Map<String, dynamic> json) => LocationInfo(
        locationType: _s(json['location_type']) ?? 'province',
        locationId: _i(json['location_id']) ?? 0,
        name: _s(json['name']) ?? '',
        provinceId: _i(json['province_id']),
        provinceName: _s(json['province_name']),
        lat: _d(json['lat']) ?? 39.0,
        lon: _d(json['lon']) ?? 35.0,
      );
}

class LocationWeatherData {
  final LocationInfo location;
  final int hours;
  final String? provider;
  final DateTime? modelRunUtc;
  final int count;
  final double? maxWind100m;
  final double? avgGhiWm2;
  final double? windPotentialIndex;
  final bool stormWarning;
  final List<WeatherPoint> stormHours;
  final List<WeatherPoint> items;

  const LocationWeatherData({
    required this.location,
    this.hours = 48,
    this.provider,
    this.modelRunUtc,
    this.count = 0,
    this.maxWind100m,
    this.avgGhiWm2,
    this.windPotentialIndex,
    this.stormWarning = false,
    this.stormHours = const [],
    this.items = const [],
  });

  factory LocationWeatherData.fromJson(Map<String, dynamic> json) => LocationWeatherData(
        location: LocationInfo.fromJson(_m(json['location'])),
        hours: _i(json['hours']) ?? 48,
        provider: _s(json['provider']),
        modelRunUtc: _dt(json['model_run_utc']),
        count: _i(json['count']) ?? 0,
        maxWind100m: _d(json['max_wind_100m_ms']),
        avgGhiWm2: _d(json['avg_ghi_wm2']),
        windPotentialIndex: _d(json['wind_potential_index']),
        stormWarning: json['storm_warning'] == true,
        stormHours: _list(json['storm_hours']).map(WeatherPoint.fromJson).toList(),
        items: _list(json['items']).map(WeatherPoint.fromJson).toList(),
      );
}

class SolarYieldData {
  final String locationType;
  final int locationId;
  final String name;
  final double lat;
  final double lon;
  final double peakPowerKwp;
  final double annualKwhPerKwp;
  final double annualGwhFor1Mw;
  final List<double> monthlyGwhFor1Mw;
  final double? optimalAngleDeg;
  final double? optimalAzimuthDeg;
  final double systemLossPct;
  final String source;
  final String note;

  const SolarYieldData({
    required this.locationType,
    required this.locationId,
    required this.name,
    this.lat = 39.0,
    this.lon = 35.0,
    this.peakPowerKwp = 1000,
    required this.annualKwhPerKwp,
    required this.annualGwhFor1Mw,
    this.monthlyGwhFor1Mw = const [],
    this.optimalAngleDeg,
    this.optimalAzimuthDeg,
    this.systemLossPct = 14,
    required this.source,
    required this.note,
  });

  factory SolarYieldData.fromJson(Map<String, dynamic> json) => SolarYieldData(
        locationType: _s(json['location_type']) ?? 'province',
        locationId: _i(json['location_id']) ?? 0,
        name: _s(json['name']) ?? '',
        lat: _d(json['lat']) ?? 39.0,
        lon: _d(json['lon']) ?? 35.0,
        peakPowerKwp: _d(json['peak_power_kwp']) ?? 1000,
        annualKwhPerKwp: _d(json['annual_kwh_per_kwp']) ?? 0,
        annualGwhFor1Mw: _d(json['annual_gwh_for_1mw']) ?? 0,
        monthlyGwhFor1Mw: (json['monthly_gwh_for_1mw'] as List? ?? []).map((e) => _d(e) ?? 0).toList(),
        optimalAngleDeg: _d(json['optimal_angle_deg']),
        optimalAzimuthDeg: _d(json['optimal_azimuth_deg']),
        systemLossPct: _d(json['system_loss_pct']) ?? 14,
        source: _s(json['source']) ?? '',
        note: _s(json['note']) ?? '',
      );
}

// ---------------------------------------------------------------------------
// Macro
// ---------------------------------------------------------------------------
class GasPoint {
  final String gasDate;
  final double? grfTry1000sm3;
  final double? grfUsd1000sm3;
  final double? tradeVolumeSm3;
  final double? totalEntrySm3;
  final double? totalExitSm3;
  final double? storageStockSm3;

  const GasPoint({
    required this.gasDate,
    this.grfTry1000sm3,
    this.grfUsd1000sm3,
    this.tradeVolumeSm3,
    this.totalEntrySm3,
    this.totalExitSm3,
    this.storageStockSm3,
  });

  factory GasPoint.fromJson(Map<String, dynamic> json) => GasPoint(
        gasDate: _s(json['gas_date']) ?? '',
        grfTry1000sm3: _d(json['grf_try_1000sm3']),
        grfUsd1000sm3: _d(json['grf_usd_1000sm3']),
        tradeVolumeSm3: _d(json['trade_volume_sm3']),
        totalEntrySm3: _d(json['total_entry_sm3']),
        totalExitSm3: _d(json['total_exit_sm3']),
        storageStockSm3: _d(json['storage_stock_sm3']),
      );
}

class GasSummary {
  final int days;
  final int count;
  final GasPoint? latest;
  final double? netFlowSm3;
  final List<GasPoint> items;
  const GasSummary({this.days = 30, this.count = 0, this.latest, this.netFlowSm3, this.items = const []});

  factory GasSummary.fromJson(Map<String, dynamic> json) => GasSummary(
        days: _i(json['days']) ?? 30,
        count: _i(json['count']) ?? 0,
        latest: json['latest'] == null ? null : GasPoint.fromJson(_m(json['latest'])),
        netFlowSm3: _d(json['net_flow_sm3']),
        items: _list(json['items']).map(GasPoint.fromJson).toList(),
      );
}

class DamItem {
  final String statDate;
  final String basinOrDamName;
  final double? activeFillPct;
  final double? prevYearFillPct;
  final double? changeYoyPp;
  final double? inflowM3s;
  final double? energyEquivalentGwh;

  const DamItem({
    required this.statDate,
    required this.basinOrDamName,
    this.activeFillPct,
    this.prevYearFillPct,
    this.changeYoyPp,
    this.inflowM3s,
    this.energyEquivalentGwh,
  });

  factory DamItem.fromJson(Map<String, dynamic> json) => DamItem(
        statDate: _s(json['stat_date']) ?? '',
        basinOrDamName: _s(json['basin_or_dam_name']) ?? '',
        activeFillPct: _d(json['active_fill_pct']),
        prevYearFillPct: _d(json['prev_year_fill_pct']),
        changeYoyPp: _d(json['change_yoy_pp']),
        inflowM3s: _d(json['inflow_m3s']),
        energyEquivalentGwh: _d(json['energy_equivalent_gwh']),
      );
}

class DamsSummary {
  final String? statDate;
  final int count;
  final double? avgActiveFillPct;
  final double? avgPrevYearFillPct;
  final double? totalInflowM3s;
  final double? totalEnergyEquivalentGwh;
  final List<DamItem> items;

  const DamsSummary({
    this.statDate,
    this.count = 0,
    this.avgActiveFillPct,
    this.avgPrevYearFillPct,
    this.totalInflowM3s,
    this.totalEnergyEquivalentGwh,
    this.items = const [],
  });

  factory DamsSummary.fromJson(Map<String, dynamic> json) => DamsSummary(
        statDate: _s(json['stat_date']),
        count: _i(json['count']) ?? 0,
        avgActiveFillPct: _d(json['avg_active_fill_pct']),
        avgPrevYearFillPct: _d(json['avg_prev_year_fill_pct']),
        totalInflowM3s: _d(json['total_inflow_m3s']),
        totalEnergyEquivalentGwh: _d(json['total_energy_equivalent_gwh']),
        items: _list(json['items']).map(DamItem.fromJson).toList(),
      );
}

class TariffItem {
  final int id;
  final String effectiveFrom;
  final String consumerGroup;
  final String? voltageLevel;
  final String? timeType;
  final double? energyKrKwh;
  final double? distributionKrKwh;
  final double? totalKrKwh;

  const TariffItem({
    required this.id,
    required this.effectiveFrom,
    required this.consumerGroup,
    this.voltageLevel,
    this.timeType,
    this.energyKrKwh,
    this.distributionKrKwh,
    this.totalKrKwh,
  });

  factory TariffItem.fromJson(Map<String, dynamic> json) => TariffItem(
        id: _i(json['id']) ?? 0,
        effectiveFrom: _s(json['effective_from']) ?? '',
        consumerGroup: _s(json['consumer_group']) ?? 'other',
        voltageLevel: _s(json['voltage_level']),
        timeType: _s(json['time_type']),
        energyKrKwh: _d(json['energy_kr_kwh']),
        distributionKrKwh: _d(json['distribution_kr_kwh']),
        totalKrKwh: _d(json['total_kr_kwh']),
      );
}

class YekdemCost {
  final String periodDate;
  final double? yekbedTryMwh;
  const YekdemCost({required this.periodDate, this.yekbedTryMwh});

  factory YekdemCost.fromJson(Map<String, dynamic> json) => YekdemCost(
        periodDate: _s(json['period_date']) ?? '',
        yekbedTryMwh: _d(json['yekbed_try_mwh']),
      );
}

class TariffsData {
  final String? effectiveFrom;
  final int count;
  final List<TariffItem> items;
  final YekdemCost? yekdemLatest;
  final List<YekdemCost> yekdemHistory;
  final String disclaimer;

  const TariffsData({
    this.effectiveFrom,
    this.count = 0,
    this.items = const [],
    this.yekdemLatest,
    this.yekdemHistory = const [],
    this.disclaimer = '',
  });

  factory TariffsData.fromJson(Map<String, dynamic> json) => TariffsData(
        effectiveFrom: _s(json['effective_from']),
        count: _i(json['count']) ?? 0,
        items: _list(json['items']).map(TariffItem.fromJson).toList(),
        yekdemLatest: json['yekdem_latest'] == null ? null : YekdemCost.fromJson(_m(json['yekdem_latest'])),
        yekdemHistory: _list(json['yekdem_history']).map(YekdemCost.fromJson).toList(),
        disclaimer: _s(json['disclaimer']) ?? '',
      );
}

class EuropePoint {
  final DateTime timestampUtc;
  final double? trEurMwh;
  final double? grEurMwh;
  final double? bgEurMwh;
  final double? deLuEurMwh;
  final double? flowGrMw;
  final double? flowBgMw;

  const EuropePoint({
    required this.timestampUtc,
    this.trEurMwh,
    this.grEurMwh,
    this.bgEurMwh,
    this.deLuEurMwh,
    this.flowGrMw,
    this.flowBgMw,
  });

  factory EuropePoint.fromJson(Map<String, dynamic> json) => EuropePoint(
        timestampUtc: _dt(json['timestamp_utc']) ?? DateTime.fromMillisecondsSinceEpoch(0, isUtc: true),
        trEurMwh: _d(json['tr_eur_mwh']),
        grEurMwh: _d(json['gr_eur_mwh']),
        bgEurMwh: _d(json['bg_eur_mwh']),
        deLuEurMwh: _d(json['de_lu_eur_mwh']),
        flowGrMw: _d(json['flow_gr_mw']),
        flowBgMw: _d(json['flow_bg_mw']),
      );
}

class EuropeData {
  final int days;
  final int count;
  final Map<String, double?> averages;
  final Map<String, double?> latestSpreads;
  final EuropePoint? latest;
  final List<EuropePoint> items;
  final String note;

  const EuropeData({
    this.days = 7,
    this.count = 0,
    this.averages = const {},
    this.latestSpreads = const {},
    this.latest,
    this.items = const [],
    this.note = '',
  });

  factory EuropeData.fromJson(Map<String, dynamic> json) => EuropeData(
        days: _i(json['days']) ?? 7,
        count: _i(json['count']) ?? 0,
        averages: _m(json['averages_eur_mwh']).map((key, value) => MapEntry(key, _d(value))),
        latestSpreads: _m(json['latest_spreads_eur_mwh']).map((key, value) => MapEntry(key, _d(value))),
        latest: json['latest'] == null ? null : EuropePoint.fromJson(_m(json['latest'])),
        items: _list(json['items']).map(EuropePoint.fromJson).toList(),
        note: _s(json['note']) ?? '',
      );
}

// ---------------------------------------------------------------------------
// Meta / legal
// ---------------------------------------------------------------------------
class LegalData {
  final String appName;
  final String disclaimer;
  final String independenceStatement;
  final List<SourceInfo> sources;
  final List<DataDelayNote> dataDelays;
  final Map<String, String> weatherLicenses;
  final String privacyPolicyUrl;
  final String minimumAppVersion;
  final String contact;

  const LegalData({
    required this.appName,
    required this.disclaimer,
    required this.independenceStatement,
    this.sources = const [],
    this.dataDelays = const [],
    this.weatherLicenses = const {},
    required this.privacyPolicyUrl,
    this.minimumAppVersion = '1.0.0',
    this.contact = '',
  });

  factory LegalData.fromJson(Map<String, dynamic> json) => LegalData(
        appName: _s(json['app_name']) ?? 'Enerji Radar TR',
        disclaimer: _s(json['disclaimer']) ?? '',
        independenceStatement: _s(json['independence_statement']) ?? '',
        sources: _list(json['sources']).map(SourceInfo.fromJson).toList(),
        dataDelays: _list(json['data_delays']).map(DataDelayNote.fromJson).toList(),
        weatherLicenses: _m(json['weather_licenses']).map((key, value) => MapEntry(key, value.toString())),
        privacyPolicyUrl: _s(json['privacy_policy_url']) ?? '',
        minimumAppVersion: _s(json['minimum_app_version']) ?? '1.0.0',
        contact: _s(json['contact']) ?? '',
      );
}

// ---------------------------------------------------------------------------
// User: favorites / alerts
// ---------------------------------------------------------------------------
class FavoriteItem {
  final String entityType;
  final int entityId;
  final String? name;
  final String? detail;
  const FavoriteItem({required this.entityType, required this.entityId, this.name, this.detail});

  factory FavoriteItem.fromJson(Map<String, dynamic> json) => FavoriteItem(
        entityType: _s(json['entity_type']) ?? 'plant',
        entityId: _i(json['entity_id']) ?? 0,
        name: _s(json['name']),
        detail: _s(json['detail']),
      );

  Map<String, dynamic> toJson() => {
        'entity_type': entityType,
        'entity_id': entityId,
        'name': name,
        'detail': detail,
      };

  String get key => '$entityType:$entityId';
}

class AlertItem {
  final int id;
  final String alertType;
  final int? targetId;
  final String? targetType;
  final double? thresholdValue;
  final String? operator;
  final bool isEnabled;
  final DateTime? lastTriggeredAt;
  final String label;

  const AlertItem({
    required this.id,
    required this.alertType,
    this.targetId,
    this.targetType,
    this.thresholdValue,
    this.operator,
    this.isEnabled = true,
    this.lastTriggeredAt,
    required this.label,
  });

  factory AlertItem.fromJson(Map<String, dynamic> json) => AlertItem(
        id: _i(json['id']) ?? 0,
        alertType: _s(json['alert_type']) ?? '',
        targetId: _i(json['target_id']),
        targetType: _s(json['target_type']),
        thresholdValue: _d(json['threshold_value']),
        operator: _s(json['operator']),
        isEnabled: json['is_enabled'] != false,
        lastTriggeredAt: _dt(json['last_triggered_at']),
        label: _s(json['label']) ?? '',
      );

  Map<String, dynamic> toJson() => {
        'id': id,
        'alert_type': alertType,
        'target_id': targetId,
        'target_type': targetType,
        'threshold_value': thresholdValue,
        'operator': operator,
        'is_enabled': isEnabled,
        'last_triggered_at': lastTriggeredAt?.toIso8601String(),
        'label': label,
      };

  AlertItem copyWith({bool? isEnabled}) => AlertItem(
        id: id,
        alertType: alertType,
        targetId: targetId,
        targetType: targetType,
        thresholdValue: thresholdValue,
        operator: operator,
        isEnabled: isEnabled ?? this.isEnabled,
        lastTriggeredAt: lastTriggeredAt,
        label: label,
      );
}

class UserProfile {
  final int id;
  final String firebaseUid;
  final String? email;
  final String? displayName;
  final bool hasFcmToken;
  const UserProfile({required this.id, required this.firebaseUid, this.email, this.displayName, this.hasFcmToken = false});

  factory UserProfile.fromJson(Map<String, dynamic> json) => UserProfile(
        id: _i(json['id']) ?? 0,
        firebaseUid: _s(json['firebase_uid']) ?? '',
        email: _s(json['email']),
        displayName: _s(json['display_name']),
        hasFcmToken: json['has_fcm_token'] == true,
      );
}

class PortfolioPosition {
  String name;
  String fuelType;
  double capacityMw;
  double forecastMwh;
  double? actualMwh;
  bool isYekdem;

  PortfolioPosition({
    required this.name,
    this.fuelType = 'wind',
    this.capacityMw = 100,
    this.forecastMwh = 100,
    this.actualMwh,
    this.isYekdem = false,
  });

  Map<String, dynamic> toJson() => {
        'name': name,
        'fuel_type': fuelType,
        'capacity_mw': capacityMw,
        'forecast_generation_mwh': forecastMwh,
        'actual_generation_mwh': actualMwh,
        'is_yekdem': isYekdem,
      };
}

class PortfolioResult {
  final double ptfAvgTry;
  final double smfAvgTry;
  final double? yekbedTryMwh;
  final double totalEnergyRevenueTry;
  final double totalImbalanceCostTry;
  final double totalNetRevenueTry;
  final List<Map<String, dynamic>> positions;
  final Map<String, dynamic> assumptions;
  final String notes;

  const PortfolioResult({
    required this.ptfAvgTry,
    required this.smfAvgTry,
    this.yekbedTryMwh,
    required this.totalEnergyRevenueTry,
    required this.totalImbalanceCostTry,
    required this.totalNetRevenueTry,
    this.positions = const [],
    this.assumptions = const {},
    this.notes = '',
  });

  factory PortfolioResult.fromJson(Map<String, dynamic> json) => PortfolioResult(
        ptfAvgTry: _d(json['ptf_avg_try']) ?? 0,
        smfAvgTry: _d(json['smf_avg_try']) ?? 0,
        yekbedTryMwh: _d(json['yekbed_try_mwh']),
        totalEnergyRevenueTry: _d(json['total_energy_revenue_try']) ?? 0,
        totalImbalanceCostTry: _d(json['total_imbalance_cost_try']) ?? 0,
        totalNetRevenueTry: _d(json['total_net_revenue_try']) ?? 0,
        positions: _list(json['positions']),
        assumptions: _m(json['assumptions']),
        notes: _s(json['notes']) ?? '',
      );
}

class DemoIndex {
  final String referenceDate;
  final String notice;
  final Map<String, int> districts;
  final List<Map<String, dynamic>> provinces;
  const DemoIndex({
    required this.referenceDate,
    required this.notice,
    this.districts = const {},
    this.provinces = const [],
  });

  factory DemoIndex.fromJson(Map<String, dynamic> json) => DemoIndex(
        referenceDate: _s(json['reference_date']) ?? '',
        notice: _s(json['notice']) ?? '',
        districts: _m(json['districts']).map((key, value) => MapEntry(key, _i(value) ?? 0)),
        provinces: _list(json['provinces']),
      );
}
