import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/config.dart';
import '../../core/format.dart';
import '../../data/models.dart';
import '../../data/repository.dart';
import '../../services/ads_service.dart';
import '../../state/providers.dart';
import '../../widgets/common.dart';

class ProfileScreen extends ConsumerWidget {
  const ProfileScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(userProvider);
    final controller = ref.read(userProvider.notifier);
    final ads = ref.watch(adsServiceProvider);

    return RefreshIndicator(
      onRefresh: () async {
        await Future<void>.delayed(const Duration(milliseconds: 250));
      },
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
        children: [
          const DemoNoticeBanner(),
          _AccountCard(user: user),
          if (user.error != null) ...[
            const SizedBox(height: 10),
            _MessageBanner(message: user.error!, error: true, onDismiss: controller.clearMessages),
          ],
          if (user.notice != null) ...[
            const SizedBox(height: 10),
            _MessageBanner(message: user.notice!, error: false, onDismiss: controller.clearMessages),
          ],
          const SizedBox(height: 12),
          _PushCard(user: user),
          const SizedBox(height: 12),
          _FavoritesSection(user: user),
          const SizedBox(height: 12),
          _AlertsSection(user: user),
          if (ads.enabled) ...[
            const SizedBox(height: 6),
            Center(child: BannerAdSlot(ads: ads)),
          ],
          const SizedBox(height: 12),
          SectionCard(
            title: 'Uygulama',
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: Column(
              children: [
                ListTile(
                  dense: true,
                  leading: const Icon(Icons.gavel_rounded, size: 21),
                  title: const Text('Yasal Uyarı, Kaynaklar ve Gizlilik', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5)),
                  subtitle: const Text('Bağımsızlık beyanı, veri gecikmeleri, lisanslar', style: TextStyle(fontSize: 11.5)),
                  trailing: const Icon(Icons.chevron_right_rounded),
                  onTap: () => context.push('/legal'),
                ),
                const Divider(height: 1),
                ListTile(
                  dense: true,
                  leading: const Icon(Icons.code_rounded, size: 21),
                  title: const Text('Açık Kaynak Deposu', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5)),
                  subtitle: const SelectableText(AppConfig.githubUrl, style: TextStyle(fontSize: 11.5)),
                ),
                const Divider(height: 1),
                ListTile(
                  dense: true,
                  leading: const Icon(Icons.info_outline_rounded, size: 21),
                  title: const Text('Sürüm', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5)),
                  subtitle: Text('Enerji Radar TR v${AppConfig.appVersion} · Bağımsız analiz platformu', style: const TextStyle(fontSize: 11.5)),
                ),
              ],
            ),
          ),
          const SizedBox(height: 4),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 6),
            child: Text(
              'Bu uygulama EPDK, EPİAŞ, TEİAŞ veya hiçbir kamu kurumuyla resmi bağlantılı değildir. Veriler kamuya açık kaynaklardan derlenir ve yalnızca bilgilendirme amaçlıdır; yatırım tavsiyesi değildir.',
              style: Theme.of(context).textTheme.labelSmall?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant, height: 1.4),
            ),
          ),
        ],
      ),
    );
  }
}

class _MessageBanner extends StatelessWidget {
  final String message;
  final bool error;
  final VoidCallback onDismiss;
  const _MessageBanner({required this.message, required this.error, required this.onDismiss});

  @override
  Widget build(BuildContext context) {
    final color = error ? const Color(0xFFDC2626) : const Color(0xFF0F766E);
    return Container(
      padding: const EdgeInsets.fromLTRB(12, 9, 4, 9),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.09),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: color.withValues(alpha: 0.28)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 1),
            child: Icon(error ? Icons.error_outline_rounded : Icons.check_circle_outline_rounded, size: 17, color: color),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              message,
              style: Theme.of(context).textTheme.bodySmall?.copyWith(height: 1.35, fontWeight: FontWeight.w600),
            ),
          ),
          IconButton(
            visualDensity: VisualDensity.compact,
            icon: const Icon(Icons.close_rounded, size: 16),
            onPressed: onDismiss,
          ),
        ],
      ),
    );
  }
}

