import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart' show rootBundle;

import '../core/config.dart';
import '../core/format.dart';
import '../services/auth_service.dart';
import 'local_store.dart';
import 'models.dart';

enum DataMode { checking, live, demo }

class ApiException implements Exception {
  final int? statusCode;
  final String message;
  const ApiException(this.message, {this.statusCode});

  @override
  String toString() => message;
}

class DemoDistrict {
  final int id;
  final String name;
  final String provinceName;
  final int provinceId;
  const DemoDistrict({required this.id, required this.name, required this.provinceName, required this.provinceId});
}

Map<String, dynamic> _asMap(dynamic value) =>
    value is Map ? Map<String, dynamic>.from(value) : <String, dynamic>{};

/// Single data gateway for the whole app.
///
/// * When `API_BASE_URL` is configured the repository talks to the REST API.
/// * On network failures (or when no API URL is compiled in) it transparently
///   serves the bundled deterministic demo assets shipped in `assets/demo/`.
/// * Anonymous favorites/alerts live on-device via [LocalStore]; when Firebase
///   auth + API are both available they sync to `/api/v1/me/*`.
class Repository {
  final LocalStore local;
  final AuthService auth;
  final Dio _dio;
  final bool liveConfigured;
  final ValueNotifier<DataMode> mode;

  DateTime? _circuitOpenUntil;
  final Map<String, dynamic> _demoCache = {};
  DemoIndex? _index;
  static const Duration _circuitCooldown = Duration(seconds: 45);

  Repository({required this.local, required this.auth, Dio? dio, String? apiBaseUrl})
      : liveConfigured = !AppConfig.forceDemo && ((apiBaseUrl ?? AppConfig.apiBaseUrl).isNotEmpty),
        _dio = dio ??
            Dio(
              BaseOptions(
                baseUrl: apiBaseUrl ?? AppConfig.apiBaseUrl,
                connectTimeout: const Duration(seconds: 4),
                receiveTimeout: const Duration(seconds: 9),
                headers: const {'Accept': 'application/json'},
              ),
            ),
        mode = ValueNotifier<DataMode>(
          (!AppConfig.forceDemo && ((apiBaseUrl ?? AppConfig.apiBaseUrl).isNotEmpty))
              ? DataMode.checking
              : DataMode.demo,
        );

  bool get isLive => mode.value == DataMode.live;

  bool get _liveAllowed {
    if (!liveConfigured) return false;
    if (mode.value == DataMode.live) return true;
    final until = _circuitOpenUntil;
    return until == null || DateTime.now().isAfter(until);
  }

  void _markLive() {
    _circuitOpenUntil = null;
    if (mode.value != DataMode.live) mode.value = DataMode.live;
  }

  void _markFailure() {
    _circuitOpenUntil = DateTime.now().add(_circuitCooldown);
    if (mode.value != DataMode.demo) mode.value = DataMode.demo;
  }

  String? _extractError(dynamic data) {
    if (data is Map) {
      final error = data['error'];
      if (error is Map && error['message'] != null) return error['message'].toString();
      final detail = data['detail'];
      if (detail is String) return detail;
      if (detail is List && detail.isNotEmpty) {
        final first = detail.first;
        if (first is Map && first['msg'] != null) return first['msg'].toString();
      }
    }
    return null;
  }

  // -------------------------------------------------------------------------
  // Demo asset access
  // -------------------------------------------------------------------------
  Future<Map<String, dynamic>> _getDemoMap(String asset) async {
    final cached = _demoCache[asset];
    if (cached != null) return cached;
    try {
      final raw = await rootBundle.loadString('assets/demo/$asset');
      final decoded = jsonDecode(raw);
      final map = _asMap(decoded);
      _demoCache[asset] = map;
      return map;
    } catch (_) {
      throw ApiException('Bu içerik için demo veri paketi bulunamadı ($asset).', statusCode: 404);
    }
  }

  /// Raw demo JSON (also used by tests to validate bundled assets).
  Future<Map<String, dynamic>> demoJson(String asset) => _getDemoMap(asset);

  Future<DemoIndex> demoIndex() async {
    if (_index != null) return _index!;
    _index = DemoIndex.fromJson(await _getDemoMap('index.json'));
    return _index!;
  }

