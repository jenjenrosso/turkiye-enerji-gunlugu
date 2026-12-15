import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/format.dart';
import '../data/local_store.dart';
import '../data/models.dart';
import '../data/repository.dart';
import '../services/ads_service.dart';
import '../services/auth_service.dart';
import '../services/push_service.dart';

final repositoryProvider = Provider<Repository>((ref) => throw UnimplementedError('Repository override missing'));
final authServiceProvider = Provider<AuthService>((ref) => throw UnimplementedError('AuthService override missing'));
final adsServiceProvider = Provider<AdsService>((ref) => AdsService());

final demoIndexProvider = FutureProvider<DemoIndex>((ref) => ref.watch(repositoryProvider).demoIndex());
final dashboardProvider = FutureProvider<DashboardData>((ref) => ref.watch(repositoryProvider).dashboard());
final marketPricesProvider = FutureProvider<MarketPricesData>((ref) => ref.watch(repositoryProvider).marketPrices());
final weatherProvincesProvider =
    FutureProvider<WeatherProvincesData>((ref) => ref.watch(repositoryProvider).weatherProvinces());
final legalProvider = FutureProvider<LegalData>((ref) => ref.watch(repositoryProvider).legal());
final gasSummaryProvider = FutureProvider<GasSummary>((ref) => ref.watch(repositoryProvider).gasSummary());
final damsSummaryProvider = FutureProvider<DamsSummary>((ref) => ref.watch(repositoryProvider).damsSummary());
final tariffsProvider = FutureProvider<TariffsData>((ref) => ref.watch(repositoryProvider).tariffs());
final europeProvider = FutureProvider<EuropeData>((ref) => ref.watch(repositoryProvider).europeComparison());
final ritmProvider = FutureProvider.family<RitmData, String>(
  (ref, range) => ref.watch(repositoryProvider).ritm(range: range),
);

final plantDetailProvider = FutureProvider.family<PlantDetail, ({int id, String range})>(
  (ref, args) => ref.watch(repositoryProvider).plantDetail(args.id, range: args.range),
);

final locationWeatherProvider = FutureProvider.family<LocationWeatherData, ({String type, int id})>(
  (ref, args) => ref.watch(repositoryProvider).locationWeather(args.type, args.id),
);

final solarYieldProvider = FutureProvider.family<SolarYieldData, ({String type, int id})>(
  (ref, args) => ref.watch(repositoryProvider).solarYield(args.type, args.id),
);

// ---------------------------------------------------------------------------
// User state: auth + favorites + alerts
// ---------------------------------------------------------------------------
class UserState {
  final bool initialized;
  final bool busy;
  final bool signedIn;
  final bool firebaseAvailable;
  final bool remoteActive;
  final bool pushEnabled;
  final String? uid;
  final String? email;
  final String? displayName;
  final String? error;
  final String? notice;
  final List<FavoriteItem> favorites;
  final List<AlertItem> alerts;

  const UserState({
    this.initialized = false,
    this.busy = false,
    this.signedIn = false,
    this.firebaseAvailable = false,
    this.remoteActive = false,
    this.pushEnabled = false,
    this.uid,
    this.email,
    this.displayName,
    this.error,
    this.notice,
    this.favorites = const [],
    this.alerts = const [],
  });

  bool isFavorite(String entityType, int entityId) =>
      favorites.any((f) => f.entityType == entityType && f.entityId == entityId);

  UserState copyWith({
    bool? initialized,
    bool? busy,
    bool? signedIn,
    bool? firebaseAvailable,
    bool? remoteActive,
    bool? pushEnabled,
    String? uid,
    String? email,
    String? displayName,
    String? error,
    String? notice,
    bool clearError = false,
    bool clearNotice = false,
    bool clearProfile = false,
    List<FavoriteItem>? favorites,
    List<AlertItem>? alerts,
  }) {
    return UserState(
      initialized: initialized ?? this.initialized,
      busy: busy ?? this.busy,
      signedIn: signedIn ?? this.signedIn,
      firebaseAvailable: firebaseAvailable ?? this.firebaseAvailable,
      remoteActive: remoteActive ?? this.remoteActive,
      pushEnabled: pushEnabled ?? this.pushEnabled,
      uid: clearProfile ? null : (uid ?? this.uid),
      email: clearProfile ? null : (email ?? this.email),
      displayName: clearProfile ? null : (displayName ?? this.displayName),
      error: clearError ? null : (error ?? this.error),
      notice: clearNotice ? null : (notice ?? this.notice),
      favorites: favorites ?? this.favorites,
      alerts: alerts ?? this.alerts,
    );
  }
}

class UserController extends Notifier<UserState> {
  StreamSubscription<void>? _authSub;
  bool _listenersAttached = false;

  @override
  UserState build() {
    ref.onDispose(() {
      _authSub?.cancel();
    });
    Future.microtask(_bootstrap);
    final auth = ref.read(authServiceProvider);
    return UserState(firebaseAvailable: auth.firebaseReady);
  }

  Repository get _repo => ref.read(repositoryProvider);
  AuthService get _auth => ref.read(authServiceProvider);
  LocalStore get _local => _repo.local;

