/// Compile-time configuration (override with `--dart-define=KEY=value`).
class AppConfig {
  AppConfig._();

  static const String appName = 'Enerji Radar TR';
  static const String appVersion = '1.0.0';

  /// Backend REST API base URL, e.g. `https://api.example.com`.
  /// Empty (default) → the app runs fully offline on bundled demo assets.
  static const String apiBaseUrl = String.fromEnvironment('API_BASE_URL', defaultValue: '');

  /// When true, bundled demo assets are always used even if [apiBaseUrl] is set.
  static const bool forceDemo = bool.fromEnvironment('FORCE_DEMO', defaultValue: false);

  /// AdMob banner toggle. Must stay `false` while the backend uses the
  /// `open_meteo_free` weather provider (licence rule: ads + open_meteo_free forbidden).
  static const bool adsEnabled = bool.fromEnvironment('ADS_ENABLED', defaultValue: false);

  /// AdMob banner unit ID (defaults to Google's official Android test banner unit).
  static const String admobBannerUnitId = String.fromEnvironment(
    'ADMOB_BANNER_UNIT_ID',
    defaultValue: 'ca-app-pub-3940256099942544/6300978111',
  );

  /// Google OAuth Web client ID for Google Sign-In (optional; requires google-services.json).
  static const String googleServerClientId = String.fromEnvironment(
    'GOOGLE_SERVER_CLIENT_ID',
    defaultValue: '',
  );

  static const String githubUrl = 'https://github.com/jenjenrosso/turkiye-enerji-gunlugu';
  static const String privacyPolicyUrl =
      'https://jenjenrosso.github.io/turkiye-enerji-gunlugu/privacy.html';
  static const String playStoreUrl =
      'https://play.google.com/store/apps/details?id=tr.enerjiradar.enerji_radar';
}
