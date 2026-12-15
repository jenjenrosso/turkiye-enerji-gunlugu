import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'app.dart';
import 'data/local_store.dart';
import 'data/repository.dart';
import 'services/auth_service.dart';
import 'services/push_service.dart';
import 'state/providers.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final local = await LocalStore.create();
  final auth = AuthService();
  await auth.init();
  if (auth.firebaseReady) {
    registerFcmBackgroundHandler();
  }
  final repository = Repository(local: local, auth: auth);

  runApp(
    ProviderScope(
      overrides: [
        repositoryProvider.overrideWithValue(repository),
        authServiceProvider.overrideWithValue(auth),
      ],
      child: const EnerjiRadarApp(),
    ),
  );
}