  Future<void> _bootstrap() async {
    final favorites = _local.loadFavorites();
    final alerts = _local.loadAlerts();
    final auth = _auth;
    state = state.copyWith(
      initialized: true,
      firebaseAvailable: auth.firebaseReady,
      pushEnabled: _local.pushEnabled,
      favorites: favorites,
      alerts: alerts,
    );
    if (!_listenersAttached) {
      _listenersAttached = true;
      final changes = auth.authChanges;
      if (changes != null) {
        _authSub = changes.listen((_) {
          if (_auth.signedIn) {
            _onSignedIn();
          } else {
            _applySignedOut();
          }
        });
      }
    }
    if (auth.signedIn) {
      await _onSignedIn();
    }
  }

  Future<void> _applySignedOut() async {
    state = state.copyWith(
      signedIn: false,
      remoteActive: false,
      clearProfile: true,
      busy: false,
      favorites: _local.loadFavorites(),
      alerts: _local.loadAlerts(),
    );
  }

  Future<void> _onSignedIn() async {
    final auth = _auth;
    if (!auth.signedIn) return;
    state = state.copyWith(
      busy: true,
      signedIn: true,
      clearError: true,
      uid: auth.uid,
      email: auth.email,
      displayName: auth.displayName,
    );
    var remoteActive = false;
    String? notice;
    if (_repo.liveConfigured) {
      try {
        await _repo.syncUser(fcmToken: _local.fcmToken, displayName: auth.displayName);
        final favorites = await _repo.remoteFavorites();
        final alerts = await _repo.remoteAlerts();
        remoteActive = true;
        state = state.copyWith(
          busy: false,
          remoteActive: true,
          favorites: favorites,
          alerts: alerts,
          notice: 'Google hesabı bağlandı. Favoriler ve alarmlar buluta senkronize ediliyor.',
        );
        return;
      } catch (error) {
        remoteActive = false;
        notice = 'Sunucuya bağlanılamadı; favoriler ve alarmlar bu cihazda saklanıyor.';
      }
    } else {
      notice = 'Çevrimdışı/demo mod: favoriler ve alarmlar bu cihazda saklanıyor.';
    }
    state = state.copyWith(
      busy: false,
      remoteActive: remoteActive,
      notice: notice,
      favorites: _local.loadFavorites(),
      alerts: _local.loadAlerts(),
    );
  }

  void clearMessages() {
    if (state.error != null || state.notice != null) {
      state = state.copyWith(clearError: true, clearNotice: true);
    }
  }

  Future<void> signInWithGoogle() async {
    if (state.busy) return;
    state = state.copyWith(busy: true, clearError: true, clearNotice: true);
    final result = await _auth.signInWithGoogle();
    if (!result.success) {
      state = state.copyWith(busy: false, error: result.message ?? 'Giriş yapılamadı.');
      return;
    }
    await _onSignedIn();
  }

  Future<void> signOut() async {
    state = state.copyWith(busy: true, clearError: true, clearNotice: true);
    await _auth.signOut();
    state = state.copyWith(
      busy: false,
      signedIn: false,
      remoteActive: false,
      clearProfile: true,
      favorites: _local.loadFavorites(),
      alerts: _local.loadAlerts(),
      notice: 'Çıkış yapıldı. Favoriler ve alarmlar cihazda kalmaya devam eder.',
    );
  }

  // -------------------------------------------------------------------------
  // Favorites
  // -------------------------------------------------------------------------
  Future<bool> toggleFavorite(String entityType, int entityId, {String? name, String? detail}) async {
    final existingIndex = state.favorites.indexWhere((f) => f.entityType == entityType && f.entityId == entityId);
    if (existingIndex >= 0) {
      final updated = [...state.favorites]..removeAt(existingIndex);
      state = state.copyWith(favorites: updated, clearError: true, clearNotice: true);
      if (state.remoteActive) {
        try {
          await _repo.remoteRemoveFavorite(entityType, entityId);
        } catch (error) {
          state = state.copyWith(error: error.toString(), favorites: state.favorites);
          return false;
        }
      } else {
        await _local.saveFavorites(updated);
      }
      return false;
    }

    FavoriteItem created;
    try {
      if (state.remoteActive) {
        created = await _repo.remoteAddFavorite(entityType, entityId);
      } else {
        final resolved = await _repo.resolveFavorite(entityType, entityId);
        created = FavoriteItem(
          entityType: entityType,
          entityId: entityId,
          name: name ?? resolved.name,
          detail: detail ?? resolved.detail,
        );
      }
    } catch (error) {
      state = state.copyWith(error: error is ApiException ? error.message : 'Favori eklenemedi: $error');
      return false;
    }
    final updated = [...state.favorites, created];
    state = state.copyWith(favorites: updated, clearError: true, clearNotice: true);
    if (!state.remoteActive) await _local.saveFavorites(updated);
    return true;
  }

