import 'package:enerji_radar/core/format.dart';
import 'package:enerji_radar/data/local_store.dart';
import 'package:enerji_radar/data/models.dart';
import 'package:enerji_radar/data/repository.dart';
import 'package:enerji_radar/services/auth_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

Future<({Repository repository, AuthService auth})> _buildRepository({Map<String, Object> prefs = const {}}) async {
  SharedPreferences.setMockInitialValues(prefs);
  final local = await LocalStore.create();
  final auth = AuthService();
  final repository = Repository(local: local, auth: auth, apiBaseUrl: '');
  return (repository: repository, auth: auth);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('Formatting (TR)', () {
    test('numbers, money, percentages and dates', () {
      expect(Fmt.number(1234567.891, decimals: 2), '1.234.567,89');
      expect(Fmt.number(-1234.5, decimals: 1), '-1.234,5');
      expect(Fmt.number(null), '—');
      expect(Fmt.integer(2940.78), '2.941');
      expect(Fmt.money(2940.78, decimals: 0), '2.941 ₺');
      expect(Fmt.mw(120), '120 MW');
      expect(Fmt.pct(52.46), '%52,5');
      expect(Fmt.signed(-61.12, decimals: 0, suffix: ' MW'), '-61 MW');
      expect(Fmt.compact(4947042646, suffix: ' Sm³'), '4,95 milyar Sm³');
      expect(Fmt.compact(2345678, suffix: ' MWh'), '2,35 milyon MWh');
      final utc = DateTime.utc(2026, 12, 15, 21, 5);
      expect(Fmt.time(utc), '00:05');
      expect(Fmt.dayMonth(utc), '16 Ara');
      expect(Fmt.dateLong(utc), '16 Aralık 2026');
      expect(Fmt.isoDateLong('2026-12-16'), '16 Aralık 2026');
      expect(windDirectionLabel(0), 'K');
      expect(windDirectionLabel(90), 'D');
      expect(fuelStyle('wind').label, 'Rüzgar');
      expect(fuelStyle('unknown').label, 'Diğer');
      expect(consumerGroupLabel('street_lighting'), 'Sokak Aydınlatma');
      expect(operatorSymbol('lte'), '≤');
    });
  });

  group('Demo repository (bundled assets)', () {
    test('dashboard summary parses contract fields', () async {
      final env = await _buildRepository();
      expect(env.repository.liveConfigured, isFalse);
      final dashboard = await env.repository.dashboard();
      expect(dashboard.currentPrices.ptfTry, greaterThan(0));
      expect(dashboard.currentPrices.ptfUsd, greaterThan(0));
      expect(dashboard.tomorrowPtf?.hourCount, 24);
      expect(dashboard.marketSignal.drivers.length, 3);
      expect(dashboard.generationMix.items.length, greaterThanOrEqualTo(5));
      expect(dashboard.disclaimer, contains('resmi bağlantılı değildir'));
      expect(env.repository.mode.value, DataMode.demo);
    });

    test('plants filtering & detail', () async {
      final env = await _buildRepository();
      final all = await env.repository.plants();
      expect(all.total, 22);
      final wind = await env.repository.plants(fuelType: 'wind');
      expect(wind.total, 5);
      expect(wind.items.every((p) => p.fuelType == 'wind'), isTrue);
      final search = await env.repository.plants(q: 'karaburun');
      expect(search.total, 1);
      final karaburun = search.items.first;
      expect(karaburun.name, 'Karaburun Rüzgar Santrali');
      expect(karaburun.provinceName, 'İzmir');
      expect(karaburun.operationalMw, 120);
      final outage = await env.repository.plants(hasActiveOutage: true);
      expect(outage.total, 3);
      final sorted = await env.repository.plants(sort: 'name_asc');
      final names = sorted.items.map((p) => p.name).toList();
      expect(names, orderedEquals([...names]..sort()));

      final detail = await env.repository.plantDetail(karaburun.id);
      expect(detail.series.length, 24);
      expect(detail.weather48h, isNotNull);
      expect(detail.labels['capacity_factor'], isNotNull);

      final orgs = await env.repository.organizationLeaderboard();
      expect(orgs.length, 16);
      expect(orgs.first.rank, 1);
    });

    test('weather, wind, macro and solar endpoints', () async {
      final env = await _buildRepository();
      final weather = await env.repository.weatherProvinces();
      expect(weather.items.length, 81);
      final ankara = weather.items.firstWhere((p) => p.name == 'Ankara');
      expect(ankara.plateCode, 6);
      expect(ankara.current?.wind100m, isNotNull);
      expect(ankara.windPotentialIndex, inInclusiveRange(0, 100));

      final location = await env.repository.locationWeather('province', 6, hours: 48);
      expect(location.location.name, 'Ankara');
      expect(location.items.length, 48);

      final district = await env.repository.locationWeather('district', 1103);
      expect(district.location.name, 'Adalar');
      expect(district.location.provinceName, 'İstanbul');

      final ritm = await env.repository.ritm();
      expect(ritm.items, isNotEmpty);
      expect(ritm.resolutionMinutes, 10);

      final gas = await env.repository.gasSummary();
      expect(gas.count, 30);
      expect(gas.latest?.storageStockSm3, greaterThan(4e9));
      final dams = await env.repository.damsSummary();
      expect(dams.items.length, 10);
      final tariffs = await env.repository.tariffs();
      expect(tariffs.yekdemLatest?.yekbedTryMwh, greaterThan(0));
      final europe = await env.repository.europeComparison();
      expect(europe.averages['tr_eur_mwh'], greaterThan(0));
      final solar = await env.repository.solarYield('province', 42);
      expect(solar.name, 'Konya');
      expect(solar.monthlyGwhFor1Mw.length, 12);
      final legal = await env.repository.legal();
      expect(legal.sources, isNotEmpty);
      expect(legal.weatherLicenses.keys, containsAll(['open_data_grib', 'met_norway', 'open_meteo_free']));
    });

    test('favorites resolve names and portfolio simulator matches backend maths', () async {
      final env = await _buildRepository();
      final plant = await env.repository.resolveFavorite('plant', 1);
      expect(plant.name, isNotEmpty);
      final province = await env.repository.resolveFavorite('province', 35);
      expect(province.name, 'İzmir');
      final district = await env.repository.resolveFavorite('district', 1103);
      expect(district.name, 'Adalar');
      expect(district.detail, 'İstanbul');
      final districts = await env.repository.demoDistricts();
      expect(districts.any((d) => d.id == 1171 && d.name == 'Bandırma' && d.provinceName == 'Balıkesir'), isTrue);

      final result = await env.repository.simulatePortfolio([
        PortfolioPosition(name: 'Karaburun RES', fuelType: 'wind', capacityMw: 120, forecastMwh: 240, actualMwh: 220),
        PortfolioPosition(name: 'Karapınar GES', fuelType: 'solar', capacityMw: 1000, forecastMwh: 150, actualMwh: 160, isYekdem: true),
      ]);
      expect(result.ptfAvgTry, greaterThan(0));
      expect(result.yekbedTryMwh, greaterThan(0));
      expect(result.positions.length, 2);
      expect(result.positions.first['price_source'], 'PTF');
      expect(result.positions.last['price_source'], 'YEKBED');
      expect(result.totalImbalanceCostTry, greaterThan(0));
      expect(result.totalNetRevenueTry, closeTo(result.totalEnergyRevenueTry - result.totalImbalanceCostTry, 0.05));
    });
  });
}