class _AccountCard extends ConsumerWidget {
  final UserState user;
  const _AccountCard({required this.user});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final controller = ref.read(userProvider.notifier);
    if (user.signedIn) {
      final name = user.displayName ?? user.email ?? 'Google kullanıcısı';
      final initial = name.trim().isEmpty ? '?' : name.trim().characters.first.toUpperCase();
      return SectionCard(
        child: Row(
          children: [
            CircleAvatar(
              radius: 24,
              backgroundColor: theme.colorScheme.primary.withValues(alpha: 0.15),
              child: Text(initial, style: theme.textTheme.titleLarge?.copyWith(color: theme.colorScheme.primary, fontWeight: FontWeight.w900)),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(name, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
                  if (user.email != null) Text(user.email!, style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                  const SizedBox(height: 5),
                  Pill(
                    text: user.remoteActive ? 'Bulut senkronizasyonu aktif' : 'Favoriler cihazda saklanıyor',
                    color: user.remoteActive ? const Color(0xFF15803D) : const Color(0xFF64748B),
                    icon: user.remoteActive ? Icons.cloud_done_rounded : Icons.smartphone_rounded,
                  ),
                ],
              ),
            ),
            TextButton(
              onPressed: user.busy ? null : () => controller.signOut(),
              child: const Text('Çıkış'),
            ),
          ],
        ),
      );
    }

    return SectionCard(
      title: 'Hesap',
      subtitle: 'Piyasa, santral, hava ve makro veriler tamamen anonim ve ücretsizdir. Google ile giriş yalnızca favoriler ve alarmları senkronize etmek içindir.',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              CircleAvatar(
                radius: 20,
                backgroundColor: theme.colorScheme.surfaceContainer,
                child: Icon(Icons.person_outline_rounded, color: theme.colorScheme.onSurfaceVariant),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('Misafir kullanıcı', style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800)),
                    Text('Favori ve alarmlar bu cihazda saklanıyor.', style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: user.busy ? null : () => controller.signInWithGoogle(),
              icon: user.busy
                  ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.login_rounded, size: 18),
              label: Text(user.busy ? 'Giriş yapılıyor…' : 'Google ile Giriş Yap'),
            ),
          ),
          if (!user.firebaseAvailable) ...[
            const SizedBox(height: 8),
            Text(
              'Not: Bu derlemede Firebase yapılandırması (google-services.json) bulunmadığından Google girişi devre dışıdır. '
              'Tüm özellikler anonim/çevrimdışı çalışır; favoriler ve alarmlar cihazda saklanır.',
              style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35),
            ),
          ],
        ],
      ),
    );
  }
}

class _PushCard extends ConsumerWidget {
  final UserState user;
  const _PushCard({required this.user});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final controller = ref.read(userProvider.notifier);
    return SectionCard(
      title: 'Anlık Bildirimler (FCM)',
      subtitle: 'Yarınki PTF yayımlandığında, PTF/SMF eşiklerinde, seçili santralde PMS arıza/bakım duyurusunda veya 100 m rüzgar eşik aşımlarında bildirim alın.',
      trailing: Pill(
        text: user.pushEnabled ? 'ETKİN' : 'KAPALI',
        color: user.pushEnabled ? const Color(0xFF15803D) : const Color(0xFF64748B),
        icon: user.pushEnabled ? Icons.notifications_active_rounded : Icons.notifications_off_outlined,
      ),
      child: Row(
        children: [
          Expanded(
            child: Text(
              user.pushEnabled
                  ? 'Bu cihaz bildirimlere kayıtlı. Alarm kurallarınızı aşağıdan yönetebilirsiniz.'
                  : 'Bildirimleri etkinleştirmek için izin vermeniz gerekir. Alarm kuralları cihazda/hesabınızda saklanır.',
              style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35),
            ),
          ),
          const SizedBox(width: 8),
          OutlinedButton(
            onPressed: user.busy ? null : () => controller.enablePush(),
            child: Text(user.pushEnabled ? 'Yenile' : 'Etkinleştir'),
          ),
        ],
      ),
    );
  }
}