  // -------------------------------------------------------------------------
  // Low-level HTTP helpers
  // -------------------------------------------------------------------------
  Future<Map<String, dynamic>?> _tryLive(String path, {Map<String, dynamic>? query}) async {
    if (!_liveAllowed) return null;
    try {
      final response = await _dio.get<dynamic>(path, queryParameters: query);
      final data = response.data;
      if (data is Map) {
        _markLive();
        return _asMap(data);
      }
      _markFailure();
      return null;
    } on DioException catch (error) {
      final status = error.response?.statusCode;
      if (status != null) {
        _markLive();
        throw ApiException(_extractError(error.response?.data) ?? 'İstek başarısız (HTTP $status)', statusCode: status);
      }
      _markFailure();
      return null;
    } catch (_) {
      _markFailure();
      return null;
    }
  }

  Future<Map<String, dynamic>> _get(String asset, String path, {Map<String, dynamic>? query}) async {
    final live = await _tryLive(path, query: query);
    if (live != null) return live;
    return _getDemoMap(asset);
  }

  Future<Map<String, String>> _authHeaders() async {
    final token = await auth.getIdToken();
    if (token == null) {
      throw const ApiException('Oturum bulunamadı. Lütfen tekrar giriş yapın.', statusCode: 401);
    }
    return {'Authorization': 'Bearer $token'};
  }

  Future<Map<String, dynamic>> _authRequest(
    String method,
    String path, {
    Object? body,
    Map<String, dynamic>? query,
  }) async {
    final headers = await _authHeaders();
    try {
      final response = await _dio.request<dynamic>(
        path,
        data: body,
        queryParameters: query,
        options: Options(method: method, headers: headers),
      );
      return _asMap(response.data);
    } on DioException catch (error) {
      final status = error.response?.statusCode;
      throw ApiException(
        _extractError(error.response?.data) ?? 'Sunucuya ulaşılamadı (HTTP ${status ?? '?'})',
        statusCode: status,
      );
    }
  }

  // -------------------------------------------------------------------------
  // Public read endpoints
  // -------------------------------------------------------------------------
  Future<DashboardData> dashboard() async =>
      DashboardData.fromJson(await _get('dashboard_summary.json', '/api/v1/dashboard/summary'));

  Future<MarketPricesData> marketPrices({String? start, String? end}) async {
    final query = <String, dynamic>{};
    if (start != null) query['start'] = start;
    if (end != null) query['end'] = end;
    final json = await _get('markets_prices.json', '/api/v1/markets/prices', query: query.isEmpty ? null : query);
    return MarketPricesData.fromJson(json);
  }

  Future<GenerationData> generation(String dataType) async {
    final asset = dataType == 'uevm' ? 'markets_generation_uevm.json' : 'markets_generation_realtime.json';
    final json = await _get(asset, '/api/v1/markets/generation', query: {'data_type': dataType});
    return GenerationData.fromJson(json);
  }

  Future<PlantListData> plants({
    String? q,
    String? fuelType,
    String period = '24h',
    String sort = 'generation_desc',
    bool? isYekdem,
    bool? hasActiveOutage,
  }) async {
    final query = <String, dynamic>{'period': period, 'sort': sort, 'page': 1, 'page_size': 100};
    if (q != null && q.trim().isNotEmpty) query['q'] = q.trim();
    if (fuelType != null) query['fuel_type'] = fuelType;
    if (isYekdem != null) query['is_yekdem'] = isYekdem;
    if (hasActiveOutage != null) query['has_active_outage'] = hasActiveOutage;

    final live = await _tryLive('/api/v1/plants', query: query);
    if (live != null) return PlantListData.fromJson(live);

    final json = await _getDemoMap('plants.json');
    var items = (json['items'] as List? ?? [])
        .whereType<Map>()
        .map((e) => Plant.fromJson(Map<String, dynamic>.from(e)))
        .toList();
    final queryText = q?.trim().toLowerCase();
    if (queryText != null && queryText.isNotEmpty) {
      items = items
          .where((p) =>
              p.name.toLowerCase().contains(queryText) ||
              (p.organizationName ?? '').toLowerCase().contains(queryText))
          .toList();
    }
    if (fuelType != null) items = items.where((p) => p.fuelType == fuelType).toList();
    if (isYekdem != null) items = items.where((p) => p.isYekdem == isYekdem).toList();
    if (hasActiveOutage != null) items = items.where((p) => p.hasActiveOutage == hasActiveOutage).toList();
    switch (sort) {
      case 'cf_desc':
        items.sort((a, b) => (b.avgCapacityFactorPct ?? -1).compareTo(a.avgCapacityFactorPct ?? -1));
      case 'operational_mw_desc':
        items.sort((a, b) => (b.operationalMw ?? 0).compareTo(a.operationalMw ?? 0));
      case 'name_asc':
        items.sort((a, b) => a.name.compareTo(b.name));
      default:
        items.sort((a, b) => b.totalGenerationMwh.compareTo(a.totalGenerationMwh));
    }
    return PlantListData(total: items.length, page: 1, pageSize: items.length, period: period, items: items);
  }

