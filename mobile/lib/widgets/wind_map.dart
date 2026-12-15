import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart';

import '../core/format.dart';
import '../data/models.dart';

/// OpenStreetMap based wind potential map of Türkiye's 81 provinces.
/// Province circles are coloured by the current 100 m wind regime and sized by
/// the 24h wind potential index. Tiles require internet; markers and circles
/// still render offline.
class WindMap extends StatelessWidget {
  final List<ProvinceWeather> provinces;
  final int? selectedProvinceId;
  final ValueChanged<ProvinceWeather>? onSelect;
  final double height;

  const WindMap({
    super.key,
    required this.provinces,
    this.selectedProvinceId,
    this.onSelect,
    this.height = 380,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final topIds = (provinces.toList()
          ..sort((a, b) => (b.windPotentialIndex ?? 0).compareTo(a.windPotentialIndex ?? 0)))
        .take(10)
        .map((p) => p.provinceId)
        .toSet();

    final circles = <CircleMarker>[];
    final markers = <Marker>[];
    for (final province in provinces) {
      final selected = province.provinceId == selectedProvinceId;
      final regimeColor = windRegimeColor(province.regime);
      final potential = (province.windPotentialIndex ?? 0).clamp(0, 100).toDouble();
      final radius = selected ? 24.0 : (13.0 + potential * 0.17).clamp(13.0, 27.0);
      circles.add(
        CircleMarker(
          point: LatLng(province.lat, province.lon),
          radius: radius,
          color: regimeColor.withValues(alpha: selected ? 0.88 : 0.68),
          borderStrokeWidth: selected ? 3.5 : 1.6,
          borderColor: selected ? const Color(0xFF0F172A) : Colors.white,
        ),
      );
      final showLabel = selected || topIds.contains(province.provinceId);
      markers.add(
        Marker(
          point: LatLng(province.lat, province.lon),
          width: selected ? 120 : 92,
          height: 34,
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () => onSelect?.call(province),
            child: Center(
              child: showLabel
                  ? Container(
                      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                      decoration: BoxDecoration(
                        color: selected ? const Color(0xFF0F172A) : Colors.white.withValues(alpha: 0.9),
                        borderRadius: BorderRadius.circular(8),
                        boxShadow: const [BoxShadow(color: Color(0x33000000), blurRadius: 3, offset: Offset(0, 1))],
                      ),
                      child: Text(
                        selected
                            ? '${province.name} · ${Fmt.number(province.currentWind100m, decimals: 1)} m/s'
                            : province.name,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 10,
                          fontWeight: FontWeight.w800,
                          color: selected ? Colors.white : const Color(0xFF0F172A),
                        ),
                      ),
                    )
                  : const SizedBox.shrink(),
            ),
          ),
        ),
      );
    }

    return ClipRRect(
      borderRadius: BorderRadius.circular(16),
      child: SizedBox(
        height: height,
        child: Stack(
          children: [
            FlutterMap(
              options: MapOptions(
                initialCenter: const LatLng(39.1, 35.2),
                initialZoom: 5.35,
                minZoom: 4.2,
                maxZoom: 10,
                backgroundColor: theme.brightness == Brightness.dark ? const Color(0xFF111C2E) : const Color(0xFFDCE8EC),
                interactionOptions: const InteractionOptions(
                  flags: InteractiveFlag.all & ~InteractiveFlag.rotate,
                ),
              ),
              children: [
                TileLayer(
                  urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
                  userAgentPackageName: 'tr.enerjiradar.enerji_radar',
                  maxZoom: 19,
                ),
                CircleLayer(circles: circles),
                MarkerLayer(markers: markers),
              ],
            ),
            Positioned(
              right: 8,
              bottom: 6,
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.85),
                  borderRadius: BorderRadius.circular(6),
                ),
                child: const Text(
                  '© OpenStreetMap katkıcıları',
                  style: TextStyle(fontSize: 9.5, color: Color(0xFF334155), fontWeight: FontWeight.w600),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Compact colour legend for wind regimes.
class WindRegimeLegend extends StatelessWidget {
  final bool wrap;
  const WindRegimeLegend({super.key, this.wrap = true});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final items = windRegimeLabels.entries.toList();
    final children = [
      for (final entry in items)
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 10,
              height: 10,
              decoration: BoxDecoration(color: windRegimeColor(entry.key), shape: BoxShape.circle),
            ),
            const SizedBox(width: 4),
            Text(
              entry.value.split(' - ').first,
              style: theme.textTheme.labelSmall?.copyWith(
                fontSize: 10.5,
                color: theme.colorScheme.onSurfaceVariant,
                fontWeight: FontWeight.w600,
              ),
            ),
          ],
        ),
    ];
    if (!wrap) {
      return SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(children: [for (var i = 0; i < children.length; i++) ...[if (i > 0) const SizedBox(width: 10), children[i]]]),
      );
    }
    return Wrap(spacing: 10, runSpacing: 6, children: children);
  }
}
