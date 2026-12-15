import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/format.dart';
import '../../data/models.dart';
import '../../state/providers.dart';
import '../../widgets/charts.dart';
import '../../widgets/common.dart';

class DashboardScreen extends ConsumerWidget {
  const DashboardScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final dashboard = ref.watch(dashboardProvider);
    final prices = ref.watch(marketPricesProvider);

    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(dashboardProvider);
        ref.invalidate(marketPricesProvider);
        await ref.read(dashboardProvider.future);
      },
      child: AsyncView<DashboardData>(
        value: dashboard,
        onRetry: () => ref.invalidate(dashboardProvider),
        loadingMessage: 'Piyasa özeti yükleniyor…',
        builder: (data) => ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
          children: [
            const DemoNoticeBanner(),
            _PriceHero(data: data),
            const SizedBox(height: 12),
            _PriceMetricsGrid(data: data),
            const SizedBox(height: 12),
            _TomorrowPtfCard(tomorrow: data.tomorrowPtf),
            const SizedBox(height: 12),
            _SignalCard(signal: data.marketSignal),
            const SizedBox(height: 12),
            _PriceHistoryCard(prices: prices, onRetry: () => ref.invalidate(marketPricesProvider)),
            const SizedBox(height: 12),
            _GenerationMixCard(mix: data.generationMix),
            const SizedBox(height: 12),
            _ConsumptionCard(consumption: data.consumption),
            const SizedBox(height: 12),
            _FreshnessCard(data: data),
            const SizedBox(height: 12),
            SourceListFooter(sources: data.sources, disclaimer: data.disclaimer),
          ],
        ),
      ),
    );
  }
}

class _PriceHero extends StatelessWidget {
  final DashboardData data;
  const _PriceHero({required this.data});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final price = data.currentPrices;
    return Container(
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(22),
        gradient: LinearGradient(
          colors: theme.brightness == Brightness.dark
              ? [const Color(0xFF0F3D3A), const Color(0xFF112A3F)]
              : [const Color(0xFF0F766E), const Color(0xFF0B4F5C)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        boxShadow: [
          BoxShadow(color: const Color(0xFF0F766E).withValues(alpha: 0.25), blurRadius: 18, offset: const Offset(0, 8)),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.bolt_rounded, color: Color(0xFFFDE68A), size: 20),
              const SizedBox(width: 6),
              const Expanded(
                child: Text(
                  'GÜNCEL PTF (Gün Öncesi Piyasa)',
                  style: TextStyle(color: Colors.white70, fontSize: 11.5, fontWeight: FontWeight.w800, letterSpacing: 0.5),
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.16),
                  borderRadius: BorderRadius.circular(20),
                ),
                child: Text(
                  price.isFinalized ? 'KESİNLEŞTİ' : 'GEÇİCİ',
                  style: const TextStyle(color: Colors.white, fontSize: 10, fontWeight: FontWeight.w800),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Expanded(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  alignment: Alignment.centerLeft,
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.baseline,
                    textBaseline: TextBaseline.alphabetic,
                    children: [
                      Text(
                        Fmt.number(price.ptfTry, decimals: 2),
                        style: const TextStyle(color: Colors.white, fontSize: 38, fontWeight: FontWeight.w900, letterSpacing: -1),
                      ),
                      const SizedBox(width: 6),
                      const Text('TL/MWh', style: TextStyle(color: Colors.white70, fontSize: 14, fontWeight: FontWeight.w700)),
                    ],
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: [
              _HeroChip(icon: Icons.attach_money_rounded, text: '\$${Fmt.number(price.ptfUsd, decimals: 2)}/MWh'),
              _HeroChip(icon: Icons.euro_rounded, text: '€${Fmt.number(price.ptfEur, decimals: 2)}/MWh'),
              _HeroChip(icon: Icons.schedule_rounded, text: Fmt.dayMonthTime(price.timestampUtc)),
            ],
          ),
          if (data.lastFinalizedPrices != null) ...[
            const SizedBox(height: 12),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
              decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.1), borderRadius: BorderRadius.circular(10)),
              child: Row(
                children: [
                  const Icon(Icons.verified_rounded, color: Colors.white70, size: 15),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      'Son kesinleşen PTF: ${Fmt.money(data.lastFinalizedPrices!.ptfTry, decimals: 2)}/MWh · ${Fmt.dayMonthTime(data.lastFinalizedPrices!.timestampUtc)}',
                      style: const TextStyle(color: Colors.white70, fontSize: 11.5, fontWeight: FontWeight.w600),
                    ),
                  ),
                ],
              ),
            ),
          ],
          const SizedBox(height: 8),
          Text(
            'As of: ${Fmt.dayMonthTime(data.asOfUtc)} (TRT)',
            style: TextStyle(color: Colors.white.withValues(alpha: 0.55), fontSize: 10.5, fontWeight: FontWeight.w600),
          ),
        ],
      ),
    );
  }
}

