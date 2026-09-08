import 'services/notification_service.dart';
import 'package:flutter/material.dart';
import 'navigation.dart';
import 'screens/pairing_screen.dart';
import 'services/auth_service.dart';

void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await NotificationService().initNotification();
  final authService = AuthService();
  final paired = await authService.isPaired();

  runApp(UltronCompanionApp(initialRoute: paired ? '/nav' : '/pairing'));
}

class UltronCompanionApp extends StatelessWidget {
  final String initialRoute;
  const UltronCompanionApp({Key? key, required this.initialRoute}) : super(key: key);

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'NEXUS',
      debugShowCheckedModeBanner: false,
      theme: ThemeData.dark().copyWith(
        primaryColor: const Color(0xFF00FFD2),
        scaffoldBackgroundColor: const Color(0xFF0F0C1B),
        appBarTheme: const AppBarTheme(
          backgroundColor: Color(0xFF1B182E),
          foregroundColor: Colors.white,
          elevation: 0,
        ),
        colorScheme: const ColorScheme.dark(
          primary: Color(0xFF00FFD2),
          secondary: Color(0xFF00FFD2),
          background: Color(0xFF0F0C1B),
          surface: Color(0xFF1B182E),
        ),
      ),
      initialRoute: initialRoute,
      routes: {
        '/pairing': (context) => const PairingScreen(),
        '/nav': (context) => const MainNavigationLayout(),
      },
    );
  }
}
