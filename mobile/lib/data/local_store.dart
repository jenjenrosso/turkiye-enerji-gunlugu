import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

import 'models.dart';

/// Device-local persistence for favorites, alerts and demo user preferences.
/// Used when offline / in demo mode, and as the anonymous experience.
class LocalStore {
  static const _favoritesKey = 'er_local_favorites_v1';
  static const _alertsKey = 'er_local_alerts_v1';
  static const _prefsKey = 'er_prefs_v1';

  final SharedPreferences _prefs;

  LocalStore(this._prefs);

  static Future<LocalStore> create() async => LocalStore(await SharedPreferences.getInstance());

  List<FavoriteItem> loadFavorites() {
    final raw = _prefs.getString(_favoritesKey);
    if (raw == null || raw.isEmpty) return [];
    try {
      final decoded = jsonDecode(raw);
      if (decoded is! List) return [];
      return decoded
          .whereType<Map>()
          .map((e) => FavoriteItem.fromJson(Map<String, dynamic>.from(e)))
          .toList();
    } catch (_) {
      return [];
    }
  }

  Future<void> saveFavorites(List<FavoriteItem> items) async {
    await _prefs.setString(_favoritesKey, jsonEncode(items.map((e) => e.toJson()).toList()));
  }

  List<AlertItem> loadAlerts() {
    final raw = _prefs.getString(_alertsKey);
    if (raw == null || raw.isEmpty) return [];
    try {
      final decoded = jsonDecode(raw);
      if (decoded is! List) return [];
      return decoded
          .whereType<Map>()
          .map((e) => AlertItem.fromJson(Map<String, dynamic>.from(e)))
          .toList();
    } catch (_) {
      return [];
    }
  }

  Future<void> saveAlerts(List<AlertItem> items) async {
    await _prefs.setString(_alertsKey, jsonEncode(items.map((e) => e.toJson()).toList()));
  }

  bool get pushEnabled => _prefs.getBool('${_prefsKey}_push') ?? false;

  Future<void> setPushEnabled(bool value) async {
    await _prefs.setBool('${_prefsKey}_push', value);
  }

  String? get fcmToken => _prefs.getString('${_prefsKey}_fcm_token');

  Future<void> setFcmToken(String? token) async {
    if (token == null) {
      await _prefs.remove('${_prefsKey}_fcm_token');
    } else {
      await _prefs.setString('${_prefsKey}_fcm_token', token);
    }
  }
}
