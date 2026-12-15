import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/format.dart';
import '../../data/models.dart';
import '../../state/providers.dart';
import '../../widgets/charts.dart';
import '../../widgets/common.dart';
import '../../widgets/wind_map.dart';

class WindScreen extends ConsumerStatefulWidget {
  const WindScreen({super.key});

  @override
  ConsumerState<WindScreen> createState() => _WindScreenState();
}

class _WindScreenState extends ConsumerState<WindScreen> {
  int _tab = 0;
  int _selectedProvinceId = 35; // İzmir — one of Türkiye's main wind corridors

  @override
  Widget build(BuildContext context) {
    final provinces = ref.watch(weatherProvincesProvider);

    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(weatherProvincesProvider);
        ref.invalidate(ritmProvider('72h'));
        await ref.read(weatherProvincesProvider.future);
      },
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
        children: [
          const DemoNoticeBanner(),
          SegmentedButton<int>(
            showSelectedIcon: false,
            segments: const [
              ButtonSegment(value: 0, label: Text('Rüzgar Haritası'), icon: Icon(Icons.map_outlined, size: 17)),
              ButtonSegment(value: 1, label: Text('RİTM Tahmini'), icon: Icon(Icons.air_rounded, size: 17)),
            ],
            selected: {_tab},
            onSelectionChanged: (selection) => setState(() => _tab = selection.first),
          ),
          const SizedBox(height: 12),
          if (_tab == 0)
            AsyncView<WeatherProvincesData>(
              value: provinces,
              onRetry: () => ref.invalidate(weatherProvincesProvider),
              loadingMessage: '81 il hava durumu yükleniyor…',
              builder: (data) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: _buildMapTab(context, data)),
            )
          else
            _buildRitmTab(context),
        ],
      ),
    );
  }

  List<Widget> _buildMapTab(BuildContext context, WeatherProvincesData data) {
    final theme = Theme.of(context);
    final provinces = data.items;
    if (provinces.isEmpty) {
      return const [
        EmptyStateView(
          icon: Icons.air_rounded,
          title: 'Hava verisi yok',
          message: 'Bu an için il bazlı hava tahmini bulunamadı.',
        ),
      ];
    }
    final byId = {for (final p in provinces) p.provinceId: p};
    final selected = byId[_selectedProvinceId] ?? provinces.first;
    final byName = [...provinces]..sort((a, b) => a.name.compareTo(b.name));
    final byPotential = [...provinces]..sort((a, b) => (b.windPotentialIndex ?? 0).compareTo(a.windPotentialIndex ?? 0));

    return [
      Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
        decoration: BoxDecoration(color: theme.colorScheme.surfaceContainerLowest, borderRadius: BorderRadius.circular(14)),
        child: Row(
          children: [
            const Icon(Icons.location_city_rounded, size: 18),
            const SizedBox(width: 8),
            Text('İl seç', style: theme.textTheme.labelMedium?.copyWith(fontWeight: FontWeight.w700)),
            const SizedBox(width: 8),
            Expanded(
              child: DropdownButtonHideUnderline(
                child: DropdownButton<int>(
                  value: selected.provinceId,
                  isExpanded: true,
                  isDense: true,
                  items: [
                    for (final p in byName)
                      DropdownMenuItem(value: p.provinceId, child: Text('${p.name} (${p.plateCode})', overflow: TextOverflow.ellipsis)),
                  ],
                  onChanged: (value) {
                    if (value != null) setState(() => _selectedProvinceId = value);
                  },
                ),
              ),
            ),
          ],
        ),
      ),
      const SizedBox(height: 10),
      WindMap(
        provinces: provinces,
        selectedProvinceId: selected.provinceId,
        onSelect: (province) => setState(() => _selectedProvinceId = province.provinceId),
        height: 380,
      ),
      const SizedBox(height: 8),
      const WindRegimeLegend(),
      const SizedBox(height: 4),
      Text(
        'Daire rengi: 100 m rüzgar rejimi · Daire boyutu: 24 saatlik rüzgar potansiyel endeksi. '
        'Model: ${selected.provider ?? '—'} · Çalıştırma: ${Fmt.dayMonthTime(selected.modelRunUtc)} (TRT).',
        style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 10.5, height: 1.35),
      ),
      const SizedBox(height: 12),
      _ProvinceDetailCard(province: selected),
      const SizedBox(height: 12),
      SectionCard(
        title: 'Rüzgar Potansiyeli En Yüksek İller',
        subtitle: '24 saatlik potansiyel endeksine göre ilk 10 il',
        child: Column(
          children: [
            for (final province in byPotential.take(10))
              InkWell(
                borderRadius: BorderRadius.circular(8),
                onTap: () => setState(() => _selectedProvinceId = province.provinceId),
                child: Padding(
                  padding: const EdgeInsets.symmetric(vertical: 6),
                  child: Row(
                    children: [
                      Container(
                        width: 9,
                        height: 9,
                        decoration: BoxDecoration(color: windRegimeColor(province.regime), shape: BoxShape.circle),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(province.name, style: theme.textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w700)),
                      ),
                      Text(
                        '${Fmt.number(province.currentWind100m, decimals: 1)} m/s · 24s zirve ${Fmt.number(province.peak24hWind100m, decimals: 1)}',
                        style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
                      ),
                      const SizedBox(width: 8),
                      SizedBox(
                        width: 34,
                        child: Text(
                          Fmt.number(province.windPotentialIndex, decimals: 0),
                          textAlign: TextAlign.right,
                          style: theme.textTheme.labelSmall?.copyWith(fontWeight: FontWeight.w800),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
          ],
        ),
      ),
    ];
  }

  Widget _buildRitmTab(BuildContext context) {
    final ritm = ref.watch(ritmProvider('72h'));
    return AsyncView<RitmData>(
      value: ritm,
      onRetry: () => ref.invalidate(ritmProvider('72h')),
      loadingMessage: 'RİTM tahminleri yükleniyor…',
      builder: (data) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: _ritmContent(context, data)),
    );
  }

  List<Widget> _ritmContent(BuildContext context, RitmData data) {
    final theme = Theme.of(context);
    final forecast = <TimePoint>[];
        final actual = <TimePoint>[];
        final q5 = <TimePoint>[];
        final q95 = <TimePoint>[];
        final q25 = <TimePoint>[];
        final q75 = <TimePoint>[];
        for (final item in data.items) {
          if (item.forecastMw != null) forecast.add(TimePoint(item.timestampUtc, item.forecastMw!));
          if (item.actualMw != null) actual.add(TimePoint(item.timestampUtc, item.actualMw!));
          if (item.q5Mw != null) q5.add(TimePoint(item.timestampUtc, item.q5Mw!));
          if (item.q95Mw != null) q95.add(TimePoint(item.timestampUtc, item.q95Mw!));
          if (item.q25Mw != null) q25.add(TimePoint(item.timestampUtc, item.q25Mw!));
          if (item.q75Mw != null) q75.add(TimePoint(item.timestampUtc, item.q75Mw!));
        }
        return [
          Row(
            children: [
              Expanded(
                child: MetricTile(
                  label: 'Son RİTM Gerçekleşen',
                  value: Fmt.number(data.lastActual?.actualMw, decimals: 1, empty: '—'),
                  sub: 'MW · ${Fmt.dayMonthTime(data.lastActual?.timestampUtc)}',
                  icon: Icons.sensors_rounded,
                  color: const Color(0xFF0EA5A4),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: MetricTile(
                  label: 'Güncel Tahmin',
                  value: Fmt.number(data.latest?.forecastMw, decimals: 1, empty: '—'),
                  sub: 'MW · ${Fmt.dayMonthTime(data.latest?.timestampUtc)}',
                  icon: Icons.online_prediction_rounded,
                  color: const Color(0xFF7C3AED),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          SectionCard(
            title: 'RİTM Rüzgar Üretim Tahmini (${data.range == '72h' ? '72 saat' : '24 saat'})',
            subtitle: '${data.resolutionMinutes} dakikalık çözünürlük · ${data.count} nokta. P5–P95 belirsizlik bantları ve gerçekleşen üretim.',
            child: TimeSeriesChart(
              height: 260,
              series: [
                ChartSeries(label: 'RİTM Tahmini', color: const Color(0xFF7C3AED), points: forecast, fill: true),
                ChartSeries(label: 'Gerçekleşen', color: const Color(0xFF0EA5A4), points: actual),
                if (q95.isNotEmpty) ChartSeries(label: 'P95', color: const Color(0xFFF59E0B), points: q95, dashed: true),
                if (q75.isNotEmpty) ChartSeries(label: 'P75', color: const Color(0xFF94A3B8), points: q75, dashed: true),
                if (q25.isNotEmpty) ChartSeries(label: 'P25', color: const Color(0xFF94A3B8), points: q25, dashed: true),
                if (q5.isNotEmpty) ChartSeries(label: 'P5', color: const Color(0xFFF59E0B), points: q5, dashed: true),
              ],
            ),
          ),
          SectionCard(
            title: 'RİTM Nedir?',
            child: Text(
              'RİTM (Rüzgar Enerjisi İzleme ve Tahmin Merkezi), TEİAŞ/TÜBİTAK MAM tarafından işletilen ve EPİAŞ Şeffaflık Platformu\'nda '
              'yayımlanan 10 dakikalık rüzgar üretim tahminidir. Tahmin, santral bazlı değil Türkiye toplamı içindir; gerçekleşen seri '
              'kısa gecikmeyle eklenir. Kaynak: ${data.source}',
              style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.4),
            ),
          ),
        ];
  }
}

class _ProvinceDetailCard extends StatelessWidget {
  final ProvinceWeather province;
  const _ProvinceDetailCard({required this.province});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final current = province.current;
    final regimeColor = windRegimeColor(province.regime);
    return SectionCard(
      title: '${province.name} — Anlık Rüzgar ve Güneş',
      subtitle: '${province.region} Bölgesi · Plaka ${province.plateCode} · 100 m hub yüksekliği',
      trailing: Pill(text: windRegimeLabel(province.regime), color: regimeColor, filled: true),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                Fmt.number(current?.wind100m, decimals: 1, empty: '—'),
                style: theme.textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900, fontSize: 34, height: 1),
              ),
              const SizedBox(width: 6),
              Padding(
                padding: const EdgeInsets.only(bottom: 3),
                child: Text('m/s', style: theme.textTheme.titleSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
              ),
              const Spacer(),
              Icon(Icons.navigation_rounded, size: 22, color: regimeColor),
              const SizedBox(width: 4),
              Text(
                '${windDirectionLabel(current?.windDir100m)} (${Fmt.number(current?.windDir100m, decimals: 0)}°)',
                style: theme.textTheme.labelMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(child: _MiniStat(label: '80 m', value: '${Fmt.number(current?.wind80m, decimals: 1)} m/s')),
              Expanded(child: _MiniStat(label: '120 m', value: '${Fmt.number(current?.wind120m, decimals: 1)} m/s')),
              Expanded(child: _MiniStat(label: 'Ani Hamle', value: '${Fmt.number(current?.windGust, decimals: 1)} m/s')),
              Expanded(child: _MiniStat(label: 'Sıcaklık', value: '${Fmt.number(current?.tempC, decimals: 1)} °C')),
            ],
          ),
          const Divider(height: 22),
          Row(
            children: [
              Expanded(
                child: _MiniStat(
                  label: '24s Zirve (100m)',
                  value: '${Fmt.number(province.peak24hWind100m, decimals: 1)} m/s',
                  valueColor: const Color(0xFF0891B2),
                ),
              ),
              Expanded(
                child: _MiniStat(label: 'Ort. GHI (24s)', value: '${Fmt.number(province.avg24hGhi, decimals: 0)} W/m²'),
              ),
              Expanded(
                child: _MiniStat(
                  label: 'Potansiyel Endeksi',
                  value: Fmt.number(province.windPotentialIndex, decimals: 0),
                  valueColor: regimeColor,
                ),
              ),
            ],
          ),
          if (province.installedWindMw > 0 || province.installedSolarMw > 0) ...[
            const SizedBox(height: 10),
            Text(
              'Kayıtlı kurulu güç: Rüzgar ${Fmt.mw(province.installedWindMw)} · Güneş ${Fmt.mw(province.installedSolarMw)}',
              style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.3),
            ),
          ],
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: FilledButton.icon(
                  onPressed: () => context.push('/weather/province/${province.provinceId}', extra: province.name),
                  icon: const Icon(Icons.show_chart_rounded, size: 18),
                  label: const Text('48 Saatlik Tahmin & GES'),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _MiniStat extends StatelessWidget {
  final String label;
  final String value;
  final Color? valueColor;
  const _MiniStat({required this.label, required this.value, this.valueColor});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 10.5)),
        const SizedBox(height: 2),
        FittedBox(
          fit: BoxFit.scaleDown,
          alignment: Alignment.centerLeft,
          child: Text(value, style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800, color: valueColor)),
        ),
      ],
    );
  }
}