class _HeroChip extends StatelessWidget {
  final IconData icon;
  final String text;
  const _HeroChip({required this.icon, required this.text});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
      decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.14), borderRadius: BorderRadius.circular(20)),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, color: Colors.white, size: 14),
          const SizedBox(width: 4),
          Text(text, style: const TextStyle(color: Colors.white, fontSize: 12, fontWeight: FontWeight.w700)),
        ],
      ),
    );
  }
}

class _PriceMetricsGrid extends StatelessWidget {
  final DashboardData data;
  const _PriceMetricsGrid({required this.data});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final price = data.currentPrices;
    final smf = data.lastSmf?.smfTry ?? price.smfTry;
    final direction = price.systemDirection ?? data.lastFinalizedPrices?.systemDirection;
    final directionColor = direction == 'deficit'
        ? const Color(0xFFDC2626)
        : (direction == 'surplus' ? const Color(0xFF2563EB) : theme.colorScheme.primary);
    final tiles = <Widget>[
      MetricTile(
        label: 'SMF (Dengeleme Güç Piyasası)',
        value: Fmt.money(smf, decimals: 0),
        sub: 'Saatlik ort. sistem marjinal fiyatı',
        icon: Icons.balance_rounded,
        color: const Color(0xFF2563EB),
      ),
      MetricTile(
        label: 'Sistem Yönü',
        value: directionLabel(direction).split(' (').first,
        sub: 'Pozitif: ${Fmt.money(price.posImbalanceTry)} · Negatif: ${Fmt.money(price.negImbalanceTry)}',
        icon: direction == 'deficit' ? Icons.trending_up_rounded : Icons.trending_down_rounded,
        color: directionColor,
      ),
      MetricTile(
        label: 'GİP AOF (Ağırlıklı Ort.)',
        value: Fmt.money(price.gipAofTry, decimals: 0),
        sub: 'Gün içi piyasa ağırlıklı ortalama fiyat',
        icon: Icons.show_chart_rounded,
        color: const Color(0xFF7C3AED),
      ),
      MetricTile(
        label: 'YAL / YAT',
        value: '${Fmt.mwh(price.yalMwh, decimals: 0)}\n${Fmt.mwh(price.yatMwh, decimals: 0)}',
        sub: 'Yük alma / yük atma talimat miktarı',
        icon: Icons.swap_vert_rounded,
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

class _TomorrowPtfCard extends StatelessWidget {
  final TomorrowPtf? tomorrow;
  const _TomorrowPtfCard({required this.tomorrow});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final value = tomorrow;
    final published = value != null && value.hourCount > 0 && value.averageTry != null;
    return SectionCard(
      title: 'Yarınki PTF (Gün Öncesi)',
      subtitle: published ? '${Fmt.isoDateLong(value.date)} · ${value.hourCount} saatlik saatlik fiyat açıklandı' : 'Henüz yayımlanmadı',
      trailing: Pill(
        text: published ? 'YAYIMLANDI' : 'BEKLENİYOR',
        color: published ? const Color(0xFF15803D) : const Color(0xFF64748B),
        icon: published ? Icons.check_circle_outline_rounded : Icons.hourglass_empty_rounded,
      ),
      child: published
          ? Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('Ortalama', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                      Text(
                        '${Fmt.money(value.averageTry, decimals: 0)}/MWh',
                        style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800, fontSize: 20),
                      ),
                    ],
                  ),
                ),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('En düşük – En yüksek', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                      Text(
                        '${Fmt.money(value.minTry, decimals: 0)} – ${Fmt.money(value.maxTry, decimals: 0)}',
                        style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800),
                      ),
                    ],
                  ),
                ),
              ],
            )
          : Text(
              "Gün öncesi piyasa yarınki saatlik PTF'leri genellikle 14:00 (TRT) civarında yayımlanır. Bu ekran yayımlandığı anda otomatik güncellenir.",
              style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.4),
            ),
    );
  }
}

