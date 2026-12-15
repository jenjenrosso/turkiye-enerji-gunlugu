import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/format.dart';
import '../../data/models.dart';
import '../../state/providers.dart';
import '../../widgets/common.dart';

class LegalScreen extends ConsumerWidget {
  const LegalScreen({super.key});

  static const _weatherLicenseLabels = {
    'open_data_grib': 'ECMWF Open Data (CC BY 4.0)',
    'met_norway': 'MET Norway Locationforecast (CC BY 4.0)',
    'open_meteo_free': 'Open-Meteo (CC BY 4.0 — ticari kullanım kısıtlı)',
  };

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final legal = ref.watch(legalProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Yasal Uyarı ve Kaynaklar')),
      body: AsyncView<LegalData>(
        value: legal,
        onRetry: () => ref.invalidate(legalProvider),
        loadingMessage: 'Yasal bilgiler yükleniyor…',
        builder: (data) => ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 28),
          children: [
            _LegalNotice(
              icon: Icons.gavel_rounded,
              title: 'Bağımsızlık Beyanı',
              text: data.independenceStatement,
              color: const Color(0xFF0F766E),
            ),
            _LegalNotice(
              icon: Icons.warning_amber_rounded,
              title: 'Yasal Uyarı',
              text: data.disclaimer,
              color: const Color(0xFFD97706),
            ),
            SectionCard(
              title: 'Veri Kaynakları ve Kullanım Amaçları',
              child: Column(
                children: [
                  for (final source in data.sources)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(source.name, style: Theme.of(context).textTheme.titleSmall?.copyWith(fontSize: 13, fontWeight: FontWeight.w800)),
                          const SizedBox(height: 2),
                          Text(source.usage, style: Theme.of(context).textTheme.bodySmall?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant, height: 1.35)),
                          if (source.url.isNotEmpty)
                            SelectableText(source.url, style: Theme.of(context).textTheme.labelSmall?.copyWith(color: Theme.of(context).colorScheme.primary, fontSize: 10.5)),
                        ],
                      ),
                    ),
                ],
              ),
            ),
            SectionCard(
              title: 'Veri Gecikmeleri ve Yayım Sıklığı',
              child: Column(
                children: [
                  for (final delay in data.dataDelays)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(child: Text(delay.dataset, style: Theme.of(context).textTheme.titleSmall?.copyWith(fontSize: 13, fontWeight: FontWeight.w800))),
                              Pill(text: delay.delay, color: const Color(0xFF2563EB)),
                            ],
                          ),
                          const SizedBox(height: 3),
                          Text(delay.description, style: Theme.of(context).textTheme.bodySmall?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant, height: 1.35)),
                        ],
                      ),
                    ),
                ],
              ),
            ),
            SectionCard(
              title: 'Hava Verisi Lisansları',
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  for (final entry in data.weatherLicenses.entries)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(_weatherLicenseLabels[entry.key] ?? entry.key, style: Theme.of(context).textTheme.titleSmall?.copyWith(fontSize: 13, fontWeight: FontWeight.w800)),
                          const SizedBox(height: 2),
                          Text(entry.value, style: Theme.of(context).textTheme.bodySmall?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant, height: 1.35)),
                        ],
                      ),
                    ),
                  Text(
                    'Reklam (AdMob) yalnızca ticari kullanıma uygun hava sağlayıcılarıyla (ECMWF Open Data veya MET Norway) etkinleştirilebilir; '
                    'open_meteo_free ile reklam birlikte kullanılamaz. Bu derlemede reklamlar kapalıdır.',
                    style: Theme.of(context).textTheme.labelSmall?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant, height: 1.35),
                  ),
                ],
              ),
            ),
            SectionCard(
              title: 'Gizlilik ve İletişim',
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  KeyValueRow(label: 'Gizlilik politikası', value: data.privacyPolicyUrl),
                  SelectableText(
                    data.privacyPolicyUrl,
                    style: Theme.of(context).textTheme.labelSmall?.copyWith(color: Theme.of(context).colorScheme.primary),
                  ),
                  const SizedBox(height: 8),
                  KeyValueRow(label: 'İletişim / Geri bildirim', value: data.contact),
                  KeyValueRow(label: 'Minimum uygulama sürümü', value: data.minimumAppVersion),
                  const SizedBox(height: 4),
                  Text(
                    'Uygulama anonim kullanımda kişisel veri toplamaz; favori ve alarmlar cihazda saklanır. Google ile giriş isteğe bağlıdır ve yalnızca e-posta, görünen ad ve FCM cihaz token\'ı sunucuda saklanır. Konum izni istenmez.',
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant, height: 1.4),
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                '${data.appName} · Bağımsız analiz platformu · Bu ekran ${Fmt.dayMonthTime(DateTime.now().toUtc())} (TRT) itibarıyla derlenmiştir.',
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.labelSmall?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _LegalNotice extends StatelessWidget {
  final IconData icon;
  final String title;
  final String text;
  final Color color;
  const _LegalNotice({required this.icon, required this.title, required this.text, required this.color});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return SectionCard(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            padding: const EdgeInsets.all(8),
            decoration: BoxDecoration(color: color.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(10)),
            child: Icon(icon, color: color, size: 20),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800)),
                const SizedBox(height: 4),
                Text(text, style: theme.textTheme.bodySmall?.copyWith(height: 1.45)),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