// ===========================================================================
// Favorites
// ===========================================================================
class _FavoritesSection extends ConsumerWidget {
  final UserState user;
  const _FavoritesSection({required this.user});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final controller = ref.read(userProvider.notifier);
    return SectionCard(
      title: 'Favorilerim',
      subtitle: user.favorites.isEmpty
          ? 'Santral, il veya ilçe ekleyerek hızlı erişim sağlayın.'
          : '${user.favorites.length} kayıt · ${user.remoteActive ? 'bulut ile senkronize' : 'cihazda saklanıyor'}',
      trailing: IconButton(
        tooltip: 'Favori ekle',
        icon: const Icon(Icons.add_circle_outline_rounded),
        onPressed: () async {
          final picked = await showModalBottomSheet<_FavoritePick>(
            context: context,
            isScrollControlled: true,
            useSafeArea: true,
            builder: (_) => const _AddFavoriteSheet(),
          );
          if (picked == null || !context.mounted) return;
          final added = await controller.toggleFavorite(picked.type, picked.id, name: picked.name);
          if (!context.mounted) return;
          final error = ref.read(userProvider).error;
          showAppSnackBar(
            context,
            error ?? (added ? '${picked.name} favorilere eklendi.' : '${picked.name} favorilerden çıkarıldı.'),
            error: error != null,
          );
        },
      ),
      child: user.favorites.isEmpty
          ? EmptyStateView(
              icon: Icons.favorite_border_rounded,
              title: 'Henüz favoriniz yok',
              message: 'İlgilendiğiniz santralleri, illeri ve ilçeleri favorilere ekleyerek Panel\'den hızlıca ulaşabilirsiniz.',
              action: FilledButton.tonalIcon(
                onPressed: () async {
                  final picked = await showModalBottomSheet<_FavoritePick>(
                    context: context,
                    isScrollControlled: true,
                    useSafeArea: true,
                    builder: (_) => const _AddFavoriteSheet(),
                  );
                  if (picked == null) return;
                  await controller.toggleFavorite(picked.type, picked.id, name: picked.name);
                },
                icon: const Icon(Icons.add_rounded, size: 18),
                label: const Text('Favori Ekle'),
              ),
            )
          : Column(
              children: [
                for (final favorite in user.favorites)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 6),
                    child: InkWell(
                      borderRadius: BorderRadius.circular(10),
                      onTap: () {
                        if (favorite.entityType == 'plant') {
                          context.push('/plants/${favorite.entityId}');
                        } else {
                          context.push('/weather/${favorite.entityType}/${favorite.entityId}', extra: favorite.name);
                        }
                      },
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                        decoration: BoxDecoration(color: theme.colorScheme.surfaceContainerLow, borderRadius: BorderRadius.circular(12)),
                        child: Row(
                          children: [
                            Icon(
                              favorite.entityType == 'plant'
                                  ? Icons.factory_outlined
                                  : (favorite.entityType == 'province' ? Icons.location_city_rounded : Icons.place_outlined),
                              size: 19,
                              color: theme.colorScheme.primary,
                            ),
                            const SizedBox(width: 9),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(favorite.name ?? 'Kayıt #${favorite.entityId}', style: theme.textTheme.titleSmall?.copyWith(fontSize: 13, fontWeight: FontWeight.w800)),
                                  if (favorite.detail != null)
                                    Text(favorite.detail!, style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                                ],
                              ),
                            ),
                            IconButton(
                              tooltip: 'Favoriden çıkar',
                              visualDensity: VisualDensity.compact,
                              icon: const Icon(Icons.close_rounded, size: 18),
                              onPressed: () => controller.removeFavorite(favorite),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
              ],
            ),
    );
  }
}

class _FavoritePick {
  final String type;
  final int id;
  final String name;
  const _FavoritePick(this.type, this.id, this.name);
}

