import 'package:enerji_radar/app.dart';
import 'package:enerji_radar/data/local_store.dart';
import 'package:enerji_radar/data/repository.dart';
import 'package:enerji_radar/services/auth_service.dart';
import 'package:enerji_radar/state/providers.dart';
import 'package:enerji_radar/widgets/charts.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/services.dart' show rootBundle;
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

Future<({Repository repository, AuthService auth})> _buildRepository() async {
  SharedPreferences.setMockInitialValues({});
  final local = await LocalStore.create();
  final auth = AuthService();
  final repository = Repository(local: local, auth: auth, apiBaseUrl: '');
  return (repository: repository, auth: auth);
}

/// Pumps timed frames (so async demo-asset futures can complete in the fake
/// async zone) and then settles the remaining animations.
Future<void> _settle(WidgetTester tester, {int rounds = 8}) async {
  for (var i = 0; i < rounds; i++) {
    await tester.pump(const Duration(milliseconds: 250));
  }
  await tester.pumpAndSettle(
    const Duration(milliseconds: 100),
    EnginePhase.sendSemanticsUpdate,
    const Duration(seconds: 8),
  );
}

Widget _wrap(Repository repository, AuthService auth) {
  return ProviderScope(
    overrides: [
      repositoryProvider.overrideWithValue(repository),
      authServiceProvider.overrideWithValue(auth),
    ],
    child: const EnerjiRadarApp(),
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    // Asset futures are cached per test zone; clear between widget tests.
    rootBundle.clear();
  });

  group('Charts', () {
    testWidgets('line and bar charts render with sample data', (tester) async {
      final now = DateTime.utc(2026, 12, 15, 12);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: Column(
                children: [
                  TimeSeriesChart(
                    height: 200,
                    series: [
                      ChartSeries(
                        label: 'PTF',
                        color: Colors.teal,
                        fill: true,
                        points: [for (var i = 0; i < 12; i++) TimePoint(now.add(Duration(hours: i)), 2000.0 + i * 100)],
                      ),
                      ChartSeries(
                        label: 'SMF',
                        color: Colors.orange,
                        points: [for (var i = 0; i < 12; i++) TimePoint(now.add(Duration(hours: i)), 2100.0 + i * 80)],
                      ),
                    ],
                  ),
                  const SimpleBarChart(
                    items: [BarDatum('Oca', 10), BarDatum('Şub', 20), BarDatum('Mar', 15)],
                    height: 180,
                  ),
                ],
              ),
            ),
          ),
        ),
      );
      await _settle(tester);
      expect(find.byType(TimeSeriesChart), findsOneWidget);
      expect(find.byType(SimpleBarChart), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });

  group('App flows (demo mode)', () {
    testWidgets('dashboard → plants search → plant detail', (tester) async {
      final env = await _buildRepository();
      await tester.pumpWidget(_wrap(env.repository, env.auth));
      await _settle(tester);

      expect(find.text('Enerji Radar TR'), findsOneWidget);
      expect(find.text('GÜNCEL PTF (Gün Öncesi Piyasa)'), findsOneWidget);
      expect(find.textContaining('DEMO VERİSİ'), findsWidgets);
      expect(find.textContaining('Çevrimdışı demo verisi'), findsOneWidget);

      await tester.tap(find.text('Santraller'));
      await _settle(tester);
      expect(find.text('22 santral · son 24 saat'), findsOneWidget);

      await tester.enterText(find.byType(TextField).first, 'karaburun');
      await tester.pump(const Duration(milliseconds: 450));
      await _settle(tester);
      expect(find.text('1 santral · son 24 saat'), findsOneWidget);
      expect(find.text('Karaburun Rüzgar Santrali'), findsOneWidget);

      await tester.tap(find.text('Karaburun Rüzgar Santrali'));
      await _settle(tester);
      expect(find.text('Santral Detayı'), findsOneWidget);
      expect(find.text('Saatlik Üretim ve KGÜP'), findsOneWidget);
      await tester.drag(find.byType(ListView).last, const Offset(0, -1100));
      await tester.pump();
      expect(find.text('PMS Arıza / Bakım Bildirimleri'), findsOneWidget);
      await tester.drag(find.byType(ListView).last, const Offset(0, -900));
      await tester.pump();
      expect(find.textContaining('Hava Tahmini (48 Saat)'), findsOneWidget);
    });

    testWidgets('macro tabs: gas default and portfolio simulator', (tester) async {
      final env = await _buildRepository();
      await tester.pumpWidget(_wrap(env.repository, env.auth));
      await _settle(tester);

      await tester.tap(find.text('Makro'));
      await _settle(tester);
      expect(find.text('Doğal Gaz Piyasası — Güncel'), findsOneWidget);
      await tester.drag(find.byType(ListView).last, const Offset(0, -700));
      await tester.pump();
      expect(find.text('GRF Fiyat Seyri (30 Gün)'), findsOneWidget);

      await tester.tap(find.text('Portföy'));
      await _settle(tester);
      expect(find.text('Portföy Gelir & Dengesizlik Simülatörü'), findsOneWidget);
      expect(find.text('Karaburun RES'), findsWidgets);
      await tester.drag(find.byType(ListView).last, const Offset(0, -1300));
      await tester.pump();
      expect(find.text('Simülasyon Sonucu'), findsOneWidget);
    });

    testWidgets('profile: local favorites and alert creation work offline', (tester) async {
      final env = await _buildRepository();
      await tester.pumpWidget(_wrap(env.repository, env.auth));
      await _settle(tester);

      await tester.tap(find.text('Profil'));
      await _settle(tester);
      expect(find.text('Hesap'), findsOneWidget);
      expect(find.text('Misafir kullanıcı'), findsOneWidget);
      await tester.drag(find.byType(ListView).last, const Offset(0, -520));
      await tester.pump();
      expect(find.text('Favorilerim'), findsOneWidget);
      expect(find.text('Alarmlarım'), findsOneWidget);

      // Add a local alert via the sheet
      await tester.tap(find.byTooltip('Alarm ekle'));
      await _settle(tester);
      expect(find.text('Alarm Kuralı Oluştur'), findsOneWidget);
      await tester.tap(find.text('PTF eşiği'));
      await _settle(tester);
      await tester.enterText(find.widgetWithText(TextField, 'Eşik (TL/MWh)'), '2800');
      await tester.tap(find.textContaining('Alarmı Kaydet'));
      await _settle(tester);
      expect(find.text('PTF ≥ 2800 TL/MWh olduğunda'), findsOneWidget);

      // Persisted in local store
      final stored = env.repository.local.loadAlerts();
      expect(stored.length, 1);
      expect(stored.first.alertType, 'ptf_threshold');
      expect(stored.first.thresholdValue, 2800);

      // Toggle off persists
      await tester.ensureVisible(find.byType(Switch).first);
      await tester.pump();
      await tester.tap(find.byType(Switch).first);
      await _settle(tester);
      expect(env.repository.local.loadAlerts().first.isEnabled, isFalse);
    });
  });
}
