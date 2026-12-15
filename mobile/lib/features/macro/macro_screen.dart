import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/format.dart';
import '../../data/models.dart';
import '../../data/repository.dart';
import '../../state/providers.dart';
import '../../widgets/charts.dart';
import '../../widgets/common.dart';

class MacroScreen extends ConsumerWidget {
  const MacroScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return DefaultTabController(
      length: 5,
      child: Column(
        children: [
          const Padding(
            padding: EdgeInsets.fromLTRB(16, 12, 16, 0),
            child: DemoNoticeBanner(compact: true),
          ),
          const TabBar(
            isScrollable: true,
            tabAlignment: TabAlignment.start,
            tabs: [
              Tab(text: 'Doğal Gaz'),
              Tab(text: 'Barajlar'),
              Tab(text: 'Tarifeler'),
              Tab(text: 'Avrupa'),
              Tab(text: 'Portföy'),
            ],
          ),
          const Expanded(
            child: TabBarView(
              children: [
                _GasTab(),
                _DamsTab(),
                _TariffsTab(),
                _EuropeTab(),
                _PortfolioTab(),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

DateTime? _parseDay(String value) {
  final parsed = DateTime.tryParse('${value}T00:00:00Z');
  return parsed?.toUtc();
}

// ===========================================================================
// Natural gas
// ===========================================================================
class _GasTab extends ConsumerWidget {
  const _GasTab();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final gas = ref.watch(gasSummaryProvider);
    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(gasSummaryProvider);
        await ref.read(gasSummaryProvider.future);
      },
      child: AsyncView<GasSummary>(
        value: gas,
        onRetry: () => ref.invalidate(gasSummaryProvider),
        loadingMessage: 'Doğal gaz verileri yükleniyor…',
        builder: (data) {
          final latest = data.latest;
          final grfPoints = <TimePoint>[];
          final storagePoints = <TimePoint>[];
          for (final item in data.items) {
            final ts = _parseDay(item.gasDate);
            if (ts == null) continue;
            if (item.grfTry1000sm3 != null) grfPoints.add(TimePoint(ts, item.grfTry1000sm3!));
            if (item.storageStockSm3 != null) storagePoints.add(TimePoint(ts, item.storageStockSm3! / 1e9));
          }
          final changePct = (data.items.length >= 2 && data.items.first.grfTry1000sm3 != null && data.items.first.grfTry1000sm3! > 0 && data.items.last.grfTry1000sm3 != null)
              ? (data.items.last.grfTry1000sm3! - data.items.first.grfTry1000sm3!) / data.items.first.grfTry1000sm3! * 100
              : null;
          return ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
            children: [
              SectionCard(
                title: 'Doğal Gaz Piyasası — Güncel',
                subtitle: latest == null ? 'Veri yok' : '${Fmt.isoDateLong(latest.gasDate)} · EPİAŞ Doğal Gaz Piyasası (GRF)',
                trailing: changePct == null
                    ? null
                    : Pill(
                        text: '30 gün ${Fmt.signed(changePct, decimals: 1, suffix: '%')}',
                        color: changePct >= 0 ? const Color(0xFFDC2626) : const Color(0xFF15803D),
                      ),
                child: latest == null
                    ? Text('Doğal gaz verisi bulunamadı.', style: theme.textTheme.bodySmall)
                    : Column(
                        children: [
                          Row(
                            crossAxisAlignment: CrossAxisAlignment.end,
                            children: [
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text('Referans Fiyat (GRF)', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                                    const SizedBox(height: 2),
                                    FittedBox(
                                      fit: BoxFit.scaleDown,
                                      alignment: Alignment.centerLeft,
                                      child: Text(
                                        '${Fmt.money(latest.grfTry1000sm3, decimals: 0)}/1000 Sm³',
                                        style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w900, fontSize: 24),
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                              const SizedBox(width: 10),
                              Column(
                                crossAxisAlignment: CrossAxisAlignment.end,
                                children: [
                                  Text('USD', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                                  Text(
                                    '\$${Fmt.number(latest.grfUsd1000sm3, decimals: 1)}',
                                    style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800),
                                  ),
                                  const Text('/1000 Sm³', style: TextStyle(fontSize: 10, color: Colors.grey)),
                                ],
                              ),
                            ],
                          ),
                          const SizedBox(height: 12),
                          GridView.builder(
                            shrinkWrap: true,
                            physics: const NeverScrollableScrollPhysics(),
                            padding: EdgeInsets.zero,
                            itemCount: 4,
                            gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
                              crossAxisCount: 2,
                              mainAxisExtent: 108,
                              mainAxisSpacing: 8,
                              crossAxisSpacing: 8,
                            ),
                            itemBuilder: (context, index) => [

                              MetricTile(
                                label: 'Net Akış (Giriş − Çıkış)',
                                value: Fmt.compact(data.netFlowSm3, suffix: ' Sm³'),
                                sub: 'Pozitif: sisteme net giriş',
                                icon: Icons.swap_horiz_rounded,
                                color: const Color(0xFF0F766E),
                              ),
                              MetricTile(
                                label: 'Depolama Stoku',
                                value: Fmt.compact(latest.storageStockSm3, suffix: ' Sm³'),
                                sub: 'Yeraltı depolama toplam stok',
                                icon: Icons.storage_rounded,
                                color: const Color(0xFF2563EB),
                              ),
                              MetricTile(
                                label: 'Günlük Giriş',
                                value: Fmt.compact(latest.totalEntrySm3, suffix: ' Sm³'),
                                icon: Icons.login_rounded,
                                color: const Color(0xFF7C3AED),
                              ),
                              MetricTile(
                                label: 'Günlük Çıkış',
                                value: Fmt.compact(latest.totalExitSm3, suffix: ' Sm³'),
                                icon: Icons.logout_rounded,
                                color: const Color(0xFFD97706),
                              ),
                                                        ][index],
                          ),
                        ],
                      ),
              ),
              SectionCard(
                title: 'GRF Fiyat Seyri (30 Gün)',
                subtitle: 'TL / 1000 Sm³ — günlük referans fiyat',
                child: TimeSeriesChart(
                  height: 200,
                  series: [ChartSeries(label: 'GRF (TL/1000 Sm³)', color: const Color(0xFF0F766E), points: grfPoints, fill: true)],
                ),
              ),
              SectionCard(
                title: 'Depolama Stoku (30 Gün)',
                subtitle: 'Milyar Sm³ — yeraltı doğal gaz depolama toplam stoku',
                child: TimeSeriesChart(
                  height: 180,
                  series: [ChartSeries(label: 'Depolama (milyar Sm³)', color: const Color(0xFF2563EB), points: storagePoints, fill: true)],
                ),
              ),
              SectionCard(
                title: 'Son 7 Gün',
                padding: const EdgeInsets.fromLTRB(14, 16, 14, 8),
                child: Column(
                  children: [
                    for (final item in data.items.reversed.take(7))
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 5),
                        child: Row(
                          children: [
                            SizedBox(width: 78, child: Text(Fmt.isoDateLong(item.gasDate).replaceAll(RegExp(r' \d{4}$'), ''), style: theme.textTheme.labelSmall?.copyWith(fontWeight: FontWeight.w700))),
                            Expanded(
                              child: Text(
                                '${Fmt.money(item.grfTry1000sm3, decimals: 0)}/1000 Sm³',
                                style: theme.textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w800),
                              ),
                            ),
                            Text(
                              'Stok ${Fmt.compact(item.storageStockSm3, suffix: ' Sm³')}',
                              style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.only(left: 4, right: 4),
                child: Text(
                  'Kaynak: EPİAŞ Doğal Gaz Piyasası günlük raporları. GRF, günlük referans fiyat; gerçek işlem fiyatları ikili anlaşmalara göre farklılık gösterebilir.',
                  style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35),
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}

// ===========================================================================
// Dams
// ===========================================================================
class _DamsTab extends ConsumerWidget {
  const _DamsTab();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final dams = ref.watch(damsSummaryProvider);
    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(damsSummaryProvider);
        await ref.read(damsSummaryProvider.future);
      },
      child: AsyncView<DamsSummary>(
        value: dams,
        onRetry: () => ref.invalidate(damsSummaryProvider),
        loadingMessage: 'Baraj ve hidrolik veriler yükleniyor…',
        builder: (data) {
          final avg = data.avgActiveFillPct;
          final yoy = (data.avgActiveFillPct != null && data.avgPrevYearFillPct != null)
              ? data.avgActiveFillPct! - data.avgPrevYearFillPct!
              : null;
          final bars = <BarDatum>[
            for (final dam in data.items)
              BarDatum(
                dam.basinOrDamName.replaceAll(' Barajı', '').replaceAll(' Barajı ve HES', '').trim(),
                (dam.activeFillPct ?? 0).clamp(0, 100).toDouble(),
                color: (dam.activeFillPct ?? 0) >= 50 ? const Color(0xFF2563EB) : const Color(0xFFF59E0B),
              ),
          ];
          return ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
            children: [
              SectionCard(
                title: 'Baraj Doluluk Oranı (Aktif Hacim)',
                subtitle: data.statDate == null ? '' : '${Fmt.isoDateLong(data.statDate)} · TEİAŞ/DSİ baraj istatistikleri (EPİAŞ)',
                trailing: yoy == null
                    ? null
                    : Pill(
                        text: 'Yıllık ${Fmt.signed(yoy, decimals: 1, suffix: ' puan')}',
                        color: yoy >= 0 ? const Color(0xFF15803D) : const Color(0xFFDC2626),
                        icon: yoy >= 0 ? Icons.arrow_upward_rounded : Icons.arrow_downward_rounded,
                      ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [
                        Text(
                          avg == null ? '—' : '%${Fmt.number(avg, decimals: 1)}',
                          style: theme.textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900, fontSize: 34, height: 1),
                        ),
                        const SizedBox(width: 8),
                        Padding(
                          padding: const EdgeInsets.only(bottom: 4),
                          child: Text(
                            'ort. doluluk · geçen yıl ${Fmt.pct(data.avgPrevYearFillPct, decimals: 1)}',
                            style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 10),
                    ProgressBar(fraction: (avg ?? 0) / 100, color: const Color(0xFF2563EB), height: 10),
                    const SizedBox(height: 12),
                    Row(
                      children: [
                        Expanded(
                          child: MetricTile(
                            label: 'Toplam Giriş Debisi',
                            value: '${Fmt.number(data.totalInflowM3s, decimals: 0)} m³/s',
                            icon: Icons.water_drop_outlined,
                            color: const Color(0xFF0EA5A4),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: MetricTile(
                            label: 'Enerji Eşdeğeri',
                            value: Fmt.compact((data.totalEnergyEquivalentGwh ?? 0) * 1000, suffix: ' MWh'),
                            sub: 'Toplam depolama enerji karşılığı',
                            icon: Icons.bolt_rounded,
                            color: const Color(0xFFD97706),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
              if (bars.isNotEmpty)
                SectionCard(
                  title: 'Baraj Bazında Aktif Doluluk (%)',
                  subtitle: '${data.count} baraj — azalan doluluk sırasıyla',
                  child: SimpleBarChart(items: bars, height: 215, maxY: 100),
                ),
              SectionCard(
                title: 'Baraj Detayları',
                padding: const EdgeInsets.fromLTRB(14, 16, 14, 10),
                child: Column(
                  children: [
                    for (final dam in data.items)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 14),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              children: [
                                Expanded(
                                  child: Text(dam.basinOrDamName, style: theme.textTheme.titleSmall?.copyWith(fontSize: 13.5, fontWeight: FontWeight.w800)),
                                ),
                                Text(
                                  '%${Fmt.number(dam.activeFillPct, decimals: 1)}',
                                  style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w900),
                                ),
                                const SizedBox(width: 6),
                                if (dam.changeYoyPp != null)
                                  Pill(
                                    text: Fmt.signed(dam.changeYoyPp, decimals: 1, suffix: ' p'),
                                    color: dam.changeYoyPp! >= 0 ? const Color(0xFF15803D) : const Color(0xFFDC2626),
                                  ),
                              ],
                            ),
                            const SizedBox(height: 6),
                            ProgressBar(fraction: (dam.activeFillPct ?? 0) / 100, color: const Color(0xFF0EA5A4), height: 7),
                            const SizedBox(height: 4),
                            Row(
                              children: [
                                Expanded(
                                  child: Text(
                                    'Geçen yıl ${Fmt.pct(dam.prevYearFillPct, decimals: 1)} · Giriş ${Fmt.number(dam.inflowM3s, decimals: 0)} m³/s',
                                    style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
                                  ),
                                ),
                                if (dam.energyEquivalentGwh != null)
                                  Text(
                                    '${Fmt.number(dam.energyEquivalentGwh, decimals: 0)} GWh',
                                    style: theme.textTheme.labelSmall?.copyWith(fontWeight: FontWeight.w700),
                                  ),
                              ],
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.only(left: 4, right: 4),
                child: Text(
                  'Baraj doluluk oranları aktif hacim üzerinden hesaplanır; enerji eşdeğeri, barajların depolama kapasitesinin teorik elektrik karşılığıdır. '
                  'Gerçek hidroelektrik üretim; yağış, akış rejimi, sulama önceliği ve şebeke kısıtlarına bağlıdır.',
                  style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35),
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}

// ===========================================================================
// Tariffs
// ===========================================================================
class _TariffsTab extends ConsumerStatefulWidget {
  const _TariffsTab();

  @override
  ConsumerState<_TariffsTab> createState() => _TariffsTabState();
}

class _TariffsTabState extends ConsumerState<_TariffsTab> {
  String? _group;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final tariffs = ref.watch(tariffsProvider);
    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(tariffsProvider);
        await ref.read(tariffsProvider.future);
      },
      child: AsyncView<TariffsData>(
        value: tariffs,
        onRetry: () => ref.invalidate(tariffsProvider),
        loadingMessage: 'Tarifeler yükleniyor…',
        builder: (data) {
          final groups = data.items.map((e) => e.consumerGroup).toSet().toList()
            ..sort((a, b) => consumerGroupLabel(a).compareTo(consumerGroupLabel(b)));
          final filtered = _group == null ? data.items : data.items.where((e) => e.consumerGroup == _group).toList();
          final yekdem = data.yekdemLatest;
          return ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
            children: [
              SectionCard(
                title: 'YEKBED — YEKDEM Birim Maliyeti',
                subtitle: yekdem == null ? 'Veri yok' : '${Fmt.isoDateLong(yekdem.periodDate)} dönemi · EPİAŞ aylık YEKDEM birim maliyeti',
                trailing: const Pill(text: 'YEKDEM', color: Color(0xFF7C3AED)),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      '${Fmt.money(yekdem?.yekbedTryMwh, decimals: 2)}/MWh',
                      style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w900, fontSize: 26),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      'YEKDEM kapsamındaki üretim tesislerine ödenen birim maliyet (TL/MWh); portföy simülatöründe YEKDEM gelir hesabında kullanılır.',
                      style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35),
                    ),
                    if (data.yekdemHistory.length > 1) ...[
                      const SizedBox(height: 10),
                      for (final entry in data.yekdemHistory)
                        KeyValueRow(
                          label: Fmt.isoDateLong(entry.periodDate),
                          value: '${Fmt.money(entry.yekbedTryMwh, decimals: 2)}/MWh',
                          dense: true,
                        ),
                    ],
                  ],
                ),
              ),
              SectionCard(
                title: 'Elektrik Perakende Tarifeleri',
                subtitle: data.effectiveFrom == null ? 'EPDK onaylı tarife tablosu' : 'Yürürlük: ${Fmt.isoDateLong(data.effectiveFrom)} · EPDK onaylı tarife tablosu',
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                      height: 34,
                      child: ListView(
                        scrollDirection: Axis.horizontal,
                        children: [
                          ChoiceChip(
                            label: const Text('Tümü'),
                            selected: _group == null,
                            onSelected: (_) => setState(() => _group = null),
                          ),
                          for (final group in groups) ...[
                            const SizedBox(width: 6),
                            ChoiceChip(
                              label: Text(consumerGroupLabel(group)),
                              selected: _group == group,
                              onSelected: (_) => setState(() => _group = group),
                            ),
                          ],
                        ],
                      ),
                    ),
                    const SizedBox(height: 10),
                    for (final item in filtered)
                      Container(
                        margin: const EdgeInsets.only(bottom: 8),
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: theme.colorScheme.surfaceContainerLow,
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: Row(
                          children: [
                            Text(consumerGroupIcons[item.consumerGroup] ?? '⚡', style: const TextStyle(fontSize: 20)),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    consumerGroupLabel(item.consumerGroup),
                                    style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800, fontSize: 13.5),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    '${item.voltageLevel == 'low' ? 'Alçak Gerilim' : (item.voltageLevel == 'medium' ? 'Orta Gerilim' : (item.voltageLevel ?? '—'))} · '
                                    '${item.timeType == 'single' ? 'Tek Terimli' : (item.timeType == 'triple' ? 'Üç Zamanlı (T1/T2/T3)' : (item.timeType ?? '—'))}',
                                    style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
                                  ),
                                  const SizedBox(height: 3),
                                  Text(
                                    'Enerji ${Fmt.number(item.energyKrKwh, decimals: 2)} + Dağıtım ${Fmt.number(item.distributionKrKwh, decimals: 2)} kr/kWh (KDV hariç)',
                                    style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 10.5),
                                  ),
                                ],
                              ),
                            ),
                            const SizedBox(width: 8),
                            Column(
                              crossAxisAlignment: CrossAxisAlignment.end,
                              children: [
                                Text(
                                  Fmt.number(item.totalKrKwh, decimals: 2),
                                  style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w900),
                                ),
                                Text('kr/kWh', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 10)),
                              ],
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.only(left: 4, right: 4),
                child: Text(
                  data.disclaimer,
                  style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35),
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}

// ===========================================================================
// Europe comparison
// ===========================================================================
class _EuropeTab extends ConsumerWidget {
  const _EuropeTab();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final europe = ref.watch(europeProvider);
    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(europeProvider);
        await ref.read(europeProvider.future);
      },
      child: AsyncView<EuropeData>(
        value: europe,
        onRetry: () => ref.invalidate(europeProvider),
        loadingMessage: 'Avrupa piyasa karşılaştırması yükleniyor…',
        builder: (data) {
          final tr = <TimePoint>[];
          final gr = <TimePoint>[];
          final bg = <TimePoint>[];
          final de = <TimePoint>[];
          for (final item in data.items) {
            if (item.trEurMwh != null) tr.add(TimePoint(item.timestampUtc, item.trEurMwh!));
            if (item.grEurMwh != null) gr.add(TimePoint(item.timestampUtc, item.grEurMwh!));
            if (item.bgEurMwh != null) bg.add(TimePoint(item.timestampUtc, item.bgEurMwh!));
            if (item.deLuEurMwh != null) de.add(TimePoint(item.timestampUtc, item.deLuEurMwh!));
          }
          final latest = data.latest;
          final averages = data.averages;
          final spreads = data.latestSpreads;
          return ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
            children: [
              SectionCard(
                title: 'Türkiye vs Komşu Piyasalar (€/MWh)',
                subtitle: 'Son ${data.days} gün · Türkiye PTF, TCMB kuru ile €/MWh\'ye çevrilir; GR/BG/DE-LU gün öncesi fiyatları (ENTSO-E)',
                child: Row(
                  children: [
                    Expanded(child: _MarketAvg(label: 'Türkiye', value: averages['tr_eur_mwh'], color: const Color(0xFF0F766E))),
                    Expanded(child: _MarketAvg(label: 'Yunanistan', value: averages['gr_eur_mwh'], color: const Color(0xFF2563EB))),
                    Expanded(child: _MarketAvg(label: 'Bulgaristan', value: averages['bg_eur_mwh'], color: const Color(0xFFD97706))),
                    Expanded(child: _MarketAvg(label: 'Almanya', value: averages['de_lu_eur_mwh'], color: const Color(0xFF7C3AED))),
                  ],
                ),
              ),
              SectionCard(
                title: 'Güncel Makaslar (Türkiye − Diğer)',
                subtitle: 'Son saatteki spot fiyat farkları (€/MWh) — pozitif değer Türkiye\'nin daha pahalı olduğunu gösterir',
                child: Row(
                  children: [
                    Expanded(child: _SpreadTile(label: 'TR − GR', value: spreads['tr_minus_gr'])),
                    const SizedBox(width: 8),
                    Expanded(child: _SpreadTile(label: 'TR − BG', value: spreads['tr_minus_bg'])),
                    const SizedBox(width: 8),
                    Expanded(child: _SpreadTile(label: 'TR − DE', value: spreads['tr_minus_de_lu'])),
                  ],
                ),
              ),
              SectionCard(
                title: 'Saatlik Fiyat Karşılaştırması',
                subtitle: 'Son 7 gün · €/MWh',
                child: TimeSeriesChart(
                  height: 260,
                  yDecimals: 1,
                  series: [
                    ChartSeries(label: 'Türkiye', color: const Color(0xFF0F766E), points: tr),
                    ChartSeries(label: 'Yunanistan', color: const Color(0xFF2563EB), points: gr),
                    ChartSeries(label: 'Bulgaristan', color: const Color(0xFFD97706), points: bg),
                    ChartSeries(label: 'Almanya (DE-LU)', color: const Color(0xFF7C3AED), points: de),
                  ],
                ),
              ),
              SectionCard(
                title: 'Sınır Ötesi Fiziksel Akış (Son Saat)',
                subtitle: 'ENTSO-E A11 · Pozitif değer Türkiye\'den ilgili ülkeye net ihracatı gösterir',
                child: Row(
                  children: [
                    Expanded(
                      child: _SpreadTile(
                        label: 'Türkiye → Yunanistan',
                        value: latest?.flowGrMw,
                        suffix: ' MW',
                        neutral: true,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: _SpreadTile(
                        label: 'Türkiye → Bulgaristan',
                        value: latest?.flowBgMw,
                        suffix: ' MW',
                        neutral: true,
                      ),
                    ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.only(left: 4, right: 4),
                child: Text(
                  data.note,
                  style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35),
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}

class _MarketAvg extends StatelessWidget {
  final String label;
  final double? value;
  final Color color;
  const _MarketAvg({required this.label, required this.value, required this.color});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(width: 22, height: 4, decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(2))),
        const SizedBox(height: 6),
        Text(label, style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontWeight: FontWeight.w700)),
        const SizedBox(height: 1),
        FittedBox(
          fit: BoxFit.scaleDown,
          alignment: Alignment.centerLeft,
          child: Text(
            value == null ? '—' : '€${Fmt.number(value, decimals: 1)}',
            style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w900, fontSize: 17),
          ),
        ),
      ],
    );
  }
}

class _SpreadTile extends StatelessWidget {
  final String label;
  final double? value;
  final String suffix;
  final bool neutral;
  const _SpreadTile({required this.label, required this.value, this.suffix = ' €/MWh', this.neutral = false});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = value == null
        ? theme.colorScheme.onSurfaceVariant
        : (neutral ? theme.colorScheme.onSurface : (value! >= 0 ? const Color(0xFFDC2626) : const Color(0xFF15803D)));
    return Container(
      padding: const EdgeInsets.all(11),
      decoration: BoxDecoration(color: theme.colorScheme.surfaceContainerLow, borderRadius: BorderRadius.circular(12)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label, style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontWeight: FontWeight.w700, height: 1.2)),
          const SizedBox(height: 4),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: Text(
              value == null ? '—' : '${Fmt.signed(value, decimals: (value ?? 0).abs() >= 100 ? 0 : 1)}$suffix',
              style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w900, color: color, fontSize: 15),
            ),
          ),
        ],
      ),
    );
  }
}

// ===========================================================================
// Portfolio simulator (v2.0)
// ===========================================================================
class _PortfolioTab extends ConsumerStatefulWidget {
  const _PortfolioTab();

  @override
  ConsumerState<_PortfolioTab> createState() => _PortfolioTabState();
}

class _PortfolioTabState extends ConsumerState<_PortfolioTab> {
  final List<PortfolioPosition> _positions = [
    PortfolioPosition(name: 'Karaburun RES', fuelType: 'wind', capacityMw: 120, forecastMwh: 240, actualMwh: 220),
    PortfolioPosition(name: 'Karapınar GES', fuelType: 'solar', capacityMw: 1000, forecastMwh: 150, actualMwh: 160, isYekdem: true),
  ];
  double _factor = 1.0;
  bool _running = true;
  String? _error;
  PortfolioResult? _result;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _simulate());
  }

  Future<void> _simulate() async {
    setState(() {
      _running = true;
      _error = null;
    });
    try {
      final result = await ref.read(repositoryProvider).simulatePortfolio(_positions, imbalancePenaltyFactor: _factor);
      if (!mounted) return;
      setState(() {
        _result = result;
        _running = false;
      });
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _error = error is ApiException ? error.message : 'Simülasyon başarısız: $error';
        _running = false;
      });
    }
  }

  Future<void> _editPosition({int? index}) async {
    final initial = index != null
        ? PortfolioPosition(
            name: _positions[index].name,
            fuelType: _positions[index].fuelType,
            capacityMw: _positions[index].capacityMw,
            forecastMwh: _positions[index].forecastMwh,
            actualMwh: _positions[index].actualMwh,
            isYekdem: _positions[index].isYekdem,
          )
        : null;
    final result = await showModalBottomSheet<PortfolioPosition>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => _PositionFormSheet(initial: initial),
    );
    if (result == null) return;
    setState(() {
      if (index == null) {
        _positions.add(result);
      } else {
        _positions[index] = result;
      }
    });
    await _simulate();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final result = _result;
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
      children: [
        SectionCard(
          title: 'Portföy Gelir & Dengesizlik Simülatörü',
          subtitle: 'Son 24 saatin ortalama PTF/SMF değerleri ve güncel YEKBED ile tahmini günlük gelir hesabı. Yatırım tavsiyesi değildir.',
          trailing: const Pill(text: 'v2.0', color: Color(0xFF7C3AED)),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              for (var i = 0; i < _positions.length; i++)
                Container(
                  margin: const EdgeInsets.only(bottom: 8),
                  padding: const EdgeInsets.all(11),
                  decoration: BoxDecoration(color: theme.colorScheme.surfaceContainerLow, borderRadius: BorderRadius.circular(12)),
                  child: Row(
                    children: [
                      Icon(fuelStyle(_positions[i].fuelType).icon, color: fuelStyle(_positions[i].fuelType).color, size: 20),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(_positions[i].name, style: theme.textTheme.titleSmall?.copyWith(fontSize: 13, fontWeight: FontWeight.w800)),
                            const SizedBox(height: 2),
                            Text(
                              '${fuelStyle(_positions[i].fuelType).label} · ${Fmt.mw(_positions[i].capacityMw)} · Plan ${Fmt.mwh(_positions[i].forecastMwh)} · Gerçekleşen ${Fmt.mwh(_positions[i].actualMwh ?? _positions[i].forecastMwh)}'
                              '${_positions[i].isYekdem ? ' · YEKDEM' : ''}',
                              style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.3),
                            ),
                          ],
                        ),
                      ),
                      IconButton(
                        visualDensity: VisualDensity.compact,
                        icon: const Icon(Icons.edit_outlined, size: 18),
                        onPressed: () => _editPosition(index: i),
                      ),
                      IconButton(
                        visualDensity: VisualDensity.compact,
                        icon: const Icon(Icons.delete_outline_rounded, size: 18),
                        onPressed: _positions.length <= 1
                            ? null
                            : () {
                                setState(() => _positions.removeAt(i));
                                _simulate();
                              },
                      ),
                    ],
                  ),
                ),
              OutlinedButton.icon(
                onPressed: () => _editPosition(),
                icon: const Icon(Icons.add_rounded, size: 18),
                label: const Text('Pozisyon Ekle'),
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  Text('Dengesizlik ceza katsayısı: ${Fmt.number(_factor, decimals: 2)}×', style: theme.textTheme.labelSmall?.copyWith(fontWeight: FontWeight.w700)),
                ],
              ),
              Slider(
                value: _factor,
                min: 0.5,
                max: 2.5,
                divisions: 20,
                label: '${Fmt.number(_factor, decimals: 2)}×',
                onChanged: (value) => setState(() => _factor = value),
                onChangeEnd: (_) => _simulate(),
              ),
              const SizedBox(height: 4),
              SizedBox(
                width: double.infinity,
                child: FilledButton.icon(
                  onPressed: _running ? null : _simulate,
                  icon: _running
                      ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.calculate_outlined, size: 18),
                  label: Text(_running ? 'Hesaplanıyor…' : 'Yeniden Simüle Et'),
                ),
              ),
            ],
          ),
        ),
        if (_error != null) ErrorStateView(message: _error!, onRetry: _simulate, compact: true),
        if (result != null) ...[
          SectionCard(
            title: 'Simülasyon Sonucu',
            subtitle: 'Piyasa ortalamaları: PTF ${Fmt.money(result.ptfAvgTry, decimals: 0)}/MWh · SMF ${Fmt.money(result.smfAvgTry, decimals: 0)}/MWh'
                '${result.yekbedTryMwh != null ? ' · YEKBED ${Fmt.money(result.yekbedTryMwh, decimals: 0)}/MWh' : ''}',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Net Tahmini Gelir', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                Text(
                  Fmt.money(result.totalNetRevenueTry, decimals: 0),
                  style: theme.textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900, color: const Color(0xFF0F766E), fontSize: 30),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: MetricTile(
                        label: 'Enerji Geliri',
                        value: Fmt.money(result.totalEnergyRevenueTry, decimals: 0),
                        icon: Icons.payments_outlined,
                        color: const Color(0xFF15803D),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: MetricTile(
                        label: 'Dengesizlik Maliyeti',
                        value: Fmt.money(result.totalImbalanceCostTry, decimals: 0),
                        icon: Icons.warning_amber_rounded,
                        color: const Color(0xFFDC2626),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                for (final position in result.positions)
                  Container(
                    margin: const EdgeInsets.only(bottom: 8),
                    padding: const EdgeInsets.all(11),
                    decoration: BoxDecoration(color: theme.colorScheme.surfaceContainerLow, borderRadius: BorderRadius.circular(12)),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Expanded(child: Text(position['name'].toString(), style: theme.textTheme.titleSmall?.copyWith(fontSize: 13, fontWeight: FontWeight.w800))),
                            Pill(text: '${position['price_source']}', color: position['price_source'] == 'YEKBED' ? const Color(0xFF7C3AED) : const Color(0xFF0F766E)),
                          ],
                        ),
                        const SizedBox(height: 4),
                        KeyValueRow(label: 'Uygulanan fiyat', value: '${Fmt.money((position['applied_price_try_mwh'] as num?)?.toDouble(), decimals: 2)}/MWh', dense: true),
                        KeyValueRow(
                          label: 'Sapma (Gerçekleşen − Plan)',
                          value: Fmt.signed((position['deviation_mwh'] as num?)?.toDouble(), decimals: 1, suffix: ' MWh'),
                          dense: true,
                          valueColor: ((position['deviation_mwh'] as num?) ?? 0) >= 0 ? const Color(0xFF15803D) : const Color(0xFFDC2626),
                        ),
                        KeyValueRow(label: 'Enerji geliri', value: Fmt.money((position['energy_revenue_try'] as num?)?.toDouble(), decimals: 0), dense: true),
                        KeyValueRow(label: 'Dengesizlik maliyeti', value: '−${Fmt.money((position['imbalance_cost_try'] as num?)?.toDouble(), decimals: 0)}', dense: true),
                        KeyValueRow(label: 'Net gelir', value: Fmt.money((position['net_revenue_try'] as num?)?.toDouble(), decimals: 0), dense: true, valueColor: const Color(0xFF0F766E)),
                        if (position['realized_price_try_mwh'] != null)
                          KeyValueRow(label: 'Gerçekleşen birim fiyat', value: '${Fmt.money((position['realized_price_try_mwh'] as num?)?.toDouble(), decimals: 2)}/MWh', dense: true),
                      ],
                    ),
                  ),
                Text(result.notes, style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35)),
              ],
            ),
          ),
        ],
      ],
    );
  }
}

