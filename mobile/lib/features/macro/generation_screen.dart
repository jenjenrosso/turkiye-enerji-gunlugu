import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/format.dart';
import '../../data/models.dart';
import '../../data/repository.dart';
import '../../state/providers.dart';
import '../../widgets/charts.dart';
import '../../widgets/common.dart';

/// Source-by-source generation: hourly licensed SCADA (realtime) vs finalised
/// monthly generation including unlicensed plants (UEVM).
class GenerationScreen extends ConsumerStatefulWidget {
  const GenerationScreen({super.key});

  @override
  ConsumerState<GenerationScreen> createState() => _GenerationScreenState();
}

class _GenerationScreenState extends ConsumerState<GenerationScreen> {
  String _type = 'realtime';
  bool _loading = true;
  String? _error;
  GenerationData? _data;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final result = await ref.read(repositoryProvider).generation(_type);
      if (!mounted) return;
      setState(() {
        _data = result;
        _loading = false;
      });
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _error = error is ApiException ? error.message : 'Üretim verisi yüklenemedi: $error';
        _loading = false;
      });
    }
  }

  void _switchType(String value) {
    if (_type == value) return;
    setState(() => _type = value);
    _load();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Kaynak Bazlı Üretim')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 28),
          children: [
            const DemoNoticeBanner(compact: true),
            SegmentedButton<String>(
              showSelectedIcon: false,
              segments: const [
                ButtonSegment(value: 'realtime', label: Text('Gerçek Zamanlı (SCADA)'), icon: Icon(Icons.sensors_rounded, size: 17)),
                ButtonSegment(value: 'uevm', label: Text('UEVM (Aylık Kesinleşmiş)'), icon: Icon(Icons.verified_outlined, size: 17)),
              ],
              selected: {_type},
              onSelectionChanged: (selection) => _switchType(selection.first),
            ),
            const SizedBox(height: 10),
            Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: _type == 'realtime'
                    ? const Color(0xFF0EA5A4).withValues(alpha: 0.1)
                    : const Color(0xFF7C3AED).withValues(alpha: 0.1),
                borderRadius: BorderRadius.circular(14),
                border: Border.all(
                  color: (_type == 'realtime' ? const Color(0xFF0EA5A4) : const Color(0xFF7C3AED)).withValues(alpha: 0.3),
                ),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(
                    _type == 'realtime' ? Icons.sensors_rounded : Icons.verified_outlined,
                    size: 19,
                    color: _type == 'realtime' ? const Color(0xFF0F766E) : const Color(0xFF6D28D9),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      _type == 'realtime'
                          ? 'Gerçek Zamanlı Üretim (Lisanslı SCADA): Saatlik, ~1–2 saat gecikmeli lisanslı üretim. Lisanssız santraller (çatı GES, lisanssız RES vb.) bu toplama dahil değildir.'
                          : 'Kesinleşmiş Aylık Üretim (UEVM): Lisanssız üretim dahil tüm kaynakları kapsayan, ay kapanışında kesinleşen resmi üretim verisi. Geçmiş ayları ve içinde bulunulan ayın kesinleşmiş kısmını gösterir.',
                      style: theme.textTheme.bodySmall?.copyWith(height: 1.4, fontWeight: FontWeight.w600),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 12),
            if (_loading && _data == null)
              const LoadingView(message: 'Üretim verisi yükleniyor…')
            else if (_error != null)
              ErrorStateView(message: _error!, onRetry: _load)
            else if (_data != null)
              ..._buildContent(context, _data!),
          ],
        ),
      ),
    );
  }

  List<Widget> _buildContent(BuildContext context, GenerationData data) {
    final theme = Theme.of(context);
    final isRealtime = data.dataType == 'realtime';

    // Totals per source over the period.
    final totals = <String, double>{};
    final maxBySource = <String, double>{};
    for (final point in data.items) {
      final value = point.generationMwh ?? 0;
      totals[point.sourceType] = (totals[point.sourceType] ?? 0) + value;
      maxBySource[point.sourceType] = (maxBySource[point.sourceType] ?? 0) > value ? maxBySource[point.sourceType]! : value;
    }
    final sources = totals.keys.where((s) => (maxBySource[s] ?? 0) > 0).toList()
      ..sort((a, b) => (totals[b] ?? 0).compareTo(totals[a] ?? 0));
    final grandTotal = totals.values.fold<double>(0, (sum, v) => sum + v);

    // Chart series: hourly for realtime, daily average for UEVM.
    final series = <ChartSeries>[];
    if (isRealtime) {
      for (final source in sources.take(7)) {
        final points = <TimePoint>[
          for (final point in data.items)
            if (point.sourceType == source && point.generationMwh != null) TimePoint(point.timestampUtc, point.generationMwh!),
        ];
        series.add(ChartSeries(label: fuelStyle(source).label, color: fuelStyle(source).color, points: points));
      }
    } else {
      final buckets = <String, Map<String, List<double>>>{};
      final bucketTime = <String, DateTime>{};
      for (final point in data.items) {
        final local = Fmt.toTr(point.timestampUtc);
        final key = '${local.year}-${local.month.toString().padLeft(2, '0')}-${local.day.toString().padLeft(2, '0')}';
        bucketTime[key] = DateTime.utc(local.year, local.month, local.day);
        final sourceMap = buckets.putIfAbsent(key, () => {});
        sourceMap.putIfAbsent(point.sourceType, () => []).add(point.generationMwh ?? 0);
      }
      final keys = bucketTime.keys.toList()..sort();
      // Daily average MW ≈ average hourly MWh for that day.
      for (final source in sources.take(7)) {
        final points = <TimePoint>[];
        for (final key in keys) {
          final values = buckets[key]?[source];
          if (values != null && values.isNotEmpty) {
            final avg = values.reduce((a, b) => a + b) / values.length;
            points.add(TimePoint(bucketTime[key]!, avg));
          }
        }
        series.add(ChartSeries(label: fuelStyle(source).label, color: fuelStyle(source).color, points: points));
      }
    }

    final latestTimestamp = data.items.isEmpty ? null : data.items.last.timestampUtc;
    final hourCount = isRealtime ? data.count ~/ (sources.isEmpty ? 1 : sources.length) : null;

    return [
      SectionCard(
        title: 'Üretim Özeti',
        subtitle: '${data.label}${latestTimestamp != null ? ' · Son veri: ${Fmt.dayMonthTime(latestTimestamp)}' : ''}',
        trailing: Pill(text: isRealtime ? 'SCADA' : 'UEVM', color: isRealtime ? const Color(0xFF0F766E) : const Color(0xFF7C3AED), filled: true),
        child: GridView.builder(
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          padding: EdgeInsets.zero,
          itemCount: 2,
          gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
            crossAxisCount: 2,
            mainAxisExtent: 108,
            mainAxisSpacing: 8,
            crossAxisSpacing: 8,
          ),
          itemBuilder: (context, index) => [

            MetricTile(
              label: isRealtime ? 'Toplam Üretim (${hourCount ?? '—'} saat)' : 'Toplam Üretim (dönem)',
              value: Fmt.compact(grandTotal, suffix: ' MWh'),
              icon: Icons.bolt_rounded,
              color: const Color(0xFF0F766E),
            ),
            MetricTile(
              label: 'En Büyük Kaynak',
              value: sources.isEmpty ? '—' : fuelStyle(sources.first).label,
              sub: sources.isEmpty ? null : 'Pay: ${Fmt.pct(grandTotal > 0 ? (totals[sources.first] ?? 0) / grandTotal * 100 : 0)}',
              icon: sources.isEmpty ? Icons.bolt : fuelStyle(sources.first).icon,
              color: sources.isEmpty ? null : fuelStyle(sources.first).color,
            ),
                    ][index],
        ),
      ),
      if (series.isNotEmpty)
        SectionCard(
          title: isRealtime ? 'Saatlik Üretim (MWh)' : 'Günlük Ortalama Üretim (MWh)',
          subtitle: isRealtime
              ? 'Kaynak başına saatlik üretim — ${data.count} kayıt'
              : 'UEVM günlük ortalamaları — ${data.count} saatlik kayıt',
          child: TimeSeriesChart(height: 250, series: series, showLegend: true),
        ),
      SectionCard(
        title: 'Kaynak Bazlı Toplam ve Paylar',
        subtitle: isRealtime ? 'Seçili dönemde saatlik üretim toplamları' : 'Dönem içi toplam üretim (lisanssız dahil)',
        child: Column(
          children: [
            for (final source in sources)
              Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Icon(fuelStyle(source).icon, size: 16, color: fuelStyle(source).color),
                        const SizedBox(width: 6),
                        Expanded(child: Text(fuelStyle(source).label, style: theme.textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w700))),
                        Text(
                          Fmt.mwh(totals[source], decimals: 0),
                          style: theme.textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w800),
                        ),
                        SizedBox(
                          width: 56,
                          child: Text(
                            Fmt.pct(grandTotal > 0 ? (totals[source] ?? 0) / grandTotal * 100 : 0),
                            textAlign: TextAlign.right,
                            style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 5),
                    ProgressBar(
                      fraction: grandTotal > 0 ? (totals[source] ?? 0) / grandTotal : 0,
                      color: fuelStyle(source).color,
                      height: 6,
                    ),
                  ],
                ),
              ),
          ],
        ),
      ),
      if (data.consumption.isNotEmpty)
        SectionCard(
          title: isRealtime ? 'Tüketim ve Yük Tahmini (Saatlik)' : 'Tüketim ve Yük Tahmini (Son 24 Saat)',
          subtitle: 'Gerçekleşen tüketim, yük tahmini ve UECM · MWh',
          child: TimeSeriesChart(
            height: 210,
            series: [
              ChartSeries(
                label: 'Gerçekleşen Tüketim',
                color: const Color(0xFF0F766E),
                fill: true,
                points: [
                  for (final c in data.consumption)
                    if (c.realtimeMwh != null) TimePoint(c.timestampUtc, c.realtimeMwh!),
                ],
              ),
              ChartSeries(
                label: 'Yük Tahmini',
                color: const Color(0xFFF59E0B),
                dashed: true,
                points: [
                  for (final c in data.consumption)
                    if (c.loadForecastMwh != null) TimePoint(c.timestampUtc, c.loadForecastMwh!),
                ],
              ),
              ChartSeries(
                label: 'UECM',
                color: const Color(0xFF2563EB),
                dashed: true,
                points: [
                  for (final c in data.consumption)
                    if (c.uecmMwh != null) TimePoint(c.timestampUtc, c.uecmMwh!),
                ],
              ),
            ],
          ),
        ),
    ];
  }
}
