import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/format.dart';
import '../../data/models.dart';
import '../../data/repository.dart';
import '../../state/providers.dart';
import '../../widgets/common.dart';

class PlantsScreen extends ConsumerStatefulWidget {
  const PlantsScreen({super.key});

  @override
  ConsumerState<PlantsScreen> createState() => _PlantsScreenState();
}

class _PlantsScreenState extends ConsumerState<PlantsScreen> {
  final TextEditingController _searchController = TextEditingController();
  Timer? _debounce;

  bool _showOrganizations = false;
  String _query = '';
  String? _fuelType;
  String _period = '24h';
  String _sort = 'generation_desc';
  bool _yekdemOnly = false;
  bool _outageOnly = false;

  PlantListData? _data;
  String? _error;
  bool _loading = true;

  List<OrganizationLeaderboardItem>? _organizations;
  String? _orgError;
  bool _orgLoading = false;

  @override
  void initState() {
    super.initState();
    _loadPlants();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _loadPlants() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final result = await ref.read(repositoryProvider).plants(
            q: _query,
            fuelType: _fuelType,
            period: _period,
            sort: _sort,
            isYekdem: _yekdemOnly ? true : null,
            hasActiveOutage: _outageOnly ? true : null,
          );
      if (!mounted) return;
      setState(() {
        _data = result;
        _loading = false;
      });
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _error = error is ApiException ? error.message : 'Santraller yüklenemedi: $error';
        _loading = false;
      });
    }
  }

  Future<void> _loadOrganizations() async {
    setState(() {
      _orgLoading = true;
      _orgError = null;
    });
    try {
      final result = await ref.read(repositoryProvider).organizationLeaderboard();
      if (!mounted) return;
      setState(() {
        _organizations = result;
        _orgLoading = false;
      });
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _orgError = error is ApiException ? error.message : 'Şirket sıralaması yüklenemedi.';
        _orgLoading = false;
      });
    }
  }

  void _onSearchChanged(String value) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 350), () {
      if (!mounted) return;
      _query = value.trim();
      _loadPlants();
    });
  }

  static const _fuelOrder = ['wind', 'solar', 'hydro', 'natural_gas', 'coal', 'geothermal', 'biomass', 'oil'];

  @override
  Widget build(BuildContext context) {
    final user = ref.watch(userProvider);
    return RefreshIndicator(
      onRefresh: () async {
        if (_showOrganizations) {
          await _loadOrganizations();
        } else {
          await _loadPlants();
        }
      },
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
        children: [
          const DemoNoticeBanner(),
          Row(
            children: [
              Expanded(
                child: SegmentedButton<bool>(
                  showSelectedIcon: false,
                  style: const ButtonStyle(visualDensity: VisualDensity.compact),
                  segments: const [
                    ButtonSegment(value: false, label: Text('Santraller'), icon: Icon(Icons.factory_outlined, size: 17)),
                    ButtonSegment(value: true, label: Text('Şirketler'), icon: Icon(Icons.apartment_rounded, size: 17)),
                  ],
                  selected: {_showOrganizations},
                  onSelectionChanged: (selection) {
                    setState(() => _showOrganizations = selection.first);
                    if (_showOrganizations && _organizations == null && !_orgLoading) _loadOrganizations();
                  },
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          if (_showOrganizations)
            ..._buildOrganizations(context)
          else
            ..._buildPlants(context, user),
        ],
      ),
    );
  }

  List<Widget> _buildPlants(BuildContext context, UserState user) {
    final theme = Theme.of(context);
    return [
      TextField(
        controller: _searchController,
        onChanged: _onSearchChanged,
        textInputAction: TextInputAction.search,
        decoration: InputDecoration(
          hintText: 'Santral veya şirket ara (ör. Karaburun, Soma)',
          prefixIcon: const Icon(Icons.search_rounded, size: 20),
          suffixIcon: _searchController.text.isNotEmpty
              ? IconButton(
                  icon: const Icon(Icons.close_rounded, size: 18),
                  onPressed: () {
                    _searchController.clear();
                    _query = '';
                    _loadPlants();
                  },
                )
              : null,
        ),
      ),
      const SizedBox(height: 10),
      SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(
          children: [
            for (final fuel in _fuelOrder) ...[
              ChoiceChip(
                label: Text(fuelStyle(fuel).label),
                avatar: Icon(fuelStyle(fuel).icon, size: 15, color: fuelStyle(fuel).color),
                selected: _fuelType == fuel,
                onSelected: (selected) {
                  _fuelType = selected ? fuel : null;
                  _loadPlants();
                },
              ),
              const SizedBox(width: 6),
            ],
          ],
        ),
      ),
      const SizedBox(height: 8),
      Row(
        children: [
          Expanded(
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  for (final entry in const {'24h': '24 Saat', '7d': '7 Gün', '30d': '30 Gün'}.entries) ...[
                    ChoiceChip(
                      label: Text(entry.value),
                      selected: _period == entry.key,
                      onSelected: (_) {
                        _period = entry.key;
                        _loadPlants();
                      },
                    ),
                    const SizedBox(width: 6),
                  ],
                  FilterChip(
                    label: const Text('YEKDEM'),
                    selected: _yekdemOnly,
                    onSelected: (value) {
                      _yekdemOnly = value;
                      _loadPlants();
                    },
                  ),
                  const SizedBox(width: 6),
                  FilterChip(
                    label: const Text('Arıza'),
                    selected: _outageOnly,
                    onSelected: (value) {
                      _outageOnly = value;
                      _loadPlants();
                    },
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
      const SizedBox(height: 8),
      Row(
        children: [
          Text('Sırala:', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
          const SizedBox(width: 8),
          DropdownButtonHideUnderline(
            child: DropdownButton<String>(
              value: _sort,
              isDense: true,
              style: theme.textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w700, color: theme.colorScheme.onSurface),
              items: const [
                DropdownMenuItem(value: 'generation_desc', child: Text('Üretime göre (çok → az)')),
                DropdownMenuItem(value: 'cf_desc', child: Text('Kapasite faktörüne göre')),
                DropdownMenuItem(value: 'operational_mw_desc', child: Text('İşletmedeki güce göre')),
                DropdownMenuItem(value: 'name_asc', child: Text('İsme göre (A → Z)')),
              ],
              onChanged: (value) {
                if (value == null) return;
                _sort = value;
                _loadPlants();
              },
            ),
          ),
          const Spacer(),
          if (_loading) const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
        ],
      ),
      const SizedBox(height: 8),
      if (_error != null)
        ErrorStateView(message: _error!, onRetry: _loadPlants)
      else if (_data == null && _loading)
        const LoadingView(message: 'Santraller yükleniyor…')
      else if (_data != null) ...[
        Padding(
          padding: const EdgeInsets.only(bottom: 8, left: 2),
          child: Text(
            '${_data!.total} santral · ${_period == '24h' ? 'son 24 saat' : (_period == '7d' ? 'son 7 gün' : 'son 30 gün')}',
            style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontWeight: FontWeight.w700),
          ),
        ),
        if (_data!.items.isEmpty)
          const EmptyStateView(
            icon: Icons.search_off_rounded,
            title: 'Sonuç bulunamadı',
            message: 'Arama veya filtreleri değiştirerek tekrar deneyin.',
          ),
        for (final plant in _data!.items)
          _PlantCard(
            plant: plant,
            isFavorite: user.isFavorite('plant', plant.id),
            onToggleFavorite: () async {
              await ref.read(userProvider.notifier).toggleFavorite('plant', plant.id, name: plant.name);
            },
          ),
      ],
    ];
  }

  List<Widget> _buildOrganizations(BuildContext context) {
    final theme = Theme.of(context);
    if (_orgLoading && _organizations == null) return const [LoadingView(message: 'Şirket sıralaması yükleniyor…')];
    if (_orgError != null) return [ErrorStateView(message: _orgError!, onRetry: _loadOrganizations)];
    final items = _organizations ?? const <OrganizationLeaderboardItem>[];
    if (items.isEmpty) return const [EmptyStateView(icon: Icons.apartment_rounded, title: 'Şirket verisi yok', message: 'Bu dönem için sıralama bulunamadı.')];
    return [
      Padding(
        padding: const EdgeInsets.only(bottom: 8, left: 2),
        child: Text(
          'Son 24 saatte üretime göre şirket sıralaması · ${items.length} şirket',
          style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontWeight: FontWeight.w700),
        ),
      ),
      for (final org in items)
        SectionCard(
          margin: const EdgeInsets.only(bottom: 8),
          padding: const EdgeInsets.all(13),
          child: Row(
            children: [
              Container(
                width: 34,
                height: 34,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  color: org.rank <= 3
                      ? const Color(0xFFF59E0B).withValues(alpha: 0.16)
                      : theme.colorScheme.surfaceContainerLow,
                  shape: BoxShape.circle,
                ),
                child: Text(
                  '${org.rank}',
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w900,
                    color: org.rank <= 3 ? const Color(0xFFB45309) : theme.colorScheme.onSurfaceVariant,
                  ),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(org.organizationName, style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800, fontSize: 13.5)),
                    const SizedBox(height: 2),
                    Text(
                      '${org.plantCount} santral · ${Fmt.mw(org.capacityMw)} kurulu güç'
                      '${org.avgCapacityFactorPct != null ? ' · Ort. KF ${Fmt.pct(org.avgCapacityFactorPct)}' : ''}',
                      style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 11.5),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  Text(Fmt.mwh(org.totalGenerationMwh, decimals: 0), style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800)),
                  Text('üretim', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 10)),
                ],
              ),
            ],
          ),
        ),
    ];
  }
}