class _SignalCard extends StatelessWidget {
  final MarketSignal signal;
  const _SignalCard({required this.signal});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = signalColor(signal.signal);
    return SectionCard(
      title: 'Piyasa Yön Sinyali',
      subtitle: 'RİTM rüzgar sapması, yük tahmini farkı ve aktif arıza kaybından türetilen olasılıksal gösterge',
      trailing: const Pill(text: 'Olasılıksal', color: Color(0xFF64748B)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: color.withValues(alpha: theme.brightness == Brightness.dark ? 0.18 : 0.1),
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: color.withValues(alpha: 0.3)),
            ),
            child: Row(
              children: [
                Container(
                  width: 42,
                  height: 42,
                  decoration: BoxDecoration(color: color.withValues(alpha: 0.16), shape: BoxShape.circle),
                  child: Icon(
                    signal.signal == 'deficit_risk'
                        ? Icons.trending_up_rounded
                        : (signal.signal == 'surplus_risk' ? Icons.trending_down_rounded : Icons.balance_rounded),
                    color: color,
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(signalLabel(signal.signal), style: theme.textTheme.titleMedium?.copyWith(color: color, fontWeight: FontWeight.w800)),
                      const SizedBox(height: 2),
                      Text(
                        'Net baskı: ${Fmt.signed(signal.netPressureMw, decimals: 0, suffix: ' MW')} · Eşik: ±${Fmt.number(signal.thresholdMw, decimals: 0)} MW'
                        '${signal.confidence != null ? ' · Güven: ${Fmt.pct((signal.confidence ?? 0) * 100, decimals: 0)}' : ''}',
                        style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.3),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          if (signal.drivers.isNotEmpty) ...[
            const SizedBox(height: 12),
            for (final driver in signal.drivers)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Padding(
                      padding: const EdgeInsets.only(top: 2),
                      child: Icon(
                        driver.direction == 'deficit'
                            ? Icons.arrow_upward_rounded
                            : (driver.direction == 'surplus' ? Icons.arrow_downward_rounded : Icons.remove_rounded),
                        size: 15,
                        color: driver.direction == 'deficit'
                            ? const Color(0xFFDC2626)
                            : (driver.direction == 'surplus' ? const Color(0xFF2563EB) : theme.colorScheme.onSurfaceVariant),
                      ),
                    ),
                    const SizedBox(width: 6),
                    Expanded(
                      child: Text(driver.label, style: theme.textTheme.bodySmall?.copyWith(height: 1.35)),
                    ),
                    if (driver.impactMw != null && driver.impactMw != 0) ...[
                      const SizedBox(width: 6),
                      Text(
                        Fmt.signed(driver.impactMw, decimals: 0, suffix: ' MW'),
                        style: theme.textTheme.labelSmall?.copyWith(fontWeight: FontWeight.w800),
                      ),
                    ],
                  ],
                ),
              ),
          ],
          if (signal.methodologyNote != null)
            Text(
              signal.methodologyNote!,
              style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35, fontSize: 10.5),
            ),
        ],
      ),
    );
  }
}

