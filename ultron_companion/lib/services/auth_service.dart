import 'dart:async';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'secure_http_client.dart';

class AuthService {
  static const String _keyIp = 'paired_ip';
  static const String _keyLegacyPort = 'paired_port';
  static const String _keyApiPort = 'api_port';
  static const String _keyBridgePort = 'bridge_port';
  static const String _keyToken = 'auth_token';
  static const String _keyTrustedCaPem = 'trusted_ca_pem';
  static const String _keyCaFingerprint = 'ca_sha256_fingerprint';

  static const String defaultApiPort = '3000';
  static const String defaultBridgePort = '3001';

  // Gmail User Auth Keys
  static const String _keyGmailEmail = 'gmail_email';
  static const String _keyGmailName = 'gmail_display_name';
  static const String _keyGmailPhoto = 'gmail_photo_url';
  static const String _keyGmailIsLoggedIn = 'gmail_is_logged_in';

  static final RegExp _tokenFormatRegex = RegExp(r'^[\x21-\x7E]+$');

  final FlutterSecureStorage _secureStorage;
  final Future<SharedPreferences> Function() _prefsProvider;
  final DateTime Function() _nowProvider;

  Completer<void>? _migrationLock;

  AuthService({
    FlutterSecureStorage? secureStorage,
    Future<SharedPreferences> Function()? prefsProvider,
    DateTime Function()? nowProvider,
  })  : _secureStorage = secureStorage ?? const FlutterSecureStorage(),
        _prefsProvider = prefsProvider ?? SharedPreferences.getInstance,
        _nowProvider = nowProvider ?? DateTime.now;

  static bool isValidTokenFormat(String? token) {
    if (token == null || token.isEmpty) {
      return false;
    }
    return _tokenFormatRegex.hasMatch(token);
  }

  static bool isValidPortString(String? port) {
    if (port == null || port.trim().isEmpty) {
      return false;
    }
    final parsed = int.tryParse(port.trim());
    return parsed != null && parsed >= 1 && parsed <= 65535;
  }

  Future<bool> isPaired() async {
    try {
      final token = await getAuthToken();
      final ip = await getPairedIp();
      final ca = await getTrustedCa();
      return isValidTokenFormat(token) &&
          ip != null &&
          ip.trim().isNotEmpty &&
          ca != null;
    } on NexusClientException {
      return false;
    }
  }

  Future<String?> getPairedIp() async {
    final prefs = await _prefsProvider();
    final ip = prefs.getString(_keyIp)?.trim();
    return (ip == null || ip.isEmpty) ? null : ip;
  }

  /// Preserved compatibility getter returning the primary API port (`3000`).
  Future<String> getPairedPort() => getApiPort();

  Future<String> getApiPort() async {
    final prefs = await _prefsProvider();
    final apiPort = prefs.getString(_keyApiPort)?.trim();
    if (isValidPortString(apiPort)) {
      return apiPort!;
    }
    final legacyPort = prefs.getString(_keyLegacyPort)?.trim();
    if (legacyPort == '3000' || legacyPort == '3001') {
      return defaultApiPort;
    }
    if (isValidPortString(legacyPort)) {
      return legacyPort!;
    }
    return defaultApiPort;
  }

  Future<String> getBridgePort() async {
    final prefs = await _prefsProvider();
    final bridgePort = prefs.getString(_keyBridgePort)?.trim();
    if (isValidPortString(bridgePort)) {
      return bridgePort!;
    }
    final legacyPort = prefs.getString(_keyLegacyPort)?.trim();
    if (legacyPort == '3000' || legacyPort == '3001') {
      return defaultBridgePort;
    }
    return defaultBridgePort;
  }

  Future<String?> _readSecureValue(String key) async {
    try {
      return await _secureStorage.read(key: key);
    } catch (_) {
      await _wipeCorruptedTrustAndTokens();
      throw const TokenMigrationException(
        'Secure storage decryption or read failed; re-pairing is required.',
      );
    }
  }

  Future<void> _wipeCorruptedTrustAndTokens() async {
    try {
      await _secureStorage.delete(key: _keyToken);
    } catch (_) {}
    try {
      await _secureStorage.delete(key: _keyTrustedCaPem);
    } catch (_) {}
    try {
      await _secureStorage.delete(key: _keyCaFingerprint);
    } catch (_) {}
    try {
      final prefs = await _prefsProvider();
      await prefs.remove(_keyToken);
      await prefs.remove(_keyIp);
      await prefs.remove(_keyApiPort);
      await prefs.remove(_keyBridgePort);
      await prefs.remove(_keyLegacyPort);
    } catch (_) {}
  }