class _AddFavoriteSheet extends ConsumerStatefulWidget {
  const _AddFavoriteSheet();

  @override
  ConsumerState<_AddFavoriteSheet> createState() => _AddFavoriteSheetState();
}

class _AddFavoriteSheetState extends ConsumerState<_AddFavoriteSheet> {
  String _type = 'plant';
  String _query = '';
  List<Plant>? _plants;
  List<DemoDistrict>? _districts;

  @override
  void initState() {
    super.initState();
    _loadPlants();
    _loadDistricts();
  }

  Future<void> _loadPlants() async {
    try {
      final data = await ref.read(repositoryProvider).plants();
      if (mounted) setState(() => _plants = data.items);
    } catch (_) {
      if (mounted) setState(() => _plants = []);
    }
  }

  Future<void> _loadDistricts() async {
    try {
      final data = await ref.read(repositoryProvider).demoDistricts();
      if (mounted) setState(() => _districts = data);
    } catch (_) {
      if (mounted) setState(() => _districts = []);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final provinces = ref.watch(weatherProvincesProvider);
    final normalized = _query.trim().toLowerCase();
    final items = <Widget>[];

    if (_type == 'plant') {
      final plants = _plants;
      if (plants == null) {
        items.add(const LoadingView(message: 'Santraller yükleniyor…'));
      } else {
        for (final plant in plants.where((p) => normalized.isEmpty || p.name.toLowerCase().contains(normalized) || (p.organizationName ?? '').toLowerCase().contains(normalized))) {
          items.add(ListTile(
            dense: true,
            leading: Icon(fuelStyle(plant.fuelType).icon, color: fuelStyle(plant.fuelType).color, size: 20),
            title: Text(plant.name, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5)),
            subtitle: Text('${fuelStyle(plant.fuelType).label} · ${plant.locationLabel}', style: const TextStyle(fontSize: 11.5)),
            trailing: const Icon(Icons.add_rounded, size: 18),
            onTap: () => Navigator.of(context).pop(_FavoritePick('plant', plant.id, plant.name)),
          ));
        }
      }
    } else if (_type == 'province') {
      provinces.when(
        loading: () => items.add(const LoadingView(message: 'İller yükleniyor…')),
        error: (error, _) => items.add(ErrorStateView(message: 'İller yüklenemedi.', compact: true)),
        data: (data) {
          final sorted = [...data.items]..sort((a, b) => a.name.compareTo(b.name));
          for (final province in sorted.where((p) => normalized.isEmpty || p.name.toLowerCase().contains(normalized))) {
            items.add(ListTile(
              dense: true,
              leading: const Icon(Icons.location_city_rounded, size: 20),
              title: Text(province.name, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5)),
              subtitle: Text('${province.region} · Plaka ${province.plateCode}', style: const TextStyle(fontSize: 11.5)),
              trailing: const Icon(Icons.add_rounded, size: 18),
              onTap: () => Navigator.of(context).pop(_FavoritePick('province', province.provinceId, province.name)),
            ));
          }
        },
      );
    } else {
      final districts = _districts;
      if (districts == null) {
        items.add(const LoadingView(message: 'İlçeler yükleniyor…'));
      } else {
        final filtered = districts
            .where((d) => normalized.isEmpty || d.name.toLowerCase().contains(normalized) || d.provinceName.toLowerCase().contains(normalized))
            .toList();
        if (filtered.isEmpty) {
          items.add(const EmptyStateView(icon: Icons.search_off_rounded, title: 'İlçe bulunamadı', message: 'Demo paketinde yalnızca seçili ilçeler için hava verisi vardır.'));
        }
        for (final district in filtered) {
          items.add(ListTile(
            dense: true,
            leading: const Icon(Icons.place_outlined, size: 20),
            title: Text(district.name, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5)),
            subtitle: Text('${district.provinceName} · İlçe', style: const TextStyle(fontSize: 11.5)),
            trailing: const Icon(Icons.add_rounded, size: 18),
            onTap: () => Navigator.of(context).pop(_FavoritePick('district', district.id, district.name)),
          ));
        }
      }
    }

    return Padding(
      padding: EdgeInsets.fromLTRB(18, 16, 18, MediaQuery.of(context).viewInsets.bottom + 14),
      child: SizedBox(
        height: MediaQuery.of(context).size.height * 0.72,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Favori Ekle', style: theme.textTheme.titleLarge?.copyWith(fontSize: 18)),
            const SizedBox(height: 10),
            SegmentedButton<String>(
              showSelectedIcon: false,
              segments: const [
                ButtonSegment(value: 'plant', label: Text('Santral')),
                ButtonSegment(value: 'province', label: Text('İl')),
                ButtonSegment(value: 'district', label: Text('İlçe')),
              ],
              selected: {_type},
              onSelectionChanged: (selection) => setState(() => _type = selection.first),
            ),
            const SizedBox(height: 10),
            TextField(
              onChanged: (value) => setState(() => _query = value),
              decoration: const InputDecoration(hintText: 'Ara…', prefixIcon: Icon(Icons.search_rounded, size: 19)),
            ),
            if (_type == 'district')
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Text(
                  'Demo/çevrimdışı pakette 16 seçili ilçe için hava tahmini ve GES verisi bulunur.',
                  style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
                ),
              ),
            const SizedBox(height: 6),
            Expanded(child: ListView(children: items)),
          ],
        ),
      ),
    );
  }
}