class _PriceHistoryCard extends StatelessWidget {
  final AsyncValue<MarketPricesData> prices;
  final VoidCallback onRetry;
  const _PriceHistoryCard({required this.prices, required this.onRetry});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return SectionCard(
      title: 'Saatlik Fiyat Seyri (Son 48 Saat)',
      subtitle: 'PTF ve SMF — TL/MWh. Kesikli çizgiler gelecek saatlere ait henüz yayımlanmış PTF olabilir.',
      child: prices.when(
        loading: () => const SizedBox(height: 200, child: Center(child: CircularProgressIndicator())),
        error: (error, _) => ErrorStateView(message: 'Fiyat geçmişi yüklenemedi.', onRetry: onRetry, compact: true),
        data: (data) {
          final ptf = <TimePoint>[
            for (final item in data.items)
              if (item.ptfTry != null) TimePoint(item.timestampUtc, item.ptfTry!),
          ];
          final smf = <TimePoint>[
            for (final item in data.items)
              if (item.smfTry != null) TimePoint(item.timestampUtc, item.smfTry!),
          ];
          if (ptf.isEmpty) {
            return Text('Fiyat verisi bulunamadı.', style: theme.textTheme.bodySmall);
          }
          return TimeSeriesChart(
            height: 215,
            series: [
              ChartSeries(label: 'PTF', color: theme.colorScheme.primary, points: ptf, fill: true),
              if (smf.isNotEmpty) ChartSeries(label: 'SMF', color: const Color(0xFFF59E0B), points: smf),
            ],
          );
        },
      ),
    );
  }
}

class _GenerationMixCard extends StatelessWidget {
  final GenerationMix mix;
  const _GenerationMixCard({required this.mix});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return SectionCard(
      title: 'Gerçek Zamanlı Üretim Karması',
      subtitle: '${mix.label ?? 'Lisanslı SCADA'} · ${Fmt.dayMonthTime(mix.timestampUtc)}',
      trailing: Pill(text: 'Toplam ${Fmt.mw(mix.totalMw)}', color: theme.colorScheme.primary),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          MixBreakdownBar(items: mix.items),
          const SizedBox(height: 8),
          OutlinedButton.icon(
            onPressed: () => context.push('/generation'),
            icon: const Icon(Icons.bar_chart_rounded, size: 18),
            label: const Text('Kaynak Bazlı Üretim ve UEVM Karşılaştırması'),
          ),
        ],
      ),
    );
  }
}

class _ConsumptionCard extends StatelessWidget {
  final ConsumptionSnapshot consumption;
  const _ConsumptionCard({required this.consumption});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final gap = consumption.forecastGap;
    return SectionCard(
      title: 'Tüketim ve Yük Tahmini',
      subtitle: 'Saatlik tüketim (MWh) · ${Fmt.dayMonthTime(consumption.timestampUtc)}',
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Gerçekleşen', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                Text(Fmt.mwh(consumption.realtimeMwh, decimals: 0), style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
              ],
            ),
          ),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Yük Tahmini', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                Text(Fmt.mwh(consumption.loadForecastMwh, decimals: 0), style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
              ],
            ),
          ),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Fark (Tahmin−Gerç.)', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                Text(
                  Fmt.signed(gap, decimals: 0, suffix: ' MWh'),
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w800,
                    color: gap == null
                        ? null
                        : (gap > 0 ? const Color(0xFF2563EB) : (gap < 0 ? const Color(0xFFDC2626) : null)),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _FreshnessCard extends StatelessWidget {
  final DashboardData data;
  const _FreshnessCard({required this.data});

  DateTime? _dt(String key) => DateTime.tryParse((data.freshness[key] ?? '').toString())?.toUtc();

  @override
  Widget build(BuildContext context) {
    return SectionCard(
      title: 'Veri Tazeliği (TRT)',
      subtitle: 'Tüm zaman damgaları Europe/Istanbul (UTC+3) olarak gösterilir.',
      child: Column(
        children: [
          KeyValueRow(label: 'Fiyatlar (PTF/SMF)', value: Fmt.dayMonthTime(_dt('prices_utc')), dense: true),
          KeyValueRow(label: 'Üretim karması (SCADA)', value: Fmt.dayMonthTime(_dt('generation_mix_utc')), dense: true),
          KeyValueRow(label: 'Tüketim', value: Fmt.dayMonthTime(_dt('consumption_utc')), dense: true),
          KeyValueRow(label: 'Hava modeli çalıştırması', value: Fmt.dayMonthTime(_dt('weather_model_run_utc')), dense: true),
          KeyValueRow(label: 'RİTM son veri', value: Fmt.dayMonthTime(_dt('ritm_utc')), dense: true),
        ],
      ),
    );
  }
}