  Future<PlantDetail> plantDetail(int id, {String range = '24h'}) async {
    final json = await _get('plants/plant_$id.json', '/api/v1/plants/$id', query: {'range': range});
    return PlantDetail.fromJson(json);
  }

  Future<LeaderboardData> plantLeaderboard({String period = '24h'}) async {
    final asset = period == '7d' ? 'plants_leaderboard_7d.json' : 'plants_leaderboard_24h.json';
    final json = await _get(asset, '/api/v1/plants/leaderboard', query: {'period': period, 'limit': 20});
    return LeaderboardData.fromJson(json);
  }

  Future<List<OrganizationLeaderboardItem>> organizationLeaderboard() async {
    final json = await _get('organizations_leaderboard.json', '/api/v1/organizations/leaderboard', query: {'range': '24h', 'limit': 50});
    return (json['items'] as List? ?? [])
        .whereType<Map>()
        .map((e) => OrganizationLeaderboardItem.fromJson(Map<String, dynamic>.from(e)))
        .toList();
  }

  Future<RitmData> ritm({String range = '72h'}) async {
    final json = await _get('wind_ritm.json', '/api/v1/wind/ritm', query: {'range': range});
    return RitmData.fromJson(json);
  }

  Future<WeatherProvincesData> weatherProvinces() async =>
      WeatherProvincesData.fromJson(await _get('weather_provinces.json', '/api/v1/weather/provinces'));

  Future<LocationWeatherData> locationWeather(String locationType, int locationId, {int hours = 48}) async {
    final asset = 'weather/${locationType}s/${locationType}_$locationId.json';
    final json = await _get(asset, '/api/v1/weather/locations/$locationType/$locationId', query: {'hours': hours});
    return LocationWeatherData.fromJson(json);
  }

  Future<SolarYieldData> solarYield(String locationType, int locationId) async {
    final json = await _get('solar/${locationType}_$locationId.json', '/api/v1/solar/yield/$locationType/$locationId');
    return SolarYieldData.fromJson(json);
  }

  Future<GasSummary> gasSummary() async =>
      GasSummary.fromJson(await _get('gas_summary.json', '/api/v1/gas/summary', query: {'days': 30}));

  Future<DamsSummary> damsSummary() async => DamsSummary.fromJson(await _get('dams_summary.json', '/api/v1/dams/summary'));

  Future<TariffsData> tariffs() async => TariffsData.fromJson(await _get('tariffs.json', '/api/v1/tariffs'));

  Future<EuropeData> europeComparison() async =>
      EuropeData.fromJson(await _get('europe_comparison.json', '/api/v1/europe/comparison', query: {'days': 7}));

  Future<LegalData> legal() async => LegalData.fromJson(await _get('meta_legal.json', '/api/v1/meta/legal'));

  // -------------------------------------------------------------------------
  // Demo-mode name resolution for favorites
  // -------------------------------------------------------------------------
  Future<FavoriteItem> resolveFavorite(String entityType, int entityId) async {
    if (entityType == 'plant') {
      final json = await _getDemoMap('plants.json');
      final list = (json['items'] as List? ?? []).whereType<Map>();
      for (final raw in list) {
        final plant = Plant.fromJson(Map<String, dynamic>.from(raw));
        if (plant.id == entityId) {
          return FavoriteItem(
            entityType: entityType,
            entityId: entityId,
            name: plant.name,
            detail: '${fuelStyle(plant.fuelType).label} · ${plant.locationLabel}',
          );
        }
      }
      throw const ApiException('Santral bulunamadı.', statusCode: 404);
    }
    final index = await demoIndex();
    final provinces = (index.provinces as List? ?? const []);
    String? provinceNameFor(int plate) {
      for (final entry in provinces) {
        if (entry is Map && entry['id'] == plate) return entry['name']?.toString();
      }
      return null;
    }

    if (entityType == 'province') {
      final name = provinceNameFor(entityId);
      if (name == null) throw const ApiException('İl bulunamadı.', statusCode: 404);
      String? region;
      try {
        final weather = await weatherProvinces();
        region = weather.items.where((p) => p.provinceId == entityId).map((p) => p.region).firstOrNull;
      } catch (_) {
        region = null;
      }
      return FavoriteItem(entityType: entityType, entityId: entityId, name: name, detail: region);
    }
    if (entityType == 'district') {
      for (final entry in index.districts.entries) {
        if (entry.value == entityId) {
          final parts = entry.key.split('|');
          final name = parts.first;
          final plate = int.tryParse(parts.length > 1 ? parts[1] : '') ?? 0;
          return FavoriteItem(entityType: entityType, entityId: entityId, name: name, detail: provinceNameFor(plate));
        }
      }
      throw const ApiException('İlçe bulunamadı (demo paketinde yalnızca seçili ilçeler vardır).', statusCode: 404);
    }
    throw const ApiException('Geçersiz favori türü.', statusCode: 422);
  }

