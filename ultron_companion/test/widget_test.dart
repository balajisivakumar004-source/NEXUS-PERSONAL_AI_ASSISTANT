import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:ultron_companion/screens/pairing_screen.dart';

void main() {
  testWidgets('PairingScreen renders dual-port and Root CA onboarding fields',
      (WidgetTester tester) async {
    SharedPreferences.setMockInitialValues({});

    await tester.pumpWidget(
      const MaterialApp(
        home: PairingScreen(),
      ),
    );

    expect(find.text('PC IP Address or Hostname'), findsOneWidget);
    expect(find.text('PC API Port'), findsOneWidget);
    expect(find.text('PC Bridge Port'), findsOneWidget);
    expect(find.text('Pairing Code'), findsOneWidget);
    expect(find.text('NEXUS Root CA (PEM)'), findsOneWidget);
    expect(find.text('Expected CA SHA-256 Fingerprint (64 hex)'), findsOneWidget);
    expect(find.text('Verify & Pair Device'), findsOneWidget);
  });

  testWidgets('PairingScreen rejects empty pairing submission fail-closed',
      (WidgetTester tester) async {
    SharedPreferences.setMockInitialValues({});

    await tester.pumpWidget(
      const MaterialApp(
        home: PairingScreen(),
      ),
    );

    await tester.ensureVisible(find.text('Verify & Pair Device'));
    await tester.tap(find.text('Verify & Pair Device'));
    await tester.pump();

    expect(
      find.textContaining('Please fill in host IP'),
      findsOneWidget,
    );
  });
}
