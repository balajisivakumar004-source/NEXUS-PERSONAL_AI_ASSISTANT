import 'package:shared_preferences/shared_preferences.dart';
import 'tavily_search_service.dart';
import 'auth_service.dart';

class SystemHealthStatus {
  final bool geminiOk;
  final bool tavilyOk;
  final bool phoneConnected;
  final bool pcConnected;
  final String maskedGeminiKey;
  final String maskedTavilyKey;
  final String pairedPcIp;

  SystemHealthStatus({
    required this.geminiOk,
    required this.tavilyOk,
    required this.phoneConnected,
    required this.pcConnected,
    required this.maskedGeminiKey,
    required this.maskedTavilyKey,
    required this.pairedPcIp,
  });

  Map<String, dynamic> toJson() => {
        'geminiOk': geminiOk,
        'tavilyOk': tavilyOk,
        'phoneConnected': phoneConnected,
        'pcConnected': pcConnected,
        'maskedGeminiKey': maskedGeminiKey,
        'maskedTavilyKey': maskedTavilyKey,
        'pairedPcIp': pairedPcIp,
      };
}

class SystemHealthService {
  /// Safely masks sensitive API keys for display & logs
  static String maskKey(String key) {
    final trimmed = key.trim();
    if (trimmed.isEmpty) return 'Not configured';
    if (trimmed.length <= 8) return '••••••••';
    return '••••••••${trimmed.substring(trimmed.length - 4)}';
  }

  /// System-wide health check mechanism for all 5 NEXUS subsystems
  static Future<SystemHealthStatus> checkHealth() async {
    final prefs = await SharedPreferences.getInstance();
    final auth = AuthService();

    final geminiKey = prefs.getString('gemini_api_key') ?? '';
    final tavilyKey = await TavilySearchService.getApiKey();
    final pcIp = await auth.getPairedIp() ?? '';

    final bool geminiConfigured = geminiKey.isNotEmpty;
    final bool tavilyConfigured = tavilyKey.isNotEmpty && tavilyKey != 'YOUR_TAVILY_API_KEY';
    final bool pcPaired = pcIp.isNotEmpty && pcIp != '-';

    return SystemHealthStatus(
      geminiOk: geminiConfigured,
      tavilyOk: tavilyConfigured,
      phoneConnected: true, // Native Android Companion host active
      pcConnected: pcPaired,
      maskedGeminiKey: maskKey(geminiKey),
      maskedTavilyKey: maskKey(tavilyKey),
      pairedPcIp: pcPaired ? pcIp : 'Not paired',
    );
  }
}