  Future<List<DemoDistrict>> demoDistricts() async {
    final index = await demoIndex();
    final provinces = (index.provinces as List? ?? const []);
    String provinceName(int plate) {
      for (final entry in provinces) {
        if (entry is Map && entry['id'] == plate) return entry['name']?.toString() ?? '';
      }
      return '';
    }

    final result = <DemoDistrict>[];
    for (final entry in index.districts.entries) {
      final parts = entry.key.split('|');
      final plate = int.tryParse(parts.length > 1 ? parts[1] : '') ?? 0;
      result.add(DemoDistrict(id: entry.value, name: parts.first, provinceName: provinceName(plate), provinceId: plate));
    }
    result.sort((a, b) => '${a.provinceName} ${a.name}'.compareTo('${b.provinceName} ${b.name}'));
    return result;
  }

  // -------------------------------------------------------------------------
  // Authenticated endpoints (live mode only)
  // -------------------------------------------------------------------------
  Future<UserProfile> syncUser({String? fcmToken, String? displayName}) async {
    final json = await _authRequest('POST', '/api/v1/auth/sync', body: {
      'fcm_token': fcmToken,
      'display_name': displayName,
    });
    return UserProfile.fromJson(json);
  }

  Future<List<FavoriteItem>> remoteFavorites() async {
    final json = await _authRequest('GET', '/api/v1/me/favorites');
    return (json['items'] as List? ?? [])
        .whereType<Map>()
        .map((e) => FavoriteItem.fromJson(Map<String, dynamic>.from(e)))
        .toList();
  }

  Future<FavoriteItem> remoteAddFavorite(String entityType, int entityId) async {
    final json = await _authRequest('POST', '/api/v1/me/favorites', body: {'entity_type': entityType, 'entity_id': entityId});
    return FavoriteItem.fromJson(json);
  }

  Future<void> remoteRemoveFavorite(String entityType, int entityId) async {
    await _authRequest('DELETE', '/api/v1/me/favorites/$entityType/$entityId');
  }

  Future<List<AlertItem>> remoteAlerts() async {
    final json = await _authRequest('GET', '/api/v1/me/alerts');
    return (json['items'] as List? ?? [])
        .whereType<Map>()
        .map((e) => AlertItem.fromJson(Map<String, dynamic>.from(e)))
        .toList();
  }

  Future<AlertItem> remoteCreateAlert(Map<String, dynamic> payload) async =>
      AlertItem.fromJson(await _authRequest('POST', '/api/v1/me/alerts', body: payload));

  Future<AlertItem> remoteUpdateAlert(int id, Map<String, dynamic> payload) async =>
      AlertItem.fromJson(await _authRequest('PATCH', '/api/v1/me/alerts/$id', body: payload));

  Future<void> remoteDeleteAlert(int id) async {
    await _authRequest('DELETE', '/api/v1/me/alerts/$id');
  }

  // -------------------------------------------------------------------------
  // Portfolio simulator (live endpoint or local mirror of the backend maths)
  // -------------------------------------------------------------------------
  Future<PortfolioResult> simulatePortfolio(List<PortfolioPosition> positions, {double imbalancePenaltyFactor = 1.0}) async {
    if (_liveAllowed) {
      try {
        final response = await _dio.post<dynamic>(
          '/api/v1/portfolio/simulate',
          data: {
            'positions': positions.map((p) => p.toJson()).toList(),
            'imbalance_penalty_factor': imbalancePenaltyFactor,
          },
        );
        final data = response.data;
        if (data is Map) {
          _markLive();
          return PortfolioResult.fromJson(_asMap(data));
        }
      } on DioException catch (error) {
        final status = error.response?.statusCode;
        final message = _extractError(error.response?.data);
        if (status != null && status != 503 && status != 502 && status != 504) {
          _markLive();
          throw ApiException(message ?? 'Simülasyon başarısız (HTTP $status)', statusCode: status);
        }
        if (message != null) {
          throw ApiException(message, statusCode: status);
        }
        _markFailure();
      } catch (error) {
        if (error is ApiException) rethrow;
        _markFailure();
      }
    }
    return _demoSimulate(positions, imbalancePenaltyFactor);
  }

