import 'package:flutter/material.dart';

/// Turkish number/date formatting without locale-data initialisation.
class Fmt {
  Fmt._();

  static const List<String> _months = [
    'Oca',
    'Şub',
    'Mar',
    'Nis',
    'May',
    'Haz',
    'Tem',
    'Ağu',
    'Eyl',
    'Eki',
    'Kas',
    'Ara',
  ];

  static const List<String> _monthsLong = [
    'Ocak',
    'Şubat',
    'Mart',
    'Nisan',
    'Mayıs',
    'Haziran',
    'Temmuz',
    'Ağustos',
    'Eylül',
    'Ekim',
    'Kasım',
    'Aralık',
  ];

  static const Duration trtOffset = Duration(hours: 3);

  /// Convert a UTC timestamp to Turkey Time (UTC+3, fixed since 2016).
  static DateTime toTr(DateTime value) => value.toUtc().add(trtOffset);

  static String _group(String digits) {
    final buffer = StringBuffer();
    for (var i = 0; i < digits.length; i++) {
      if (i > 0 && (digits.length - i) % 3 == 0) buffer.write('.');
      buffer.write(digits[i]);
    }
    return buffer.toString();
  }

  /// 1234567.891 → "1.234.567,89"
  static String number(num? value, {int decimals = 2, String empty = '—'}) {
    if (value == null || value.isNaN || value.isInfinite) return empty;
    final negative = value < 0;
    final fixed = value.abs().toStringAsFixed(decimals);
    final parts = fixed.split('.');
    final grouped = _group(parts[0]);
    final result = parts.length > 1 ? '$grouped,${parts[1]}' : grouped;
    return negative ? '-$result' : result;
  }

  static String integer(num? value, {String empty = '—'}) => number(value, decimals: 0, empty: empty);

  static String money(num? value, {int decimals = 0}) =>
      value == null ? '—' : '${number(value, decimals: decimals)} ₺';

  static String mw(num? value, {int decimals = 0}) =>
      value == null ? '—' : '${number(value, decimals: decimals)} MW';

  static String mwh(num? value, {int decimals = 0}) =>
      value == null ? '—' : '${number(value, decimals: decimals)} MWh';

  static String pct(num? value, {int decimals = 1, String prefix = '%'}) =>
      value == null ? '—' : '$prefix${number(value, decimals: decimals)}';

  static String signed(num? value, {int decimals = 1, String suffix = ''}) {
    if (value == null) return '—';
    final sign = value > 0 ? '+' : '';
    return '$sign${number(value, decimals: decimals)}$suffix';
  }

  /// 2.345.678 → "2,35 milyon"; 1,2 milyar → "1,20 milyar"
  static String compact(num? value, {String suffix = ''}) {
    if (value == null) return '—';
    final abs = value.abs();
    if (abs >= 1e9) return '${number(value / 1e9, decimals: 2)} milyar$suffix';
    if (abs >= 1e6) return '${number(value / 1e6, decimals: 2)} milyon$suffix';
    if (abs >= 1e4) return '${number(value / 1e3, decimals: 1)} bin$suffix';
    return '${number(value, decimals: abs >= 100 ? 0 : 1)}$suffix';
  }

  static String time(DateTime? utc, {bool seconds = false}) {
    if (utc == null) return '—';
    final t = toTr(utc);
    final hh = t.hour.toString().padLeft(2, '0');
    final mm = t.minute.toString().padLeft(2, '0');
    return seconds ? '$hh:$mm:${t.second.toString().padLeft(2, '0')}' : '$hh:$mm';
  }

  /// "15 Ara"
  static String dayMonth(DateTime? utc) {
    if (utc == null) return '—';
    final t = toTr(utc);
    return '${t.day} ${_months[t.month - 1]}';
  }

  /// "15 Aralık 2026"
  static String dateLong(DateTime? utc) {
    if (utc == null) return '—';
    final t = toTr(utc);
    return '${t.day} ${_monthsLong[t.month - 1]} ${t.year}';
  }

  static String date(DateTime? utc) {
    if (utc == null) return '—';
    final t = toTr(utc);
    return '${t.day.toString().padLeft(2, '0')}.${t.month.toString().padLeft(2, '0')}.${t.year}';
  }

  /// "15 Ara 14:00"
  static String dayMonthTime(DateTime? utc) => '${dayMonth(utc)} ${time(utc)}';

  static String isoTryDate(DateTime? utc) {
    if (utc == null) return '';
    final t = toTr(utc);
    return '${t.year}-${t.month.toString().padLeft(2, '0')}-${t.day.toString().padLeft(2, '0')}';
  }

  static String parseIsoDate(String? value) => value ?? '—';

