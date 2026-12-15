import 'dart:math' as math;

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

import '../core/format.dart';
import '../data/models.dart';

class TimePoint {
  final DateTime time;
  final double value;
  const TimePoint(this.time, this.value);
}

class ChartSeries {
  final String label;
  final Color color;
  final List<TimePoint> points;
  final bool dashed;
  final bool fill;

  const ChartSeries({
    required this.label,
    required this.color,
    required this.points,
    this.dashed = false,
    this.fill = false,
  });
}

double _niceInterval(double range) {
  if (range <= 0 || !range.isFinite) return 1;
  final rough = range / 3.5;
  final exponent = (math.log(rough) / math.ln10).floor();
  final fraction = rough / math.pow(10, exponent);
  double niceFraction;
  if (fraction <= 1) {
    niceFraction = 1;
  } else if (fraction <= 2) {
    niceFraction = 2;
  } else if (fraction <= 2.5) {
    niceFraction = 2.5;
  } else if (fraction <= 5) {
    niceFraction = 5;
  } else {
    niceFraction = 10;
  }
  return niceFraction * math.pow(10, exponent);
}

String _axisNumber(double value) {
  final abs = value.abs();
  if (abs == 0) return '0';
  if (abs >= 1000000) return '${Fmt.number(value / 1000000, decimals: 1)}M';
  if (abs >= 10000) return '${Fmt.number(value / 1000, decimals: 1)}B';
  if (abs >= 1000) return Fmt.number(value, decimals: 0);
  if (abs >= 100) return Fmt.number(value, decimals: 0);
  if (abs >= 10) return Fmt.number(value, decimals: 1);
  return Fmt.number(value, decimals: 2);
}

/// Multi-series line chart over time using fl_chart.
class TimeSeriesChart extends StatelessWidget {
  final List<ChartSeries> series;
  final double height;
  final String? unit;
  final bool showLegend;
  final int yDecimals;

