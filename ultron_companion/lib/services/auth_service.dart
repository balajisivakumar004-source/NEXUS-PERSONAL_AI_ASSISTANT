import 'package:shared_preferences/shared_preferences.dart';

class AuthService {
  static const String _keyIp = 'paired_ip';
  static const String _keyPort = 'paired_port';
  static const String _keyToken = 'auth_token';
  
  // Gmail User Auth Keys
  static const String _keyGmailEmail = 'gmail_email';
  static const String _keyGmailName = 'gmail_display_name';
  static const String _keyGmailPhoto = 'gmail_photo_url';
  static const String _keyGmailIsLoggedIn = 'gmail_is_logged_in';

  Future<bool> isPaired() async {
    final token = await getAuthToken();
    final ip = await getPairedIp();
    return token != null && token.isNotEmpty && ip != null && ip.isNotEmpty;
  }

  Future<String?> getPairedIp() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_keyIp) ?? '10.54.237.1';
  }

  Future<String> getPairedPort() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_keyPort) ?? '3000';
  }

  Future<String?> getAuthToken() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_keyToken) ?? 'def219ed-553c-4622-b671-d144f46241d5';
  }

  Future<void> savePairingData(String ip, String port, String token) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_keyIp, ip);
    await prefs.setString(_keyPort, port);
    await prefs.setString(_keyToken, token);
  }

  Future<void> clearPairingData() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_keyIp);
    await prefs.remove(_keyPort);
    await prefs.remove(_keyToken);
  }

  // --- Gmail Auth Methods ---
  Future<bool> isGmailLoggedIn() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getBool(_keyGmailIsLoggedIn) ?? false;
  }

  Future<String?> getGmailEmail() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_keyGmailEmail);
  }

  Future<String?> getGmailDisplayName() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_keyGmailName);
  }

  Future<String?> getGmailPhotoUrl() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_keyGmailPhoto);
  }

  Future<void> saveGmailUser(String email, String displayName, {String? photoUrl}) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_keyGmailEmail, email);
    await prefs.setString(_keyGmailName, displayName);
    if (photoUrl != null) {
      await prefs.setString(_keyGmailPhoto, photoUrl);
    }
    await prefs.setBool(_keyGmailIsLoggedIn, true);
  }

  Future<void> signOutGmail() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_keyGmailEmail);
    await prefs.remove(_keyGmailName);
    await prefs.remove(_keyGmailPhoto);
    await prefs.setBool(_keyGmailIsLoggedIn, false);
  }
}