  /// "2026-12-16" → "16 Ara 2026"
  static String isoDateLong(String? iso) {
    final parsed = DateTime.tryParse(iso ?? '');
    if (parsed == null) return iso ?? '—';
    return '${parsed.day} ${_monthsLong[parsed.month - 1]} ${parsed.year}';
  }
}

class FuelStyle {
  final String label;
  final Color color;
  final IconData icon;
  const FuelStyle(this.label, this.color, this.icon);
}

const Map<String, FuelStyle> fuelStyles = {
  'wind': FuelStyle('Rüzgar', Color(0xFF0EA5A4), Icons.air),
  'solar': FuelStyle('Güneş', Color(0xFFF59E0B), Icons.wb_sunny_outlined),
  'hydro': FuelStyle('Hidrolik', Color(0xFF3B82F6), Icons.water_drop_outlined),
  'natural_gas': FuelStyle('Doğal Gaz', Color(0xFF8B5CF6), Icons.local_fire_department_outlined),
  'coal': FuelStyle('Kömür', Color(0xFF64748B), Icons.terrain_outlined),
  'geothermal': FuelStyle('Jeotermal', Color(0xFFEF4444), Icons.whatshot_outlined),
  'biomass': FuelStyle('Biyokütle', Color(0xFF84CC16), Icons.eco_outlined),
  'oil': FuelStyle('Petrol', Color(0xFFA16207), Icons.oil_barrel_outlined),
  'other': FuelStyle('Diğer', Color(0xFF94A3B8), Icons.bolt),
};

FuelStyle fuelStyle(String? fuelType) =>
    fuelStyles[fuelType] ?? const FuelStyle('Diğer', Color(0xFF94A3B8), Icons.bolt);

const Map<String, String> windRegimeLabels = {
  'below_cut_in': 'Kesme Altı (<3 m/s)',
  'low_moderate': 'Düşük–Orta (3–6,9 m/s)',
  'high_productive': 'Yüksek Verimli (7–10,9 m/s)',
  'rated_peak': 'Nominal Bant (11–24,9 m/s)',
  'storm_cut_out': 'Fırtına / Kesme (≥25 m/s)',
};

const Map<String, Color> windRegimeColors = {
  'below_cut_in': Color(0xFF94A3B8),
  'low_moderate': Color(0xFF38BDF8),
  'high_productive': Color(0xFF22C55E),
  'rated_peak': Color(0xFFF59E0B),
  'storm_cut_out': Color(0xFFEF4444),
};

String windRegimeLabel(String? regime) =>
    windRegimeLabels[regime] ?? 'Bilinmiyor';

Color windRegimeColor(String? regime) =>
    windRegimeColors[regime] ?? const Color(0xFF94A3B8);

const Map<String, String> consumerGroupLabels = {
  'residential': 'Mesken',
  'commercial': 'Ticarethane',
  'industrial': 'Sanayi',
  'agricultural': 'Tarımsal Sulama',
  'lighting': 'Aydınlatma',
  'street_lighting': 'Sokak Aydınlatma',
  'public': 'Kamu / Belediye',
};

String consumerGroupLabel(String? group) =>
    consumerGroupLabels[group] ?? (group ?? 'Diğer');

const Map<String, String> consumerGroupIcons = {
  'residential': '🏠',
  'commercial': '🏪',
  'industrial': '🏭',
  'agricultural': '🌾',
  'lighting': '💡',
  'street_lighting': '🏮',
  'public': '🏛️',
};

String directionLabel(String? direction) {
  switch (direction) {
    case 'deficit':
      return 'Arz Açığı (Defisit)';
    case 'surplus':
      return 'Arz Fazlası (Sürplus)';
    case 'balanced':
      return 'Dengeli';
    default:
      return '—';
  }
}

String signalLabel(String? signal) {
  switch (signal) {
    case 'deficit_risk':
      return 'Arz Açığı Riski';
    case 'surplus_risk':
      return 'Arz Fazlası Riski';
    case 'balanced':
      return 'Dengeli Görünüm';
    default:
      return '—';
  }
}

Color signalColor(String? signal) {
  switch (signal) {
    case 'deficit_risk':
      return const Color(0xFFDC2626);
    case 'surplus_risk':
      return const Color(0xFF2563EB);
    default:
      return const Color(0xFF0F766E);
  }
}

String windDirectionLabel(num? degrees) {
  if (degrees == null) return '—';
  const names = ['K', 'KKD', 'KD', 'DKD', 'D', 'DGD', 'GD', 'GGD', 'G', 'GGB', 'GB', 'BGB', 'B', 'BKB', 'KB', 'KKB'];
  final index = (((degrees % 360) / 22.5).round()) % 16;
  return names[index];
}

String operatorSymbol(String? operator) {
  switch (operator) {
    case 'gt':
      return '>';
    case 'gte':
      return '≥';
    case 'lt':
      return '<';
    case 'lte':
      return '≤';
    default:
      return '≥';
  }
}