class _PositionFormSheet extends StatefulWidget {
  final PortfolioPosition? initial;
  const _PositionFormSheet({this.initial});

  @override
  State<_PositionFormSheet> createState() => _PositionFormSheetState();
}

class _PositionFormSheetState extends State<_PositionFormSheet> {
  late final TextEditingController _name;
  late final TextEditingController _capacity;
  late final TextEditingController _forecast;
  late final TextEditingController _actual;
  late String _fuel;
  late bool _isYekdem;
  String? _error;

  @override
  void initState() {
    super.initState();
    final initial = widget.initial;
    _name = TextEditingController(text: initial?.name ?? '');
    _capacity = TextEditingController(text: initial == null ? '100' : Fmt.number(initial.capacityMw, decimals: 0));
    _forecast = TextEditingController(text: initial == null ? '100' : Fmt.number(initial.forecastMwh, decimals: 0));
    _actual = TextEditingController(text: initial?.actualMwh == null ? '' : Fmt.number(initial!.actualMwh, decimals: 0));
    _fuel = initial?.fuelType ?? 'wind';
    _isYekdem = initial?.isYekdem ?? false;
  }

  @override
  void dispose() {
    _name.dispose();
    _capacity.dispose();
    _forecast.dispose();
    _actual.dispose();
    super.dispose();
  }