  Future<PortfolioResult> _demoSimulate(List<PortfolioPosition> positions, double factor) async {
    if (positions.isEmpty) throw const ApiException('En az bir pozisyon gerekli.', statusCode: 422);
    if (factor <= 0) throw const ApiException('Dengesizlik katsayısı pozitif olmalı.', statusCode: 422);
    final pricesJson = await _getDemoMap('markets_prices.json');
    final priceItems = (pricesJson['items'] as List? ?? []).whereType<Map>();
    double? meanOf(String key) {
      final values = priceItems.map((e) => e[key]).whereType<num>().map((e) => e.toDouble()).toList();
      if (values.isEmpty) return null;
      return values.reduce((a, b) => a + b) / values.length;
    }

    final ptfAvg = meanOf('ptf_try');
    if (ptfAvg == null) throw const ApiException('Fiyat verisi bulunamadı (ptf_try yok).', statusCode: 422);
    final smfAvg = meanOf('smf_try') ?? ptfAvg;
    double? yekbed;
    try {
      final tariffsJson = await _getDemoMap('tariffs.json');
      final latest = tariffsJson['yekdem_latest'];
      if (latest is Map && latest['yekbed_try_mwh'] is num) yekbed = (latest['yekbed_try_mwh'] as num).toDouble();
    } catch (_) {
      yekbed = null;
    }

    double round2(double value) => (value * 100).roundToDouble() / 100;
    final items = <Map<String, dynamic>>[];
    var totalRevenue = 0.0;
    var totalImbalance = 0.0;
    for (final position in positions) {
      final actual = position.actualMwh ?? position.forecastMwh;
      final useYekdem = position.isYekdem && yekbed != null;
      final appliedPrice = useYekdem ? yekbed : ptfAvg;
      final energyRevenue = actual * appliedPrice;
      final deviation = actual - position.forecastMwh;
      final shortfall = (position.forecastMwh - actual).clamp(0.0, double.infinity).toDouble();
      final surplus = (actual - position.forecastMwh).clamp(0.0, double.infinity).toDouble();
      final imbalanceCost = shortfall * smfAvg * factor + surplus * ptfAvg * 0.10;
      final net = energyRevenue - imbalanceCost;
      totalRevenue += energyRevenue;
      totalImbalance += imbalanceCost;
      items.add({
        'name': position.name,
        'fuel_type': position.fuelType,
        'capacity_mw': round2(position.capacityMw),
        'is_yekdem': position.isYekdem,
        'price_source': useYekdem ? 'YEKBED' : 'PTF',
        'forecast_generation_mwh': round2(position.forecastMwh),
        'actual_generation_mwh': round2(actual),
        'deviation_mwh': round2(deviation),
        'applied_price_try_mwh': round2(appliedPrice),
        'energy_revenue_try': round2(energyRevenue),
        'imbalance_cost_try': round2(imbalanceCost),
        'net_revenue_try': round2(net),
        'realized_price_try_mwh': actual > 1e-9 ? round2(net / actual) : null,
      });
    }
    return PortfolioResult(
      ptfAvgTry: round2(ptfAvg),
      smfAvgTry: round2(smfAvg),
      yekbedTryMwh: yekbed == null ? null : round2(yekbed),
      totalEnergyRevenueTry: round2(totalRevenue),
      totalImbalanceCostTry: round2(totalImbalance),
      totalNetRevenueTry: round2(totalRevenue - totalImbalance),
      positions: items,
      assumptions: {
        'period': 'Son 24 saat ortalaması (demo)',
        'price_basis': 'PTF (merchant) / YEKBED (YEKDEM) ortalaması',
        'imbalance_penalty_factor': factor,
        'shortfall_charge': 'SMF × faktör',
        'surplus_charge': 'PTF × 0.10 (temkinli marj)',
      },
      notes: 'Basitleştirilmiş tahmini simülasyondur; resmi uzlaştırma/KUPST hesabı değildir, yatırım tavsiyesi değildir.',
    );
  }
}