class _PlantCard extends StatelessWidget {
  final Plant plant;
  final bool isFavorite;
  final VoidCallback onToggleFavorite;

  const _PlantCard({required this.plant, required this.isFavorite, required this.onToggleFavorite});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final style = fuelStyle(plant.fuelType);
    final cf = plant.avgCapacityFactorPct;
    return SectionCard(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(14),
      child: InkWell(
        onTap: () => context.push('/plants/${plant.id}'),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  width: 38,
                  height: 38,
                  decoration: BoxDecoration(color: style.color.withValues(alpha: 0.15), borderRadius: BorderRadius.circular(11)),
                  child: Icon(style.icon, color: style.color, size: 21),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(plant.name, style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800, fontSize: 14)),
                      const SizedBox(height: 2),
                      Text(
                        '${plant.organizationName ?? '—'} · ${plant.locationLabel}',
                        style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 11.5, height: 1.3),
                      ),
                    ],
                  ),
                ),
                IconButton(
                  tooltip: isFavorite ? 'Favorilerden çıkar' : 'Favorilere ekle',
                  visualDensity: VisualDensity.compact,
                  icon: Icon(
                    isFavorite ? Icons.favorite_rounded : Icons.favorite_border_rounded,
                    color: isFavorite ? const Color(0xFFE11D48) : theme.colorScheme.onSurfaceVariant,
                    size: 20,
                  ),
                  onPressed: onToggleFavorite,
                ),
              ],
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 6,
              runSpacing: 5,
              children: [
                Pill(text: style.label, color: style.color),
                if (plant.isYekdem) const Pill(text: 'YEKDEM', color: Color(0xFF7C3AED)),
                if (plant.isHybrid) const Pill(text: 'Hibrit', color: Color(0xFF0891B2)),
                if (plant.hasActiveOutage)
                  Pill(
                    text: 'Arıza −${Fmt.mw(plant.activeOutageMw)}',
                    color: const Color(0xFFDC2626),
                    icon: Icons.warning_amber_rounded,
                  ),
              ],
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('Üretim', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                      Text(Fmt.mwh(plant.totalGenerationMwh, decimals: 0), style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800)),
                    ],
                  ),
                ),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('Kapasite Faktörü', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                      const SizedBox(height: 3),
                      Row(
                        children: [
                          Text(Fmt.pct(cf, decimals: 1), style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800)),
                          const SizedBox(width: 6),
                          Expanded(child: ProgressBar(fraction: (cf ?? 0) / 100, color: style.color, height: 5)),
                        ],
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 12),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Text('İşletmedeki Güç', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                    Text(Fmt.mw(plant.operationalMw), style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800)),
                  ],
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