// ===========================================================================
// Alerts
// ===========================================================================
class _AlertsSection extends ConsumerWidget {
  final UserState user;
  const _AlertsSection({required this.user});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final controller = ref.read(userProvider.notifier);
    return SectionCard(
      title: 'Alarmlarım',
      subtitle: user.alerts.isEmpty
          ? 'Fiyat eşiği, yarınki PTF, PMS arıza veya rüzgar hızı alarmı oluşturun.'
          : '${user.alerts.length} kural · ${user.remoteActive ? 'bulut ile senkronize' : 'cihazda saklanıyor'}',
      trailing: IconButton(
        tooltip: 'Alarm ekle',
        icon: const Icon(Icons.add_alert_outlined),
        onPressed: () async {
          final created = await showModalBottomSheet<bool>(
            context: context,
            isScrollControlled: true,
            useSafeArea: true,
            builder: (_) => const _AddAlertSheet(),
          );
          if (created == true && context.mounted) {
            final error = ref.read(userProvider).error;
            showAppSnackBar(context, error ?? 'Alarm kuralı eklendi.', error: error != null);
          }
        },
      ),
      child: user.alerts.isEmpty
          ? EmptyStateView(
              icon: Icons.notifications_none_rounded,
              title: 'Henüz alarm kuralınız yok',
              message: 'Örnek: "Yarınki PTF açıklandığında bildir" veya "PTF ≥ 3.000 TL/MWh olduğunda".',
              action: FilledButton.tonalIcon(
                onPressed: () async {
                  final created = await showModalBottomSheet<bool>(
                    context: context,
                    isScrollControlled: true,
                    useSafeArea: true,
                    builder: (_) => const _AddAlertSheet(),
                  );
                  if (created == true && context.mounted) {
                    final error = ref.read(userProvider).error;
                    showAppSnackBar(context, error ?? 'Alarm kuralı eklendi.', error: error != null);
                  }
                },
                icon: const Icon(Icons.add_alert_outlined, size: 18),
                label: const Text('Alarm Oluştur'),
              ),
            )
          : Column(
              children: [
                for (final alert in user.alerts)
                  Container(
                    margin: const EdgeInsets.only(bottom: 8),
                    padding: const EdgeInsets.fromLTRB(11, 8, 4, 8),
                    decoration: BoxDecoration(color: theme.colorScheme.surfaceContainerLow, borderRadius: BorderRadius.circular(12)),
                    child: Row(
                      children: [
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                alert.label,
                                style: theme.textTheme.bodySmall?.copyWith(
                                  fontWeight: FontWeight.w700,
                                  color: alert.isEnabled ? null : theme.colorScheme.onSurfaceVariant,
                                ),
                              ),
                              const SizedBox(height: 3),
                              Text(
                                alert.lastTriggeredAt != null
                                    ? 'Son tetiklenme: ${Fmt.dayMonthTime(alert.lastTriggeredAt)}'
                                    : 'Henüz tetiklenmedi · ${alert.isEnabled ? 'aktif' : 'duraklatıldı'}',
                                style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, fontSize: 10.5),
                              ),
                            ],
                          ),
                        ),
                        Switch(
                          value: alert.isEnabled,
                          onChanged: (value) => controller.toggleAlert(alert, value),
                        ),
                        IconButton(
                          tooltip: 'Sil',
                          visualDensity: VisualDensity.compact,
                          icon: const Icon(Icons.delete_outline_rounded, size: 19),
                          onPressed: () => controller.deleteAlert(alert.id),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
    );
  }
}