  double? _parse(String text) => double.tryParse(text.trim().replaceAll(',', '.'));

  void _submit() {
    final name = _name.text.trim();
    final capacity = _parse(_capacity.text);
    final forecast = _parse(_forecast.text);
    final actualText = _actual.text.trim();
    final actual = actualText.isEmpty ? null : _parse(actualText);
    if (name.isEmpty) {
      setState(() => _error = 'Pozisyon adı gerekli.');
      return;
    }
    if (capacity == null || capacity <= 0) {
      setState(() => _error = 'Kurulu güç 0\'dan büyük bir sayı olmalı (MW).');
      return;
    }
    if (forecast == null || forecast < 0) {
      setState(() => _error = 'Planlanan üretim 0 veya pozitif olmalı (MWh).');
      return;
    }
    if (actualText.isNotEmpty && (actual == null || actual < 0)) {
      setState(() => _error = 'Gerçekleşen üretim geçersiz.');
      return;
    }
    Navigator.of(context).pop(
      PortfolioPosition(
        name: name,
        fuelType: _fuel,
        capacityMw: capacity,
        forecastMwh: forecast,
        actualMwh: actual,
        isYekdem: _isYekdem,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final fuels = ['wind', 'solar', 'hydro', 'natural_gas', 'biomass', 'geothermal'];
    return Padding(
      padding: EdgeInsets.fromLTRB(18, 16, 18, MediaQuery.of(context).viewInsets.bottom + 18),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(widget.initial == null ? 'Pozisyon Ekle' : 'Pozisyonu Düzenle', style: theme.textTheme.titleLarge?.copyWith(fontSize: 18)),
            const SizedBox(height: 12),
            TextField(
              controller: _name,
              decoration: const InputDecoration(labelText: 'Pozisyon adı', hintText: 'ör. Karaburun RES'),
            ),
            const SizedBox(height: 10),
            Text('Yakıt türü', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
            const SizedBox(height: 6),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final fuel in fuels)
                  ChoiceChip(
                    label: Text(fuelStyle(fuel).label),
                    selected: _fuel == fuel,
                    onSelected: (_) => setState(() => _fuel = fuel),
                  ),
              ],
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _capacity,
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    decoration: const InputDecoration(labelText: 'Kurulu güç (MW)'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: TextField(
                    controller: _forecast,
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    decoration: const InputDecoration(labelText: 'Plan üretim (MWh)'),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _actual,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: const InputDecoration(labelText: 'Gerçekleşen üretim (MWh) — boş = plan ile aynı'),
            ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('YEKDEM kapsamında', style: TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700)),
              subtitle: const Text('Gelir hesabında PTF yerine YEKBED kullanılır', style: TextStyle(fontSize: 11.5)),
              value: _isYekdem,
              onChanged: (value) => setState(() => _isYekdem = value),
            ),
            if (_error != null) ...[
              Text(_error!, style: TextStyle(color: theme.colorScheme.error, fontSize: 12.5, fontWeight: FontWeight.w600)),
              const SizedBox(height: 8),
            ],
            SizedBox(
              width: double.infinity,
              child: FilledButton(onPressed: _submit, child: const Text('Kaydet ve Simüle Et')),
            ),
          ],
        ),
      ),
    );
  }
}
