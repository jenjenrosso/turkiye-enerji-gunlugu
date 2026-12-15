import 'package:firebase_auth/firebase_auth.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/foundation.dart';
import 'package:google_sign_in/google_sign_in.dart';

import '../core/config.dart';

class AuthResult {
  final bool success;
  final String? message;
  const AuthResult({required this.success, this.message});
}

/// Optional Firebase Auth + Google Sign-In wrapper.
///
/// The app is fully functional anonymously and offline. When Firebase is not
/// configured (no `google-services.json` / `Firebase.initializeApp` fails),
/// [firebaseReady] stays false and all auth methods return a friendly message
/// instead of throwing.
class AuthService {
  bool _initialized = false;
  bool _firebaseReady = false;
  GoogleSignIn? _googleSignIn;
  User? _user;

  bool get firebaseReady => _firebaseReady;
  bool get signedIn => _firebaseReady && _user != null;
  String? get uid => _user?.uid;
  String? get email => _user?.email;
  String? get displayName => _user?.displayName;

  Future<void> init() async {
    if (_initialized) return;
    _initialized = true;
    if (AppConfig.forceDemo) return;
    try {
      await Firebase.initializeApp();
      _firebaseReady = true;
      _user = FirebaseAuth.instance.currentUser;
      try {
        final google = GoogleSignIn.instance;
        await google.initialize(
          serverClientId: AppConfig.googleServerClientId.isEmpty ? null : AppConfig.googleServerClientId,
        );
        _googleSignIn = google;
      } catch (error) {
        debugPrint('GoogleSignIn init skipped: $error');
      }
    } catch (error) {
      debugPrint('Firebase unavailable, running without sign-in: $error');
      _firebaseReady = false;
    }
  }

  Stream<void>? get authChanges {
    if (!_firebaseReady) return null;
    try {
      return FirebaseAuth.instance.authStateChanges().map((user) {
        _user = user;
      });
    } catch (_) {
      return null;
    }
  }

  Future<String?> getIdToken({bool forceRefresh = false}) async {
    if (!_firebaseReady) return null;
    final user = FirebaseAuth.instance.currentUser;
    if (user == null) return null;
    try {
      return await user.getIdToken(forceRefresh);
    } catch (_) {
      return null;
    }
  }

  Future<AuthResult> signInWithGoogle() async {
    if (!_firebaseReady) {
      return const AuthResult(
        success: false,
        message: 'Google ile giriş için Firebase yapılandırması gerekli (google-services.json). '
            'Uygulama anonim ve çevrimdışı modda çalışmaya devam eder.',
      );
    }
    try {
      final google = _googleSignIn;
      if (google == null) {
        return const AuthResult(
          success: false,
          message: 'Google Sign-In başlatılamadı. GOOGLE_SERVER_CLIENT_ID derleme değişkenini kontrol edin.',
        );
      }
      final account = await google.authenticate();
      final idToken = account.authentication.idToken;
      if (idToken == null) {
        return const AuthResult(success: false, message: 'Google kimlik doğrulama anahtarı alınamadı.');
      }
      final credential = GoogleAuthProvider.credential(idToken: idToken);
      final userCredential = await FirebaseAuth.instance.signInWithCredential(credential);
      _user = userCredential.user;
      return const AuthResult(success: true);
    } on GoogleSignInException catch (error) {
      if (error.code == GoogleSignInExceptionCode.canceled) {
        return const AuthResult(success: false, message: 'Giriş iptal edildi.');
      }
      return AuthResult(success: false, message: 'Google giriş hatası: ${error.description ?? error.code.name}');
    } catch (error) {
      return AuthResult(success: false, message: 'Giriş yapılamadı: $error');
    }
  }

  Future<void> signOut() async {
    try {
      if (_googleSignIn != null) {
        await _googleSignIn!.signOut();
      }
    } catch (_) {
      // ignore sign-out issues
    }
    try {
      if (_firebaseReady) {
        await FirebaseAuth.instance.signOut();
      }
    } catch (_) {
      // ignore
    }
    _user = null;
  }

  void dispose() {
    // AuthService holds no long-lived subscriptions; streams are consumed by UserController.
  }
}
