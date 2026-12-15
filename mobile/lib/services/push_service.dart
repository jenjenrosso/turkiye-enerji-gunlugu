import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';

/// Background FCM handler (top-level, VM entry point).
@pragma('vm:entry-point')
Future<void> firebaseMessagingBackgroundHandler(RemoteMessage message) async {
  try {
    if (Firebase.apps.isEmpty) {
      await Firebase.initializeApp();
    }
  } catch (error) {
    debugPrint('FCM background init skipped: $error');
  }
}

/// Register the background handler once Firebase is available.
void registerFcmBackgroundHandler() {
  try {
    FirebaseMessaging.onBackgroundMessage(firebaseMessagingBackgroundHandler);
  } catch (error) {
    debugPrint('FCM background handler registration skipped: $error');
  }
}

class PushResult {
  final bool success;
  final String? token;
  final String message;
  const PushResult({required this.success, this.token, required this.message});
}

/// Thin wrapper around Firebase Cloud Messaging with graceful fallback when
/// Firebase is not configured. Push delivery requires the backend alert
/// engine + FCM service account, so the demo build reports a clear message.
class PushService {
  Future<PushResult> requestPermissionAndToken() async {
    if (!_firebaseAvailable) {
      return const PushResult(
        success: false,
        message: 'Anlık bildirimler için Firebase yapılandırması gerekli (google-services.json). '
            'Alarm kurallarınız cihazda saklanmaya devam eder.',
      );
    }
    try {
      final messaging = FirebaseMessaging.instance;
      final settings = await messaging.requestPermission(alert: true, badge: true, sound: true);
      if (settings.authorizationStatus == AuthorizationStatus.denied) {
        return const PushResult(success: false, message: 'Bildirim izni reddedildi. Cihaz ayarlarından açabilirsiniz.');
      }
      final token = await messaging.getToken();
      if (token == null || token.isEmpty) {
        return const PushResult(success: false, message: 'FCM cihaz token\'ı alınamadı.');
      }
      return PushResult(success: true, token: token, message: 'Anlık bildirimler etkinleştirildi.');
    } catch (error) {
      return PushResult(success: false, message: 'Bildirimler etkinleştirilemedi: $error');
    }
  }

  bool get _firebaseAvailable {
    try {
      return Firebase.apps.isNotEmpty;
    } catch (_) {
      return false;
    }
  }
}