class _AddAlertSheet extends ConsumerStatefulWidget {
  const _AddAlertSheet();

  @override
  ConsumerState<_AddAlertSheet> createState() => _AddAlertSheetState();
}

class _AddAlertSheetState extends ConsumerState<_AddAlertSheet> {
  String _alertType = 'ptf_tomorrow_published';
  String _operator = 'gte';
  final TextEditingController _threshold = TextEditingController(text: '3000');
  List<Plant>? _plants;
  Plant? _selectedPlant;
  ProvinceWeather? _selectedProvince;
  DemoDistrict? _selectedDistrict;
  bool _targetIsDistrict = false;
  String? _localError;
  bool _submitting = false;

  static const _types = [
    ('ptf_tomorrow_published', 'Yarınki PTF yayımlandığında'),
    ('ptf_threshold', 'PTF eşiği'),
    ('smf_threshold', 'SMF eşiği'),
    ('wind_threshold', '100m rüzgar hızı eşiği'),
    ('plant_pms_outage', 'Santral PMS arıza/bakım'),
  ];

  @override
  void initState() {
    super.initState();
    _loadPlants();
  }

  @override
  void dispose() {
    _threshold.dispose();
    super.dispose();
  }

  Future<void> _loadPlants() async {
    try {
      final data = await ref.read(repositoryProvider).plants();
      if (mounted) setState(() => _plants = data.items);
    } catch (_) {
      if (mounted) setState(() => _plants = []);
    }
  }

  void _onTypeChanged(String value) {
    setState(() {
      _alertType = value;
      _localError = null;
      if (value == 'ptf_threshold') _threshold.text = '3000';
      if (value == 'smf_threshold') _threshold.text = '3000';
      if (value == 'wind_threshold') _threshold.text = '15';
    });
  }

  String _typeLabel(String type) {
    for (final entry in _types) {
      if (entry.$1 == type) return entry.$2;
    }
    return type;
  }

