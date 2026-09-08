import 'package:flutter/material.dart';
import 'widgets/wave_background.dart';
import 'screens/home_screen.dart';

class MainNavigationLayout extends StatefulWidget {
  const MainNavigationLayout({Key? key}) : super(key: key);

  @override
  State<MainNavigationLayout> createState() => _MainNavigationLayoutState();
}

class _MainNavigationLayoutState extends State<MainNavigationLayout> {
  @override
  Widget build(BuildContext context) {
    return const Scaffold(
      backgroundColor: Color(0xFF090A10),
      body: WaveBackgroundWrapper(
        activeIndex: 0,
        child: HomeScreen(),
      ),
      // Bottom Navigation Bar REMOVED as requested!
    );
  }
}
