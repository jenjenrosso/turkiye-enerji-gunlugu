import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/format.dart';
import '../../data/models.dart';
import '../../data/repository.dart';
import '../../state/providers.dart';
import '../../widgets/charts.dart';
import '../../widgets/common.dart';

class LocationDetailScreen extends ConsumerStatefulWidget {
  final String locationType;
  final int locationId;
  final String? initialName;

  const LocationDetailScreen({
    super.key,
    required this.locationType,
    required this.locationId,
    this.initialName,
  });

  @override
  ConsumerState<LocationDetailScreen> createState() => _LocationDetailScreenState();
}

class _LocationDetailScreenState extends ConsumerState<LocationDetailScreen> {
  String _metric = 'wind';

  @override
  Widget build(BuildContext context) {
    final args = (type: widget.locationType, id: widget.locationId);
    final weather = ref.watch(locationWeatherProvider(args));
    final solarArgs = (type: widget.locationType, id: widget.locationId);
    final solar = ref.watch(solarYieldProvider(solarArgs));
    final user = ref.watch(userProvider);
    final isFavorite = user.isFavorite(widget.locationType, widget.locationId);

    return Scaffold(
      appBar: AppBar(
        title: Text(widget.initialName ?? 'Hava ve GES Detayı'),
        actions: [
          IconButton(
            tooltip: isFavorite ? 'Favorilerden çıkar' : 'Favorilere ekle',
            icon: Icon(
              isFavorite ? Icons.favorite_rounded : Icons.favorite_border_rounded,
              color: isFavorite ? const Color(0xFFE11D48) : null,
            ),
            onPressed: () async {
              final added = await ref.read(userProvider.notifier).toggleFavorite(
                    widget.locationType,
                    widget.locationId,
                    name: widget.initialName,
                  );
              if (!context.mounted) return;
              final error = ref.read(userProvider).error;
              showAppSnackBar(
                context,
                error ?? (added ? 'Favorilere eklendi.' : 'Favorilerden çıkarıldı.'),
                error: error != null,
              );
            },
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 28),
        children: [
          const DemoNoticeBanner(),
          AsyncView<LocationWeatherData>(
            value: weather,
            onRetry: () => ref.invalidate(locationWeatherProvider(args)),
            loadingMessage: 'Saatlik hava tahmini yükleniyor…',
            builder: (data) => _WeatherBody(
              data: data,
              metric: _metric,
              onMetricChanged: (value) => setState(() => _metric = value),
            ),
          ),
          const SizedBox(height: 12),
          _SolarYieldCard(solar: solar, onRetry: () => ref.invalidate(solarYieldProvider(solarArgs))),
        ],
      ),
    );
  }
}

class _WeatherBody extends StatelessWidget {
  final LocationWeatherData data;
  final String metric;
  final ValueChanged<String> onMetricChanged;

  const _WeatherBody({required this.data, required this.metric, required this.onMetricChanged});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final points = data.items;
    final wind100 = <TimePoint>[];
    final wind120 = <TimePoint>[];
    final gust = <TimePoint>[];
    final ghi = <TimePoint>[];
    final temp = <TimePoint>[];
    for (final item in points) {
      final ts = item.forecastForUtc;
      if (ts == null) continue;
      if (item.wind100m != null) wind100.add(TimePoint(ts, item.wind100m!));
      if (item.wind120m != null) wind120.add(TimePoint(ts, item.wind120m!));
      if (item.windGust != null) gust.add(TimePoint(ts, item.windGust!));
      if (item.ghi != null) ghi.add(TimePoint(ts, item.ghi!));
      if (item.tempC != null) temp.add(TimePoint(ts, item.tempC!));
    }
    final latest = points.isNotEmpty ? points.first : null;
    final location = data.location;