  Future<void> _migrateLegacyTokenIfNeeded() async {
    final existingLock = _migrationLock;
    if (existingLock != null) {
      await existingLock.future;
      return;
    }

    final lock = Completer<void>();
    _migrationLock = lock;
    try {
      final prefs = await _prefsProvider();
      final secureToken = await _readSecureValue(_keyToken);
      final legacyToken = prefs.getString(_keyToken);

      if ((secureToken == null || secureToken.isEmpty) &&
          (legacyToken == null || legacyToken.isEmpty)) {
        return;
      }

      if (secureToken != null && secureToken.isNotEmpty) {
        if (!isValidTokenFormat(secureToken)) {
          await clearPairingData(clearTrustedCa: false);
          throw const TokenMigrationException(
            'Stored secure token is malformed; re-pairing is required.',
          );
        }
        if (legacyToken != null) {
          // Interrupted migration cleanup: secure token is valid, remove legacy copy.
          await prefs.remove(_keyToken);
        }
        return;
      }

      // Legacy plaintext token exists while secure storage is empty.
      if (!isValidTokenFormat(legacyToken)) {
        await clearPairingData(clearTrustedCa: false);
        throw const TokenMigrationException(
          'Legacy token format is invalid; re-pairing is required.',
        );
      }

      final ip = prefs.getString(_keyIp)?.trim();
      final apiPort = await getApiPort();
      final bridgePort = await getBridgePort();
      final trustedCa = await getTrustedCa();

      if (ip == null ||
          ip.isEmpty ||
          !isValidPortString(apiPort) ||
          !isValidPortString(bridgePort) ||
          trustedCa == null) {
        await clearPairingData(clearTrustedCa: false);
        throw const TokenMigrationException(
          'Legacy pairing lacks valid dual-port or trusted CA configuration; re-pairing is required.',
        );
      }

      try {
        await _secureStorage.write(key: _keyToken, value: legacyToken!);
        final readBack = await _secureStorage.read(key: _keyToken);
        if (readBack != legacyToken) {
          await clearPairingData(clearTrustedCa: false);
          throw const TokenMigrationException(
            'Secure token migration read-back verification failed.',
          );
        }
      } on TokenMigrationException {
        rethrow;
      } catch (_) {
        await clearPairingData(clearTrustedCa: false);
        throw const TokenMigrationException(
          'Failed to migrate token into Android Keystore secure storage.',
        );
      }

      await prefs.remove(_keyToken);
    } finally {
      _migrationLock = null;
      if (!lock.isCompleted) {
        lock.complete();
      }
    }
  }

  Future<String?> getAuthToken() async {
    await _migrateLegacyTokenIfNeeded();
    final token = await _readSecureValue(_keyToken);
    if (token == null || token.isEmpty) {
      return null;
    }
    if (!isValidTokenFormat(token)) {
      await clearAuthToken();
      throw const TokenMigrationException(
        'Stored token is invalid; re-pairing is required.',
      );
    }
    return token;
  }

  Future<TrustedCaConfig?> getTrustedCa() async {
    final pem = await _readSecureValue(_keyTrustedCaPem);
    final storedFp = await _readSecureValue(_keyCaFingerprint);
    if (pem == null ||
        pem.trim().isEmpty ||
        storedFp == null ||
        storedFp.trim().isEmpty) {
      return null;
    }

    try {
      final validated = CaCertificateValidator.validateRootCaPem(
        pem,
        now: _nowProvider(),
      );
      final normalizedFp =
          CaCertificateValidator.normalizeUserFingerprint(storedFp);
      if (!CaCertificateValidator.constantTimeEquals(
        validated.sha256Fingerprint,
        normalizedFp,
      )) {
        await clearTrustedCa();
        throw const TlsVerificationException(
          'Persisted CA certificate failed SHA-256 integrity verification.',
        );
      }
      return TrustedCaConfig(
        pem: validated.normalizedPem,
        sha256Fingerprint: validated.sha256Fingerprint,
      );
    } on TlsVerificationException {
      await clearTrustedCa();
      rethrow;
    }
  }

  Future<String?> getTrustedCaFingerprint() async {
    final ca = await getTrustedCa();
    return ca?.sha256Fingerprint;
  }

  Future<bool> hasDifferentTrustedCa(String candidateFingerprint) async {
    final normalizedCandidate =
        CaCertificateValidator.normalizeUserFingerprint(candidateFingerprint);
    final existing = await _readSecureValue(_keyCaFingerprint);
    if (existing == null || existing.trim().isEmpty) {
      return false;
    }
    try {
      final normalizedExisting =
          CaCertificateValidator.normalizeUserFingerprint(existing);
      return !CaCertificateValidator.constantTimeEquals(
        normalizedExisting,
        normalizedCandidate,
      );
    } on TlsVerificationException {
      return true;
    }
  }