  Future<void> removeFavorite(FavoriteItem item) async {
    final updated = state.favorites
        .where((f) => !(f.entityType == item.entityType && f.entityId == item.entityId))
        .toList();
    state = state.copyWith(favorites: updated, clearError: true, clearNotice: true);
    if (state.remoteActive) {
      try {
        await _repo.remoteRemoveFavorite(item.entityType, item.entityId);
      } catch (error) {
        state = state.copyWith(error: error is ApiException ? error.message : 'Favori kaldırılamadı.');
      }
    } else {
      await _local.saveFavorites(updated);
    }
  }

  // -------------------------------------------------------------------------
  // Alerts
  // -------------------------------------------------------------------------
  String _formatThreshold(double? value) {
    if (value == null) return '—';
    if (value == value.roundToDouble()) return value.toStringAsFixed(0);
    return value.toStringAsFixed(1).replaceAll('.', ',');
  }

  String localAlertLabel({
    required String alertType,
    String? targetName,
    double? thresholdValue,
    String? operator,
  }) {
    switch (alertType) {
      case 'ptf_tomorrow_published':
        return 'Yarınki PTF açıklandığında bildir';
      case 'ptf_threshold':
        return 'PTF ${operatorSymbol(operator)} ${_formatThreshold(thresholdValue)} TL/MWh olduğunda';
      case 'smf_threshold':
        return 'SMF ${operatorSymbol(operator)} ${_formatThreshold(thresholdValue)} TL/MWh olduğunda';
      case 'plant_pms_outage':
        return 'Santral PMS arıza/bakım bildirimi (${targetName ?? 'santral'})';
      case 'wind_threshold':
        return '100m rüzgar ${operatorSymbol(operator ?? 'gte')} ${_formatThreshold(thresholdValue)} m/s olduğunda (${targetName ?? 'konum'})';
      default:
        return alertType;
    }
  }

  Future<bool> addAlert({
    required String alertType,
    int? targetId,
    String? targetType,
    double? thresholdValue,
    String? operator,
    String? targetName,
  }) async {
    if (state.remoteActive) {
      try {
        final payload = <String, dynamic>{
          'alert_type': alertType,
          'target_id': ?targetId,
          'target_type': ?targetType,
          'threshold_value': ?thresholdValue,
          'operator': ?operator,
          'is_enabled': true,
        };
        final created = await _repo.remoteCreateAlert(payload);
        state = state.copyWith(alerts: [...state.alerts, created], clearError: true, clearNotice: true);
        return true;
      } catch (error) {
        state = state.copyWith(error: error is ApiException ? error.message : 'Alarm eklenemedi: $error');
        return false;
      }
    }
    final nextId = state.alerts.fold<int>(0, (max, a) => a.id > max ? a.id : max) + 1;
    final created = AlertItem(
      id: nextId,
      alertType: alertType,
      targetId: targetId,
      targetType: targetType,
      thresholdValue: thresholdValue,
      operator: operator,
      isEnabled: true,
      label: localAlertLabel(
        alertType: alertType,
        targetName: targetName,
        thresholdValue: thresholdValue,
        operator: operator,
      ),
    );
    final updated = [...state.alerts, created];
    state = state.copyWith(alerts: updated, clearError: true, clearNotice: true);
    await _local.saveAlerts(updated);
    return true;
  }

  Future<void> toggleAlert(AlertItem alert, bool enabled) async {
    if (state.remoteActive) {
      try {
        final updated = await _repo.remoteUpdateAlert(alert.id, {'is_enabled': enabled});
        state = state.copyWith(
          alerts: state.alerts.map((a) => a.id == alert.id ? updated : a).toList(),
          clearError: true,
        );
      } catch (error) {
        state = state.copyWith(error: error is ApiException ? error.message : 'Alarm güncellenemedi.');
      }
      return;
    }
    final updated = state.alerts.map((a) => a.id == alert.id ? a.copyWith(isEnabled: enabled) : a).toList();
    state = state.copyWith(alerts: updated);
    await _local.saveAlerts(updated);
  }

  Future<void> deleteAlert(int id) async {
    if (state.remoteActive) {
      try {
        await _repo.remoteDeleteAlert(id);
      } catch (error) {
        state = state.copyWith(error: error is ApiException ? error.message : 'Alarm silinemedi.');
        return;
      }
    }
    final updated = state.alerts.where((a) => a.id != id).toList();
    state = state.copyWith(alerts: updated, clearError: true);
    if (!state.remoteActive) await _local.saveAlerts(updated);
  }

  // -------------------------------------------------------------------------
  // Push notifications
  // -------------------------------------------------------------------------
  Future<void> enablePush() async {
    if (state.busy) return;
    state = state.copyWith(busy: true, clearError: true, clearNotice: true);
    final result = await PushService().requestPermissionAndToken();
    if (!result.success) {
      state = state.copyWith(busy: false, error: result.message);
      return;
    }
    await _local.setFcmToken(result.token);
    await _local.setPushEnabled(true);
    if (state.remoteActive) {
      try {
        await _repo.syncUser(fcmToken: result.token, displayName: _auth.displayName);
      } catch (_) {
        // Token refresh will retry on next app start.
      }
    }
    state = state.copyWith(busy: false, pushEnabled: true, notice: result.message);
  }
}

final userProvider = NotifierProvider<UserController, UserState>(UserController.new);
