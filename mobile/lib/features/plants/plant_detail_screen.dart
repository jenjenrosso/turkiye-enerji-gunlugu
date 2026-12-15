import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/format.dart';
import '../../data/models.dart';
import '../../state/providers.dart';
import '../../widgets/charts.dart';
import '../../widgets/common.dart';

class PlantDetailScreen extends ConsumerStatefulWidget {
  final int plantId;
  const PlantDetailScreen({super.key, required this.plantId});

  @override
  ConsumerState<PlantDetailScreen> createState() => _PlantDetailScreenState();
}

class _PlantDetailScreenState extends ConsumerState<PlantDetailScreen> {
  String _range = '24h';

  @override
  Widget build(BuildContext context) {
    final asyncDetail = ref.watch(plantDetailProvider((id: widget.plantId, range: _range)));
    final user = ref.watch(userProvider);

    return Scaffold(
      appBar: AppBar(
        title: const Text('Santral Detayı'),
        actions: [
          asyncDetail.maybeWhen(
            data: (detail) {
              final isFavorite = user.isFavorite('plant', detail.id);
              return IconButton(
                tooltip: isFavorite ? 'Favorilerden çıkar' : 'Favorilere ekle',
                icon: Icon(
                  isFavorite ? Icons.favorite_rounded : Icons.favorite_border_rounded,
                  color: isFavorite ? const Color(0xFFE11D48) : null,
                ),
                onPressed: () async {
                  final added = await ref
                      .read(userProvider.notifier)
                      .toggleFavorite('plant', detail.id, name: detail.name);
                  if (!context.mounted) return;
                  final error = ref.read(userProvider).error;
                  showAppSnackBar(
                    context,
                    error ?? (added ? 'Favorilere eklendi.' : 'Favorilerden çıkarıldı.'),
                    error: error != null,
                  );
                },
              );
            },
            orElse: () => const SizedBox.shrink(),
          ),
        ],
      ),
      body: AsyncView<PlantDetail>(
        value: asyncDetail,
        onRetry: () => ref.invalidate(plantDetailProvider((id: widget.plantId, range: _range))),
        loadingMessage: 'Santral detayı yükleniyor…',
        builder: (detail) => RefreshIndicator(
          onRefresh: () async {
            ref.invalidate(plantDetailProvider((id: widget.plantId, range: _range)));
            await ref.read(plantDetailProvider((id: widget.plantId, range: _range)).future);
          },
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 28),
            children: [
              _Header(detail: detail),
              const SizedBox(height: 12),
              _RangeSelector(
                range: _range,
                onChanged: (value) => setState(() => _range = value),
              ),
              const SizedBox(height: 12),
              _SummaryGrid(detail: detail),
              const SizedBox(height: 12),
              _GenerationChartCard(detail: detail),
              const SizedBox(height: 12),
              if (detail.series.any((p) => p.capacityFactorPct != null || p.aicUtilizationPct != null))
                _EfficiencyChartCard(detail: detail),
              if (detail.series.any((p) => p.capacityFactorPct != null || p.aicUtilizationPct != null))
                const SizedBox(height: 12),
              _OutagesCard(outages: detail.outages),
              const SizedBox(height: 12),
              if (detail.weather48h != null) ...[
                _WeatherCard(detail: detail),
                const SizedBox(height: 12),
              ],
              _MethodologyCard(detail: detail),
            ],
          ),
        ),
      ),
    );
  }
}

class _Header extends StatelessWidget {
  final PlantDetail detail;
  const _Header({required this.detail});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final style = fuelStyle(detail.fuelType);
    final hasActiveOutage = detail.outages.any((o) => o.isActive);
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(20),
        gradient: LinearGradient(
          colors: [style.color.withValues(alpha: 0.9), style.color.withValues(alpha: 0.62)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.2), borderRadius: BorderRadius.circular(12)),
                child: Icon(style.icon, color: Colors.white, size: 24),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(detail.name, style: theme.textTheme.titleLarge?.copyWith(color: Colors.white, fontSize: 19, height: 1.2)),
                    const SizedBox(height: 3),
                    Text(
                      detail.organizationName ?? '—',
                      style: const TextStyle(color: Colors.white, fontSize: 12.5, fontWeight: FontWeight.w600),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      detail.locationLabel,
                      style: TextStyle(color: Colors.white.withValues(alpha: 0.85), fontSize: 12),
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              _WhitePill(text: '${style.label} · ${Fmt.mw(detail.operationalMw, decimals: 0)} işletmedeki güç'),
              if (detail.isYekdem) const _WhitePill(text: 'YEKDEM kapsamında'),
              if (detail.isHybrid) const _WhitePill(text: 'Hibrit tesis'),
              if (hasActiveOutage)
                _WhitePill(
                  text: 'Aktif arıza: ${Fmt.mw(detail.outages.where((o) => o.isActive).fold<double>(0, (sum, o) => sum + (o.unavailableMw ?? 0)))}',
                  color: const Color(0xFFDC2626),
                ),
            ],
          ),
        ],
      ),
    );
  }
}

