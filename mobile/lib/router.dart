import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import 'features/dashboard/dashboard_screen.dart';
import 'features/macro/generation_screen.dart';
import 'features/macro/macro_screen.dart';
import 'features/plants/plant_detail_screen.dart';
import 'features/plants/plants_screen.dart';
import 'features/profile/legal_screen.dart';
import 'features/profile/profile_screen.dart';
import 'features/wind/location_detail_screen.dart';
import 'features/wind/wind_screen.dart';
import 'widgets/common.dart';

class AppShell extends StatelessWidget {
  final StatefulNavigationShell navigationShell;
  const AppShell({super.key, required this.navigationShell});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Row(
          children: [
            Container(
              width: 32,
              height: 32,
              decoration: BoxDecoration(
                gradient: const LinearGradient(
                  colors: [Color(0xFF0F766E), Color(0xFF0EA5A4)],
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                ),
                borderRadius: BorderRadius.circular(10),
              ),
              child: const Icon(Icons.bolt_rounded, color: Colors.white, size: 21),
            ),
            const SizedBox(width: 9),
            const Flexible(
              child: Text('Enerji Radar TR', overflow: TextOverflow.ellipsis),
            ),
          ],
        ),
        actions: const [
          DataModeChip(),
          SizedBox(width: 14),
        ],
      ),
      body: navigationShell,
      bottomNavigationBar: NavigationBar(
        selectedIndex: navigationShell.currentIndex,
        onDestinationSelected: (index) => navigationShell.goBranch(
          index,
          initialLocation: index == navigationShell.currentIndex,
        ),
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.dashboard_outlined),
            selectedIcon: Icon(Icons.dashboard_rounded),
            label: 'Panel',
          ),
          NavigationDestination(
            icon: Icon(Icons.factory_outlined),
            selectedIcon: Icon(Icons.factory_rounded),
            label: 'Santraller',
          ),
          NavigationDestination(
            icon: Icon(Icons.air_rounded),
            selectedIcon: Icon(Icons.explore_rounded),
            label: 'Rüzgar',
          ),
          NavigationDestination(
            icon: Icon(Icons.public_outlined),
            selectedIcon: Icon(Icons.public_rounded),
            label: 'Makro',
          ),
          NavigationDestination(
            icon: Icon(Icons.person_outline_rounded),
            selectedIcon: Icon(Icons.person_rounded),
            label: 'Profil',
          ),
        ],
      ),
    );
  }
}

GoRouter createRouter() {
  return GoRouter(
    initialLocation: '/',
    routes: [
      StatefulShellRoute.indexedStack(
        builder: (context, state, navigationShell) => AppShell(navigationShell: navigationShell),
        branches: [
          StatefulShellBranch(
            routes: [
              GoRoute(path: '/', builder: (context, state) => const DashboardScreen()),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(path: '/plants', builder: (context, state) => const PlantsScreen()),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(path: '/wind', builder: (context, state) => const WindScreen()),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(path: '/macro', builder: (context, state) => const MacroScreen()),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(path: '/profile', builder: (context, state) => const ProfileScreen()),
            ],
          ),
        ],
      ),
      GoRoute(
        path: '/plants/:id',
        builder: (context, state) {
          final id = int.tryParse(state.pathParameters['id'] ?? '');
          if (id == null) {
            return const _RouteErrorScaffold(message: 'Geçersiz santral kimliği.');
          }
          return PlantDetailScreen(plantId: id);
        },
      ),
      GoRoute(
        path: '/weather/:type/:id',
        builder: (context, state) {
          final type = state.pathParameters['type'] ?? '';
          final id = int.tryParse(state.pathParameters['id'] ?? '');
          if (id == null || (type != 'province' && type != 'district')) {
            return const _RouteErrorScaffold(message: 'Geçersiz konum.');
          }
          final name = state.extra is String ? state.extra as String : null;
          return LocationDetailScreen(locationType: type, locationId: id, initialName: name);
        },
      ),
      GoRoute(path: '/generation', builder: (context, state) => const GenerationScreen()),
      GoRoute(path: '/legal', builder: (context, state) => const LegalScreen()),
    ],
    errorBuilder: (context, state) => _RouteErrorScaffold(message: 'Sayfa bulunamadı: ${state.uri}'),
  );
}

class _RouteErrorScaffold extends StatelessWidget {
  final String message;
  const _RouteErrorScaffold({required this.message});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text(AppThemeTitle.appName)),
      body: ErrorStateView(
        message: message,
        onRetry: () => context.go('/'),
      ),
    );
  }
}

class AppThemeTitle {
  static const String appName = 'Enerji Radar TR';
}