  const TimeSeriesChart({
    super.key,
    required this.series,
    this.height = 220,
    this.unit,
    this.showLegend = true,
    this.yDecimals = 0,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cleaned = <ChartSeries>[];
    for (final s in series) {
      final valid = s.points.where((p) => p.value.isFinite).toList()..sort((a, b) => a.time.compareTo(b.time));
      if (valid.isNotEmpty) cleaned.add(ChartSeries(label: s.label, color: s.color, points: valid, dashed: s.dashed, fill: s.fill));
    }
    if (cleaned.isEmpty) {
      return SizedBox(
        height: 80,
        child: Center(
          child: Text('Grafik için veri yok', style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
        ),
      );
    }

    DateTime? minTime;
    DateTime? maxTime;
    var minValue = double.infinity;
    var maxValue = double.negativeInfinity;
    for (final s in cleaned) {
      for (final p in s.points) {
        if (minTime == null || p.time.isBefore(minTime)) minTime = p.time;
        if (maxTime == null || p.time.isAfter(maxTime)) maxTime = p.time;
        if (p.value < minValue) minValue = p.value;
        if (p.value > maxValue) maxValue = p.value;
      }
    }
    minTime ??= DateTime.fromMillisecondsSinceEpoch(0, isUtc: true);
    maxTime ??= minTime;
    var minX = 0.0;
    var maxX = maxTime.difference(minTime).inMinutes / 60.0;
    if (maxX <= 0) maxX = 1.0;

    var minY = minValue;
    var maxY = maxValue;
    if (maxY == minY) {
      minY = minY - (minY.abs() < 1 ? 1 : minY.abs() * 0.1);
      maxY = maxY + (maxY.abs() < 1 ? 1 : maxY.abs() * 0.1);
    }
    // Pad top by 8 %; keep zero baseline when values are non-negative.
    final span = maxY - minY;
    maxY = maxY + span * 0.08;
    if (minValue >= 0 && minY < 0) minY = 0;
    final yInterval = _niceInterval(maxY - minY);
    final xSpanHours = maxX;
    final xInterval = xSpanHours / 3.5;

    final gridColor = theme.colorScheme.outlineVariant.withValues(alpha: 0.35);
    final labelStyle = theme.textTheme.labelSmall?.copyWith(
      color: theme.colorScheme.onSurfaceVariant,
      fontSize: 10,
      fontWeight: FontWeight.w600,
    );

    final bars = <LineChartBarData>[];
    for (final s in cleaned) {
      final spots = <FlSpot>[
        for (final p in s.points) FlSpot(p.time.difference(minTime).inMinutes / 60.0, p.value),
      ];
      bars.add(
        LineChartBarData(
          spots: spots,
          isCurved: spots.length > 2,
          curveSmoothness: 0.18,
          preventCurveOverShooting: true,
          color: s.color,
          barWidth: s.dashed ? 1.6 : 2.4,
          isStrokeCapRound: true,
          dashArray: s.dashed ? [5, 4] : null,
          dotData: FlDotData(show: spots.length <= 2),
          belowBarData: BarAreaData(
            show: s.fill,
            color: s.color.withValues(alpha: 0.12),
          ),
        ),
      );
    }

    Widget chart = SizedBox(
      height: height,
      child: LineChart(
        LineChartData(
          minX: minX,
          maxX: maxX,
          minY: minY,
          maxY: maxY,
          gridData: FlGridData(
            show: true,
            drawVerticalLine: false,
            horizontalInterval: yInterval,
            getDrawingHorizontalLine: (value) => FlLine(color: gridColor, strokeWidth: 1),
          ),
          borderData: FlBorderData(show: false),
          titlesData: FlTitlesData(
            topTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            rightTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            leftTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 42,
                interval: yInterval,
                getTitlesWidget: (value, meta) {
                  if (value == meta.min || value == meta.max) return const SizedBox.shrink();
                  return Padding(
                    padding: const EdgeInsets.only(right: 6),
                    child: Text(_axisNumber(value), style: labelStyle, textAlign: TextAlign.right),
                  );
                },
              ),
            ),
            bottomTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 24,
                interval: xInterval <= 0 ? null : xInterval,
                getTitlesWidget: (value, meta) {
                  if (value <= meta.min + 0.001 || value >= meta.max - 0.001) return const SizedBox.shrink();
                  final ts = minTime!.add(Duration(minutes: (value * 60).round()));
                  final label = xSpanHours > 36 ? Fmt.dayMonth(ts) : Fmt.time(ts);
                  return Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Text(label, style: labelStyle),
                  );
                },
              ),
            ),
          ),
          lineBarsData: bars,
        ),
      ),
    );

    if (!showLegend || cleaned.length < 2) {
      if (unit == null) return chart;
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(unit!, style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
          const SizedBox(height: 4),
          chart,
        ],
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: 12,
          runSpacing: 4,
          children: [for (final s in cleaned) _LegendDot(color: s.color, label: s.label, dashed: s.dashed)],
        ),
        if (unit != null) ...[
          const SizedBox(height: 4),
          Text(unit!, style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
        ],
        const SizedBox(height: 6),
        chart,
      ],
    );
  }
}

class _LegendDot extends StatelessWidget {
  final Color color;
  final String label;
  final bool dashed;
  const _LegendDot({required this.color, required this.label, this.dashed = false});

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          width: 14,
          height: 3,
          decoration: BoxDecoration(
            color: dashed ? color.withValues(alpha: 0.6) : color,
            borderRadius: BorderRadius.circular(2),
          ),
        ),
        const SizedBox(width: 5),
        Text(
          label,
          style: Theme.of(context).textTheme.labelSmall?.copyWith(
                fontWeight: FontWeight.w700,
                color: Theme.of(context).colorScheme.onSurfaceVariant,
              ),
        ),
      ],
    );
  }
}

class BarDatum {
  final String label;
  final double value;
  final Color? color;
  const BarDatum(this.label, this.value, {this.color});
}

/// Vertical bar chart (fl_chart) for small category series (months, dams, ...).
class SimpleBarChart extends StatelessWidget {
  final List<BarDatum> items;
  final double height;
  final Color color;
  final double? maxY;
  final String? unit;