class _WhitePill extends StatelessWidget {
  final String text;
  final Color? color;
  const _WhitePill({required this.text, this.color});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
      decoration: BoxDecoration(
        color: color ?? Colors.white.withValues(alpha: 0.2),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Text(
        text,
        style: const TextStyle(color: Colors.white, fontSize: 11.5, fontWeight: FontWeight.w800),
      ),
    );
  }
}

class _RangeSelector extends StatelessWidget {
  final String range;
  final ValueChanged<String> onChanged;
  const _RangeSelector({required this.range, required this.onChanged});

  @override
  Widget build(BuildContext context) {
    return SegmentedButton<String>(
      showSelectedIcon: false,
      segments: const [
        ButtonSegment(value: '24h', label: Text('24 Saat')),
        ButtonSegment(value: '7d', label: Text('7 Gün')),
        ButtonSegment(value: '30d', label: Text('30 Gün')),
      ],
      selected: {range},
      onSelectionChanged: (selection) => onChanged(selection.first),
    );
  }
}

class _SummaryGrid extends StatelessWidget {
  final PlantDetail detail;
  const _SummaryGrid({required this.detail});

  @override
  Widget build(BuildContext context) {
    final hours = (detail.summary['window_hours'] as num?)?.toInt() ?? 24;
    final hourCount = (detail.summary['hour_count'] as num?)?.toInt() ?? detail.series.length;
    final tiles = [
      MetricTile(
        label: 'Toplam Üretim ($hours saat)',
        value: Fmt.mwh(detail.totalGenerationMwh, decimals: 0),
        sub: '$hourCount saatlik kayıt',
        icon: Icons.bolt_rounded,
        color: const Color(0xFF0F766E),
      ),
      MetricTile(
        label: 'Ort. Kapasite Faktörü',
        value: Fmt.pct(detail.avgCapacityFactorPct, decimals: 1),
        sub: 'Payda: EPDK işletmedeki güç',
        icon: Icons.speed_rounded,
        color: const Color(0xFF2563EB),
      ),
      MetricTile(
        label: 'EAK Kullanımı',
        value: Fmt.pct(detail.avgAicUtilizationPct, decimals: 1),
        sub: 'Payda: Emre amade kapasite',
        icon: Icons.tune_rounded,
        color: const Color(0xFF7C3AED),
      ),
      MetricTile(
        label: 'Lisans / İşletmedeki Güç',
        value: '${Fmt.mw(detail.licensedMw, decimals: 0)} / ${Fmt.mw(detail.operationalMw, decimals: 0)}',
        sub: 'EPDK lisans ve işletme gücü',
        icon: Icons.offline_bolt_outlined,
        color: const Color(0xFFD97706),
      ),
    ];
    return GridView.builder(
      shrinkWrap: true,
      physics: const NeverScrollableScrollPhysics(),
      padding: EdgeInsets.zero,
      itemCount: tiles.length,
      gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
        crossAxisCount: 2,
        mainAxisExtent: 108,
        crossAxisSpacing: 8,
        mainAxisSpacing: 8,
      ),
      itemBuilder: (context, index) => tiles[index],
    );
  }
}

