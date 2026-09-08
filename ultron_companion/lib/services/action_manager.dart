import 'package:flutter/services.dart';

class ActionManager {
  static const MethodChannel _channel = MethodChannel('com.nexus.app/actions');

  static Future<bool> executeAction(String type, String target, {Map<String, dynamic>? parameters}) async {
    try {
      final bool result = await _channel.invokeMethod('executeAction', {
        'type': type,
        'target': target,
        'parameters': parameters ?? {},
      });
      print("[ActionManager] Executed action '$type' -> '$target', params: $parameters, result: $result");
      return result;
    } catch (e) {
      print("[ActionManager Error]: $e");
      return false;
    }
  }
}