  const SimpleBarChart({
    super.key,
    required this.items,
    this.height = 200,
    this.color = const Color(0xFF0F766E),
    this.maxY,
    this.unit,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (items.isEmpty) return const SizedBox(height: 60, child: Center(child: Text('Veri yok')));
    final dataMax = items.map((e) => e.value).fold<double>(0, math.max);
    final top = maxY ?? (dataMax <= 0 ? 1.0 : dataMax * 1.12);
    final yInterval = _niceInterval(top);
    final labelStyle = theme.textTheme.labelSmall?.copyWith(
      color: theme.colorScheme.onSurfaceVariant,
      fontSize: 10,
      fontWeight: FontWeight.w600,
    );
    final gridColor = theme.colorScheme.outlineVariant.withValues(alpha: 0.35);
    final labelStep = items.length > 14 ? (items.length / 8).ceil() : (items.length > 8 ? 2 : 1);

    return SizedBox(
      height: height,
      child: BarChart(
        BarChartData(
          maxY: top,
          alignment: BarChartAlignment.spaceAround,
          gridData: FlGridData(
            show: true,
            drawVerticalLine: false,
            horizontalInterval: yInterval,
            getDrawingHorizontalLine: (value) => FlLine(color: gridColor, strokeWidth: 1),
          ),
          borderData: FlBorderData(show: false),
          titlesData: FlTitlesData(
            topTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            rightTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            leftTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 38,
                interval: yInterval,
                getTitlesWidget: (value, meta) {
                  if (value == meta.max) return const SizedBox.shrink();
                  return Padding(
                    padding: const EdgeInsets.only(right: 5),
                    child: Text(_axisNumber(value), style: labelStyle, textAlign: TextAlign.right),
                  );
                },
              ),
            ),
            bottomTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 24,
                getTitlesWidget: (value, meta) {
                  final index = value.toInt();
                  if (index < 0 || index >= items.length || index % labelStep != 0) return const SizedBox.shrink();
                  final label = items[index].label;
                  return Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Text(label.length > 6 ? label.substring(0, 6) : label, style: labelStyle),
                  );
                },
              ),
            ),
          ),
          barGroups: [
            for (var i = 0; i < items.length; i++)
              BarChartGroupData(
                x: i,
                barRods: [
                  BarChartRodData(
                    toY: items[i].value.isFinite ? items[i].value : 0,
                    color: items[i].color ?? color,
                    width: items.length > 16 ? 7 : (items.length > 8 ? 12 : 18),
                    borderRadius: const BorderRadius.vertical(top: Radius.circular(4)),
                  ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}

/// Horizontal stacked bar for generation mix shares + legend list.
class MixBreakdownBar extends StatelessWidget {
  final List<MixItem> items;
  final double height;

  const MixBreakdownBar({super.key, required this.items, this.height = 18});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final visible = items.where((e) => (e.sharePct ?? 0) > 0.05 && (e.generationMw ?? 0) > 0).toList()
      ..sort((a, b) => (b.sharePct ?? 0).compareTo(a.sharePct ?? 0));
    final totalShare = visible.fold<double>(0, (sum, e) => sum + (e.sharePct ?? 0));
    if (visible.isEmpty) {
      return Text('Üretim verisi yok', style: theme.textTheme.bodySmall);
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        ClipRRect(
          borderRadius: BorderRadius.circular(height),
          child: SizedBox(
            height: height,
            child: Row(
              children: [
                for (final item in visible)
                  Expanded(
                    flex: math.max(1, ((item.sharePct ?? 0) / (totalShare == 0 ? 1 : totalShare) * 1000).round()),
                    child: Container(color: fuelStyle(item.sourceType).color),
                  ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Column(
          children: [
            for (final item in visible)
              Padding(
                padding: const EdgeInsets.only(bottom: 7),
                child: Row(
                  children: [
                    Container(
                      width: 10,
                      height: 10,
                      decoration: BoxDecoration(color: fuelStyle(item.sourceType).color, borderRadius: BorderRadius.circular(3)),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        fuelStyle(item.sourceType).label,
                        style: theme.textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w600),
                      ),
                    ),
                    Text(
                      Fmt.mw(item.generationMw, decimals: 0),
                      style: theme.textTheme.bodySmall?.copyWith(
                        fontWeight: FontWeight.w800,
                        color: theme.colorScheme.onSurface,
                      ),
                    ),
                    SizedBox(
                      width: 58,
                      child: Text(
                        Fmt.pct(item.sharePct, decimals: 1),
                        textAlign: TextAlign.right,
                        style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
                      ),
                    ),
                  ],
                ),
              ),
          ],
        ),
      ],
    );
  }
}