class _GenerationChartCard extends StatelessWidget {
  final PlantDetail detail;
  const _GenerationChartCard({required this.detail});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final generation = <TimePoint>[];
    final kgup = <TimePoint>[];
    for (final point in detail.series) {
      if (point.generationMwh != null) generation.add(TimePoint(point.timestampUtc, point.generationMwh!));
      if (point.kgupMwh != null) kgup.add(TimePoint(point.timestampUtc, point.kgupMwh!));
    }
    final avgDeviation = detail.summary['avg_kgup_deviation_mwh'];
    return SectionCard(
      title: 'Saatlik Üretim ve KGÜP',
      subtitle: 'Gerçekleşen üretim ile KGÜP (Kesinleşmiş Gün Öncesi Plan) karşılaştırması · MWh',
      trailing: avgDeviation is num
          ? Pill(
              text: 'Ort. sapma ${Fmt.signed(avgDeviation, decimals: 1)} MWh',
              color: avgDeviation >= 0 ? const Color(0xFF15803D) : const Color(0xFFDC2626),
            )
          : null,
      child: generation.isEmpty
          ? Text('Bu dönem için saatlik üretim verisi yok.', style: theme.textTheme.bodySmall)
          : Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                TimeSeriesChart(
                  height: 220,
                  series: [
                    ChartSeries(label: 'Gerçekleşen Üretim', color: theme.colorScheme.primary, points: generation, fill: true),
                    if (kgup.isNotEmpty) ChartSeries(label: 'KGÜP', color: const Color(0xFFF59E0B), points: kgup, dashed: true),
                  ],
                ),
                const SizedBox(height: 8),
                Text(
                  detail.labels['realtime'] ?? 'Gerçek Zamanlı Üretim (Lisanslı SCADA, ~1–2 saat gecikmeli)',
                  style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 10.5, height: 1.3),
                ),
              ],
            ),
    );
  }
}

class _EfficiencyChartCard extends StatelessWidget {
  final PlantDetail detail;
  const _EfficiencyChartCard({required this.detail});

  @override
  Widget build(BuildContext context) {
    final cf = <TimePoint>[];
    final aic = <TimePoint>[];
    for (final point in detail.series) {
      if (point.capacityFactorPct != null) cf.add(TimePoint(point.timestampUtc, point.capacityFactorPct!));
      if (point.aicUtilizationPct != null) aic.add(TimePoint(point.timestampUtc, point.aicUtilizationPct!));
    }
    return SectionCard(
      title: 'Kapasite Faktörü ve EAK Kullanımı',
      subtitle: 'Kapasite faktörü paydası EPDK işletmedeki güç; EAK kullanımı paydası emre amade kapasite (%).',
      child: TimeSeriesChart(
        height: 190,
        showLegend: true,
        series: [
          ChartSeries(label: 'Kapasite Faktörü', color: const Color(0xFF2563EB), points: cf, fill: true),
          if (aic.isNotEmpty) ChartSeries(label: 'EAK Kullanımı', color: const Color(0xFF7C3AED), points: aic),
        ],
      ),
    );
  }
}

class _OutagesCard extends StatelessWidget {
  final List<PlantOutage> outages;
  const _OutagesCard({required this.outages});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return SectionCard(
      title: 'PMS Arıza / Bakım Bildirimleri',
      subtitle: 'EPİAŞ şeffaflık platformu plansız arıza ve bakım duyuruları',
      trailing: Pill(
        text: '${outages.where((o) => o.isActive).length} aktif / ${outages.length} kayıt',
        color: outages.any((o) => o.isActive) ? const Color(0xFFDC2626) : const Color(0xFF64748B),
      ),
      child: outages.isEmpty
          ? Row(
              children: [
                const Icon(Icons.check_circle_outline_rounded, size: 18, color: Color(0xFF15803D)),
                const SizedBox(width: 8),
                Expanded(
                  child: Text('Bu santral için kayıtlı PMS arıza/bakım duyurusu bulunmuyor.', style: theme.textTheme.bodySmall),
                ),
              ],
            )
          : Column(
              children: [
                for (final outage in outages)
                  Container(
                    margin: const EdgeInsets.only(bottom: 8),
                    padding: const EdgeInsets.all(11),
                    decoration: BoxDecoration(
                      color: outage.isActive
                          ? const Color(0xFFDC2626).withValues(alpha: 0.07)
                          : theme.colorScheme.surfaceContainerLow,
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(
                        color: outage.isActive
                            ? const Color(0xFFDC2626).withValues(alpha: 0.25)
                            : theme.colorScheme.outlineVariant.withValues(alpha: 0.4),
                      ),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                outage.faultType ?? 'PMS Bildirimi',
                                style: theme.textTheme.titleSmall?.copyWith(fontSize: 13, fontWeight: FontWeight.w800),
                              ),
                            ),
                            Pill(
                              text: outage.isActive ? 'AKTİF' : 'SONA ERDİ',
                              color: outage.isActive ? const Color(0xFFDC2626) : const Color(0xFF64748B),
                            ),
                          ],
                        ),
                        if (outage.unavailableMw != null) ...[
                          const SizedBox(height: 4),
                          Text('Devre dışı güç: ${Fmt.mw(outage.unavailableMw)}', style: theme.textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w700)),
                        ],
                        const SizedBox(height: 2),
                        Text(
                          '${Fmt.dayMonthTime(outage.startUtc)} → ${Fmt.dayMonthTime(outage.endUtc)}',
                          style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 11.5),
                        ),
                        if (outage.description != null && outage.description!.isNotEmpty) ...[
                          const SizedBox(height: 4),
                          Text(outage.description!, style: theme.textTheme.bodySmall?.copyWith(height: 1.3)),
                        ],
                      ],
                    ),
                  ),
              ],
            ),
    );
  }
}