    List<ChartSeries> series;
    String subtitle;
    switch (metric) {
      case 'ghi':
        series = [ChartSeries(label: 'GHI (W/m²)', color: const Color(0xFFF59E0B), points: ghi, fill: true)];
        subtitle = 'Yatay düzleme gelen global güneş ışınımı (W/m²) — 48 saat';
      case 'temp':
        series = [ChartSeries(label: 'Sıcaklık (°C)', color: const Color(0xFFEF4444), points: temp, fill: true)];
        subtitle = '2 m hava sıcaklığı (°C) — 48 saat';
      default:
        series = [
          ChartSeries(label: '100m rüzgar', color: const Color(0xFF0F766E), points: wind100, fill: true),
          if (wind120.isNotEmpty) ChartSeries(label: '120m rüzgar', color: const Color(0xFF2563EB), points: wind120, dashed: true),
          if (gust.isNotEmpty) ChartSeries(label: 'Ani hamle', color: const Color(0xFFF59E0B), points: gust, dashed: true),
        ];
        subtitle = '100 m / 120 m hub yüksekliği rüzgar hızı ve ani hamle (m/s) — 48 saat';
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionCard(
          title: '${location.name}${location.provinceName != null ? ', ${location.provinceName}' : ''}',
          subtitle: '${location.locationType == 'district' ? 'İlçe' : 'İl'} · Sağlayıcı: ${data.provider ?? '—'} · Model çalıştırma: ${Fmt.dayMonthTime(data.modelRunUtc)} (TRT)',
          trailing: latest?.windRegime != null
              ? Pill(
                  text: windRegimeLabel(latest?.windRegime),
                  color: windRegimeColor(latest?.windRegime),
                  filled: true,
                )
              : null,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (data.stormWarning) ...[
                Container(
                  margin: const EdgeInsets.only(bottom: 10),
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: const Color(0xFFDC2626).withValues(alpha: 0.1),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(color: const Color(0xFFDC2626).withValues(alpha: 0.3)),
                  ),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Icon(Icons.warning_amber_rounded, color: Color(0xFFDC2626), size: 18),
                      const SizedBox(width: 7),
                      Expanded(
                        child: Text(
                          'Fırtına / cut-out uyarısı: ${data.stormHours.length} saatte 100 m rüzgar ≥ 25 m/s veya fırtına rejimi bekleniyor. '
                          'Türbin kesme (cut-out) riski nedeniyle üretim kaybı olabilir.',
                          style: theme.textTheme.bodySmall?.copyWith(
                            fontWeight: FontWeight.w700,
                            color: theme.brightness == Brightness.dark ? const Color(0xFFFCA5A5) : const Color(0xFF991B1B),
                            height: 1.35,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
              Row(
                children: [
                  Expanded(
                    child: MetricTile(
                      label: 'Maks. 100m Rüzgar',
                      value: Fmt.number(data.maxWind100m, decimals: 1, empty: '—'),
                      sub: 'm/s',
                      icon: Icons.air_rounded,
                      color: const Color(0xFF0EA5A4),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: MetricTile(
                      label: 'Ort. GHI',
                      value: Fmt.number(data.avgGhiWm2, decimals: 0, empty: '—'),
                      sub: 'W/m²',
                      icon: Icons.wb_sunny_outlined,
                      color: const Color(0xFFD97706),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: MetricTile(
                      label: 'Potansiyel',
                      value: Fmt.number(data.windPotentialIndex, decimals: 0, empty: '—'),
                      sub: '0–100 endeks',
                      icon: Icons.speed_rounded,
                      color: const Color(0xFF7C3AED),
                    ),
                  ),
                ],
              ),
              if (latest != null) ...[
                const SizedBox(height: 10),
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    Pill(text: '${Fmt.dayMonthTime(latest.forecastForUtc)} · ${Fmt.number(latest.wind100m, decimals: 1)} m/s', icon: Icons.schedule_rounded),
                    Pill(text: 'Yön: ${windDirectionLabel(latest.windDir100m)} (${Fmt.number(latest.windDir100m, decimals: 0)}°)', icon: Icons.navigation_rounded),
                    if (latest.tempC != null) Pill(text: '${Fmt.number(latest.tempC, decimals: 1)} °C', icon: Icons.thermostat_rounded),
                  ],
                ),
              ],
            ],
          ),
        ),
        SectionCard(
          title: 'Saatlik Tahmin Grafiği',
          subtitle: subtitle,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              SegmentedButton<String>(
                showSelectedIcon: false,
                segments: const [
                  ButtonSegment(value: 'wind', label: Text('Rüzgar'), icon: Icon(Icons.air_rounded, size: 16)),
                  ButtonSegment(value: 'ghi', label: Text('Güneş'), icon: Icon(Icons.wb_sunny_outlined, size: 16)),
                  ButtonSegment(value: 'temp', label: Text('Sıcaklık'), icon: Icon(Icons.thermostat_rounded, size: 16)),
                ],
                selected: {metric},
                onSelectionChanged: (selection) => onMetricChanged(selection.first),
              ),
              const SizedBox(height: 12),
              TimeSeriesChart(height: 230, series: series),
            ],
          ),
        ),
        const SizedBox(height: 12),
        SectionCard(
          title: 'Saatlik Tahmin Tablosu',
          subtitle: 'İlk ${points.length > 24 ? 24 : points.length} saat (toplam ${data.count} saat) · TRT',
          padding: const EdgeInsets.fromLTRB(14, 16, 14, 8),
          child: Column(
            children: [
              for (final item in points.take(24))
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 5),
                  child: Row(
                    children: [
                      SizedBox(
                        width: 84,
                        child: Text(
                          Fmt.dayMonthTime(item.forecastForUtc),
                          style: theme.textTheme.labelSmall?.copyWith(fontWeight: FontWeight.w700),
                        ),
                      ),
                      Container(
                        width: 7,
                        height: 7,
                        decoration: BoxDecoration(color: windRegimeColor(item.windRegime), shape: BoxShape.circle),
                      ),
                      const SizedBox(width: 5),
                      Expanded(
                        child: Text(
                          '${Fmt.number(item.wind100m, decimals: 1)} m/s · ${Fmt.number(item.windGust, decimals: 1)} hamle',
                          style: theme.textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w600),
                        ),
                      ),
                      Text(
                        '${Fmt.number(item.ghi, decimals: 0)} W/m² · ${Fmt.number(item.tempC, decimals: 0)}°',
                        style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
                      ),
                    ],
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

class _SolarYieldCard extends StatelessWidget {
  final AsyncValue<SolarYieldData> solar;
  final VoidCallback onRetry;
  const _SolarYieldCard({required this.solar, required this.onRetry});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return SectionCard(
      title: 'GES Yıllık Üretim Tahmini (1 MW)',
      subtitle: 'PVGIS v5.2 — Avrupa Komisyonu Ortak Araştırma Merkezi (CC BY 4.0)',
      child: solar.when(
        loading: () => const SizedBox(height: 90, child: Center(child: CircularProgressIndicator())),
        error: (error, _) => ErrorStateView(
          message: error is ApiException ? error.message : 'PVGIS verisi alınamadı.',
          onRetry: onRetry,
          compact: true,
        ),
        data: (data) {
          final monthLabels = ['Oca', 'Şub', 'Mar', 'Nis', 'May', 'Haz', 'Tem', 'Ağu', 'Eyl', 'Eki', 'Kas', 'Ara'];
          final bars = <BarDatum>[
            for (var i = 0; i < data.monthlyGwhFor1Mw.length && i < 12; i++)
              BarDatum(monthLabels[i], data.monthlyGwhFor1Mw[i], color: const Color(0xFFF59E0B)),
          ];
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  Text(
                    Fmt.number(data.annualGwhFor1Mw, decimals: 2),
                    style: theme.textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900, fontSize: 32, height: 1),
                  ),
                  const SizedBox(width: 6),
                  Padding(
                    padding: const EdgeInsets.only(bottom: 4),
                    child: Text('GWh / yıl (1 MW GES)', style: theme.textTheme.titleSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                  ),
                ],
              ),
              const SizedBox(height: 4),
              Text(
                '${Fmt.number(data.annualKwhPerKwp, decimals: 0)} kWh/kWp · optimum eğim ${Fmt.number(data.optimalAngleDeg, decimals: 0)}° · '
                'sistem kaybı ${Fmt.number(data.systemLossPct, decimals: 0)}%${data.optimalAzimuthDeg != null ? ' · azimut ${Fmt.number(data.optimalAzimuthDeg, decimals: 0)}°' : ''}',
                style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35),
              ),
              if (bars.isNotEmpty) ...[
                const SizedBox(height: 12),
                SimpleBarChart(items: bars, height: 170, color: const Color(0xFFF59E0B), unit: 'Aylık üretim (GWh / 1 MW GES)'),
              ],
              const SizedBox(height: 8),
              Text(data.note, style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35, fontSize: 10.5)),
              const SizedBox(height: 4),
              Text('Kaynak: ${data.source}', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 10.5)),
            ],
          );
        },
      ),
    );
  }
}