  Future<void> _submit() async {
    if (_submitting) return;
    setState(() {
      _localError = null;
      _submitting = true;
    });
    final controller = ref.read(userProvider.notifier);
    double? threshold;
    int? targetId;
    String? targetType;
    String? targetName;

    switch (_alertType) {
      case 'ptf_threshold':
      case 'smf_threshold':
        threshold = double.tryParse(_threshold.text.trim().replaceAll(',', '.'));
        if (threshold == null || threshold < 0) {
          setState(() {
            _localError = 'Geçerli bir eşik değeri girin (TL/MWh).';
            _submitting = false;
          });
          return;
        }
      case 'wind_threshold':
        threshold = double.tryParse(_threshold.text.trim().replaceAll(',', '.'));
        if (threshold == null || threshold <= 0 || threshold > 60) {
          setState(() {
            _localError = 'Rüzgar eşiği 0–60 m/s arasında olmalı.';
            _submitting = false;
          });
          return;
        }
        if (_targetIsDistrict) {
          if (_selectedDistrict == null) {
            setState(() {
              _localError = 'Bir ilçe seçin.';
              _submitting = false;
            });
            return;
          }
          targetId = _selectedDistrict!.id;
          targetType = 'district';
          targetName = _selectedDistrict!.name;
        } else {
          if (_selectedProvince == null) {
            setState(() {
              _localError = 'Bir il seçin.';
              _submitting = false;
            });
            return;
          }
          targetId = _selectedProvince!.provinceId;
          targetType = 'province';
          targetName = _selectedProvince!.name;
        }
      case 'plant_pms_outage':
        if (_selectedPlant == null) {
          setState(() {
            _localError = 'Bir santral seçin.';
            _submitting = false;
          });
          return;
        }
        targetId = _selectedPlant!.id;
        targetType = 'plant';
        targetName = _selectedPlant!.name;
    }

    final ok = await controller.addAlert(
      alertType: _alertType,
      targetId: targetId,
      targetType: targetType,
      thresholdValue: threshold,
      operator: (_alertType == 'ptf_threshold' || _alertType == 'smf_threshold' || _alertType == 'wind_threshold') ? (_alertType == 'wind_threshold' ? 'gte' : _operator) : null,
      targetName: targetName,
    );
    if (!mounted) return;
    if (ok) {
      Navigator.of(context).pop(true);
    } else {
      setState(() {
        _submitting = false;
        _localError = ref.read(userProvider).error ?? 'Alarm eklenemedi.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final provinces = ref.watch(weatherProvincesProvider);
    final districts = ref.watch(demoIndexProvider);
    final needsThreshold = _alertType == 'ptf_threshold' || _alertType == 'smf_threshold' || _alertType == 'wind_threshold';

    return Padding(
      padding: EdgeInsets.fromLTRB(18, 16, 18, MediaQuery.of(context).viewInsets.bottom + 18),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Alarm Kuralı Oluştur', style: theme.textTheme.titleLarge?.copyWith(fontSize: 18)),
            const SizedBox(height: 4),
            Text(
              'Alarm kuralları anlık bildirim (FCM) ile iletilir. Sunucu tarafında 6 saatlik tekrar koruması (cooldown) uygulanır.',
              style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35),
            ),
            const SizedBox(height: 12),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final entry in _types)
                  ChoiceChip(
                    label: Text(entry.$2),
                    selected: _alertType == entry.$1,
                    onSelected: (_) => _onTypeChanged(entry.$1),
                  ),
              ],
            ),
            const SizedBox(height: 14),
            if (needsThreshold) ...[
              Row(
                children: [
                  if (_alertType != 'wind_threshold') ...[
                    Expanded(
                      child: Wrap(
                        spacing: 6,
                        children: [
                          for (final op in const [('gte', '≥'), ('gt', '>'), ('lte', '≤'), ('lt', '<')])
                            ChoiceChip(
                              label: Text(op.$2),
                              selected: _operator == op.$1,
                              onSelected: (_) => setState(() => _operator = op.$1),
                            ),
                        ],
                      ),
                    ),
                    const SizedBox(width: 8),
                  ],
                  Expanded(
                    child: TextField(
                      controller: _threshold,
                      keyboardType: const TextInputType.numberWithOptions(decimal: true),
                      decoration: InputDecoration(
                        labelText: _alertType == 'wind_threshold' ? 'Eşik (m/s)' : 'Eşik (TL/MWh)',
                      ),
                    ),
                  ),
                ],
              ),
              if (_alertType == 'wind_threshold') ...[
                const SizedBox(height: 8),
                Text('Rüzgar alarmı 100 m hub yüksekliği tahmini için değerlendirilir; eşik aşımı veya fırtına (cut-out) rejiminde tetiklenir.', style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant, height: 1.35)),
              ],
            ],
            if (_alertType == 'plant_pms_outage') ...[
              if (_plants == null)
                const LoadingView(message: 'Santraller yükleniyor…')
              else
                DropdownButtonFormField<int>(
                  initialValue: _selectedPlant?.id,
                  isExpanded: true,
                  decoration: const InputDecoration(labelText: 'Santral seç'),
                  items: [
                    for (final plant in _plants!)
                      DropdownMenuItem(value: plant.id, child: Text('${plant.name} · ${plant.locationLabel}', overflow: TextOverflow.ellipsis)),
                  ],
                  onChanged: (value) {
                    if (value == null) return;
                    setState(() => _selectedPlant = _plants!.where((p) => p.id == value).firstOrNull);
                  },
                ),
            ],
            if (_alertType == 'wind_threshold') ...[
              const SizedBox(height: 10),
              Row(
                children: [
                  ChoiceChip(
                    label: const Text('İl'),
                    selected: !_targetIsDistrict,
                    onSelected: (_) => setState(() => _targetIsDistrict = false),
                  ),
                  const SizedBox(width: 6),
                  ChoiceChip(
                    label: const Text('İlçe'),
                    selected: _targetIsDistrict,
                    onSelected: (_) => setState(() => _targetIsDistrict = true),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              if (!_targetIsDistrict)
                provinces.when(
                  loading: () => const LinearProgressIndicator(),
                  error: (error, _) => Text('İller yüklenemedi.', style: theme.textTheme.bodySmall),
                  data: (data) {
                    final sorted = [...data.items]..sort((a, b) => a.name.compareTo(b.name));
                    return DropdownButtonFormField<int>(
                      initialValue: _selectedProvince?.provinceId,
                      isExpanded: true,
                      decoration: const InputDecoration(labelText: 'İl seç'),
                      items: [
                        for (final p in sorted) DropdownMenuItem(value: p.provinceId, child: Text('${p.name} (${p.plateCode})')),
                      ],
                      onChanged: (value) => setState(() => _selectedProvince = sorted.where((p) => p.provinceId == value).firstOrNull),
                    );
                  },
                )
              else
                districts.when(
                  loading: () => const LinearProgressIndicator(),
                  error: (error, _) => Text('İlçeler yüklenemedi.', style: theme.textTheme.bodySmall),
                  data: (index) {
                    final entries = index.districts.entries.toList()
                      ..sort((a, b) => a.key.compareTo(b.key));
                    return DropdownButtonFormField<int>(
                      initialValue: _selectedDistrict?.id,
                      isExpanded: true,
                      decoration: const InputDecoration(labelText: 'İlçe seç (demo paketi)'),
                      items: [
                        for (final entry in entries)
                          DropdownMenuItem(
                            value: entry.value,
                            child: Text('${entry.key.split('|').first} · ${_provinceName(index, entry.key)}', overflow: TextOverflow.ellipsis),
                          ),
                      ],
                      onChanged: (value) {
                        for (final entry in entries) {
                          if (entry.value == value) {
                            setState(() {
                              _selectedDistrict = DemoDistrict(
                                id: entry.value,
                                name: entry.key.split('|').first,
                                provinceName: _provinceName(index, entry.key),
                                provinceId: int.tryParse(entry.key.split('|').last) ?? 0,
                              );
                            });
                          }
                        }
                      },
                    );
                  },
                ),
            ],
            const SizedBox(height: 14),
            if (_localError != null) ...[
              Text(_localError!, style: TextStyle(color: theme.colorScheme.error, fontSize: 12.5, fontWeight: FontWeight.w600)),
              const SizedBox(height: 8),
            ],
            SizedBox(
              width: double.infinity,
              child: FilledButton.icon(
                onPressed: _submitting ? null : _submit,
                icon: _submitting
                    ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                    : const Icon(Icons.notifications_active_outlined, size: 18),
                label: Text('Alarmı Kaydet: ${_typeLabel(_alertType)}'),
              ),
            ),
          ],
        ),
      ),
    );
  }

  String _provinceName(DemoIndex index, String key) {
    final parts = key.split('|');
    final plate = int.tryParse(parts.length > 1 ? parts[1] : '') ?? 0;
    for (final province in index.provinces) {
      if (province['id'] == plate) return province['name']?.toString() ?? '';
    }
    return '';
  }
}