class _WeatherCard extends StatelessWidget {
  final PlantDetail detail;
  const _WeatherCard({required this.detail});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final weather = detail.weather48h!;
    final windPoints = <TimePoint>[
      for (final item in weather.items)
        if (item.wind100m != null && item.forecastForUtc != null) TimePoint(item.forecastForUtc!, item.wind100m!),
    ];
    final locationType = weather.locationType ?? (detail.districtId != null ? 'district' : 'province');
    final locationId = weather.locationId ?? detail.districtId ?? detail.provinceId;
    return SectionCard(
      title: 'Hava Tahmini (48 Saat) — ${weather.name}',
      subtitle: '100 m hub yüksekliği rüzgar hızı (m/s) ve güneş ışınımı (GHI)',
      trailing: (locationId != null)
          ? TextButton(
              onPressed: () => context.push('/weather/$locationType/$locationId', extra: weather.name),
              child: const Text('Detay'),
            )
          : null,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: MetricTile(
                  label: 'Maks. 100m Rüzgar',
                  value: Fmt.number(weather.maxWind100m, decimals: 1, empty: '—'),
                  sub: 'm/s (48 saat)',
                  icon: Icons.air_rounded,
                  color: const Color(0xFF0891B2),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: MetricTile(
                  label: 'Ort. GHI',
                  value: Fmt.number(weather.avgGhiWm2, decimals: 0, empty: '—'),
                  sub: 'W/m² (48 saat)',
                  icon: Icons.wb_sunny_outlined,
                  color: const Color(0xFFD97706),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (windPoints.isNotEmpty)
            TimeSeriesChart(
              height: 160,
              series: [ChartSeries(label: '100m rüzgar (m/s)', color: const Color(0xFF0891B2), points: windPoints, fill: true)],
            )
          else
            Text('Hava tahmini noktaları bulunamadı.', style: theme.textTheme.bodySmall),
        ],
      ),
    );
  }
}

class _MethodologyCard extends StatelessWidget {
  final PlantDetail detail;
  const _MethodologyCard({required this.detail});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final labels = detail.labels;
    return SectionCard(
      title: 'Yöntem ve Etiketler',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (final entry in labels.entries)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Padding(padding: EdgeInsets.only(top: 4), child: Icon(Icons.circle, size: 5)),
                  const SizedBox(width: 7),
                  Expanded(child: Text(entry.value, style: theme.textTheme.bodySmall?.copyWith(height: 1.35))),
                ],
              ),
            ),
          if (labels.isEmpty)
            Text('Üretim verisi saatliktir; kapasite faktörü %0–105 aralığına sıkıştırılarak raporlanır.', style: theme.textTheme.bodySmall),
          if (detail.epiasPlantId != null || detail.eicCode != null) ...[
            const SizedBox(height: 6),
            Text(
              'EPİAŞ Santral No: ${detail.epiasPlantId ?? '—'}${detail.eicCode != null ? ' · EIC: ${detail.eicCode}' : ''}',
              style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 10.5),
            ),
          ],
        ],
      ),
    );
  }
}
