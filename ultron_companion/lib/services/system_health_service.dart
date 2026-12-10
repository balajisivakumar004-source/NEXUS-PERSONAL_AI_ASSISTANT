import 'auth_service.dart';

class SystemHealthStatus {
  final bool apiTlsReady;
  final bool bridgeTlsReady;
  final bool phoneConnected;
  final bool pcConnected;
  final String pairedPcIp;
  final String apiPort;
  final String bridgePort;
  final String caFingerprint;

  SystemHealthStatus({
    required this.apiTlsReady,
    required this.bridgeTlsReady,
    required this.phoneConnected,
    required this.pcConnected,
    required this.pairedPcIp,
    required this.apiPort,
    required this.bridgePort,
    required this.caFingerprint,
  });

  Map<String, dynamic> toJson() => {
        'apiTlsReady': apiTlsReady,
        'bridgeTlsReady': bridgeTlsReady,
        'phoneConnected': phoneConnected,
        'pcConnected': pcConnected,
        'pairedPcIp': pairedPcIp,
        'apiPort': apiPort,
        'bridgePort': bridgePort,
        'caFingerprint': caFingerprint,
      };
}

class SystemHealthService {
  /// Reports distinct API (`api_port`) and Bridge (`bridge_port`) pairing and
  /// Root CA TLS trust state without any client-side provider key checks.
  static Future<SystemHealthStatus> checkHealth({
    AuthService? authService,
  }) async {
    final auth = authService ?? AuthService();

    final pcIp = await auth.getPairedIp() ?? '';
    final apiPort = await auth.getApiPort();
    final bridgePort = await auth.getBridgePort();
    final paired = await auth.isPaired();
    String? fingerprint;
    try {
      fingerprint = await auth.getTrustedCaFingerprint();
    } catch (_) {
      fingerprint = null;
    }

    final hasCa = fingerprint != null && fingerprint.isNotEmpty;
    final pcPaired = paired && pcIp.isNotEmpty && pcIp != '-';

    return SystemHealthStatus(
      apiTlsReady: pcPaired && hasCa,
      bridgeTlsReady: pcPaired && hasCa,
      phoneConnected: true,
      pcConnected: pcPaired,
      pairedPcIp: pcPaired ? pcIp : 'Not paired',
      apiPort: apiPort,
      bridgePort: bridgePort,
      caFingerprint: hasCa ? fingerprint : 'Not configured',
    );
  }
}