  Future<TrustedCaConfig> saveTrustedCa({
    required String pem,
    required String confirmedUserFingerprint,
  }) async {
    final validated = CaCertificateValidator.validateRootCaPem(
      pem,
      now: _nowProvider(),
    );
    final normalizedUserFp = CaCertificateValidator.normalizeUserFingerprint(
      confirmedUserFingerprint,
    );

    if (!CaCertificateValidator.constantTimeEquals(
      validated.sha256Fingerprint,
      normalizedUserFp,
    )) {
      throw const TlsVerificationException(
        'Confirmed fingerprint does not match the imported CA certificate.',
      );
    }

    try {
      await _secureStorage.write(
        key: _keyTrustedCaPem,
        value: validated.normalizedPem,
      );
      await _secureStorage.write(
        key: _keyCaFingerprint,
        value: validated.sha256Fingerprint,
      );
      final readPem = await _secureStorage.read(key: _keyTrustedCaPem);
      final readFp = await _secureStorage.read(key: _keyCaFingerprint);
      if (readPem != validated.normalizedPem ||
          readFp != validated.sha256Fingerprint) {
        await clearTrustedCa();
        throw const TlsVerificationException(
          'Failed to verify persisted CA trust configuration.',
        );
      }
    } on TlsVerificationException {
      rethrow;
    } catch (_) {
      await clearTrustedCa();
      throw const TlsVerificationException(
        'Unable to persist CA trust configuration to secure storage.',
      );
    }

    return TrustedCaConfig(
      pem: validated.normalizedPem,
      sha256Fingerprint: validated.sha256Fingerprint,
    );
  }

  Future<void> clearTrustedCa() async {
    try {
      await _secureStorage.delete(key: _keyTrustedCaPem);
    } catch (_) {}
    try {
      await _secureStorage.delete(key: _keyCaFingerprint);
    } catch (_) {}
  }

  /// Preserved signature (`port` maps to `bridgePort` when `bridgePort` is not
  /// explicitly supplied, while `apiPort` defaults to `3000`).
  Future<void> savePairingData(
    String ip,
    String port,
    String token, {
    String? apiPort,
    String? bridgePort,
  }) async {
    final trimmedIp = ip.trim();
    final effectiveBridgePort =
        (bridgePort ?? (port.trim().isNotEmpty ? port.trim() : defaultBridgePort))
            .trim();
    final effectiveApiPort = (apiPort ?? defaultApiPort).trim();

    if (trimmedIp.isEmpty ||
        !isValidPortString(effectiveApiPort) ||
        !isValidPortString(effectiveBridgePort) ||
        !isValidTokenFormat(token)) {
      throw const TokenMigrationException(
        'Cannot save invalid pairing host, port, or token.',
      );
    }

    try {
      await _secureStorage.write(key: _keyToken, value: token);
      final readBack = await _secureStorage.read(key: _keyToken);
      if (readBack != token) {
        await clearAuthToken();
        throw const TokenMigrationException(
          'Secure token read-back verification failed during pairing.',
        );
      }
    } on TokenMigrationException {
      rethrow;
    } catch (_) {
      await clearAuthToken();
      throw const TokenMigrationException(
        'Unable to persist authentication token to secure storage.',
      );
    }

    final prefs = await _prefsProvider();
    await prefs.setString(_keyIp, trimmedIp);
    await prefs.setString(_keyApiPort, effectiveApiPort);
    await prefs.setString(_keyBridgePort, effectiveBridgePort);
    await prefs.remove(_keyLegacyPort);
    await prefs.remove(_keyToken);
  }

  Future<void> clearAuthToken() async {
    try {
      await _secureStorage.delete(key: _keyToken);
    } catch (_) {}
    final prefs = await _prefsProvider();
    await prefs.remove(_keyToken);
  }

  Future<void> clearPairingData({bool clearTrustedCa = false}) async {
    await clearAuthToken();
    final prefs = await _prefsProvider();
    await prefs.remove(_keyIp);
    await prefs.remove(_keyApiPort);
    await prefs.remove(_keyBridgePort);
    await prefs.remove(_keyLegacyPort);
    if (clearTrustedCa) {
      await this.clearTrustedCa();
    }
  }

  // --- Gmail Auth Methods ---
  Future<bool> isGmailLoggedIn() async {
    final prefs = await _prefsProvider();
    return prefs.getBool(_keyGmailIsLoggedIn) ?? false;
  }

  Future<String?> getGmailEmail() async {
    final prefs = await _prefsProvider();
    return prefs.getString(_keyGmailEmail);
  }

  Future<String?> getGmailDisplayName() async {
    final prefs = await _prefsProvider();
    return prefs.getString(_keyGmailName);
  }

  Future<String?> getGmailPhotoUrl() async {
    final prefs = await _prefsProvider();
    return prefs.getString(_keyGmailPhoto);
  }

  Future<void> saveGmailUser(
    String email,
    String displayName, {
    String? photoUrl,
  }) async {
    final prefs = await _prefsProvider();
    await prefs.setString(_keyGmailEmail, email);
    await prefs.setString(_keyGmailName, displayName);
    if (photoUrl != null) {
      await prefs.setString(_keyGmailPhoto, photoUrl);
    }
    await prefs.setBool(_keyGmailIsLoggedIn, true);
  }

  Future<void> signOutGmail() async {
    final prefs = await _prefsProvider();
    await prefs.remove(_keyGmailEmail);
    await prefs.remove(_keyGmailName);
    await prefs.remove(_keyGmailPhoto);
    await prefs.setBool(_keyGmailIsLoggedIn, false);
  }
}
