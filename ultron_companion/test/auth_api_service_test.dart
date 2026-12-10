import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:ultron_companion/services/api_service.dart';
import 'package:ultron_companion/services/auth_service.dart';
import 'package:ultron_companion/services/secure_http_client.dart';

// ---------------------------------------------------------------------------
// Minimal deterministic DER X.509 certificate builder for unit tests
// ---------------------------------------------------------------------------

Uint8List _derTagLen(int tag, List<int> content) {
  final len = content.length;
  final out = <int>[tag];
  if (len < 128) {
    out.add(len);
  } else {
    final lenBytes = <int>[];
    var v = len;
    while (v > 0) {
      lenBytes.insert(0, v & 0xFF);
      v >>= 8;
    }
    out.add(0x80 | lenBytes.length);
    out.addAll(lenBytes);
  }
  out.addAll(content);
  return Uint8List.fromList(out);
}

Uint8List _seq(List<List<int>> items) =>
    _derTagLen(0x30, items.expand((e) => e).toList());

Uint8List _set(List<List<int>> items) =>
    _derTagLen(0x31, items.expand((e) => e).toList());

Uint8List _ctx(int tagNo, List<int> content, {bool constructed = true}) =>
    _derTagLen((constructed ? 0xA0 : 0x80) | tagNo, content);

Uint8List _int(int value) {
  if (value == 0) return _derTagLen(0x02, [0]);
  final bytes = <int>[];
  var v = value;
  while (v > 0) {
    bytes.insert(0, v & 0xFF);
    v >>= 8;
  }
  if (bytes.first & 0x80 != 0) bytes.insert(0, 0);
  return _derTagLen(0x02, bytes);
}

Uint8List _bool(bool value) => _derTagLen(0x01, [value ? 0xFF : 0x00]);

Uint8List _octet(List<int> bytes) => _derTagLen(0x04, bytes);

Uint8List _bitString(List<int> bytes, {int unusedBits = 0}) =>
    _derTagLen(0x03, [unusedBits, ...bytes]);

Uint8List _utf8(String s) => _derTagLen(0x0C, utf8.encode(s));

Uint8List _utcTime(String yyMmDdHhMmSsZ) =>
    _derTagLen(0x17, ascii.encode(yyMmDdHhMmSsZ));

Uint8List _oid(List<int> arcs) {
  final out = <int>[arcs[0] * 40 + arcs[1]];
  for (var i = 2; i < arcs.length; i++) {
    var v = arcs[i];
    final enc = <int>[v & 0x7F];
    v >>= 7;
    while (v > 0) {
      enc.insert(0, (v & 0x7F) | 0x80);
      v >>= 7;
    }
    out.addAll(enc);
  }
  return _derTagLen(0x06, out);
}

Uint8List _ext(List<int> oidArcs, List<int> valueDer, {bool critical = false}) {
  return _seq([
    _oid(oidArcs),
    if (critical) _bool(true),
    _octet(valueDer),
  ]);
}

String _buildTestCertPem({
  bool includeBasicConstraints = true,
  bool basicConstraintsCa = true,
  bool includeKeyUsage = true,
  bool keyCertSign = true,
  bool duplicateBasicConstraints = false,
  bool includeUnknownCritical = false,
  String notBeforeUtc = '250101000000Z',
  String notAfterUtc = '350101000000Z',
  String pemType = 'CERTIFICATE',
}) {
  // sha256WithRSAEncryption: 1.2.840.113549.1.1.11
  final algId = _seq([
    _oid([1, 2, 840, 113549, 1, 1, 11]),
    _derTagLen(0x05, []),
  ]);
  // CN=NEXUS Test CA
  final name = _seq([
    _set([
      _seq([
        _oid([2, 5, 4, 3]),
        _utf8('NEXUS Test CA'),
      ]),
    ]),
  ]);
  // Minimal RSA SPKI
  final rsaPubKey = _seq([_int(65537), _int(65537)]);
  final spki = _seq([
    _seq([
      _oid([1, 2, 840, 113549, 1, 1, 1]),
      _derTagLen(0x05, []),
    ]),
    _bitString(rsaPubKey),
  ]);

  final extensions = <Uint8List>[];
  if (includeBasicConstraints) {
    final bc = _ext(
      [2, 5, 29, 19],
      _seq([if (basicConstraintsCa) _bool(true)]),
      critical: true,
    );
    extensions.add(bc);
    if (duplicateBasicConstraints) {
      extensions.add(bc);
    }
  }
  if (includeKeyUsage) {
    // keyCertSign is bit 5 -> 0x04 in MSB-first octet
    final kuByte = keyCertSign ? 0x04 : 0x80; // digitalSignature if false
    extensions.add(
      _ext([2, 5, 29, 15], _bitString([kuByte], unusedBits: 0), critical: true),
    );
  }
  if (includeUnknownCritical) {
    extensions.add(
      _ext([2, 5, 29, 99], _derTagLen(0x05, []), critical: true),
    );
  }

  final tbs = _seq([
    _ctx(0, _int(2)), // v3
    _int(1),
    algId,
    name,
    _seq([_utcTime(notBeforeUtc), _utcTime(notAfterUtc)]),
    name,
    spki,
    if (extensions.isNotEmpty) _ctx(3, _seq(extensions)),
  ]);

  final certDer = _seq([tbs, algId, _bitString([0x01, 0x02, 0x03])]);
  final b64 = base64.encode(certDer);
  final buf = StringBuffer()..writeln('-----BEGIN $pemType-----');
  for (var i = 0; i < b64.length; i += 64) {
    buf.writeln(b64.substring(i, i + 64 > b64.length ? b64.length : i + 64));
  }
  buf.writeln('-----END $pemType-----');
  return buf.toString();
}

// ---------------------------------------------------------------------------
// In-memory FakeFlutterSecureStorage & FakeHttpClient
// ---------------------------------------------------------------------------

class FakeFlutterSecureStorage extends FlutterSecureStorage {
  final Map<String, String> store = {};
  final Map<String, int> writeCounts = {};
  Duration writeDelay = Duration.zero;
  bool failReads = false;
  bool failWrites = false;
  bool corruptReadBack = false;

  @override
  Future<String?> read({
    required String key,
    AppleOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    AppleOptions? mOptions,
    WindowsOptions? wOptions,
  }) async {
    if (failReads) {
      throw StateError('Simulated Keystore decryption failure');
    }
    return store[key];
  }

  @override
  Future<void> write({
    required String key,
    required String? value,
    AppleOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    AppleOptions? mOptions,
    WindowsOptions? wOptions,
  }) async {
    if (writeDelay > Duration.zero) {
      await Future<void>.delayed(writeDelay);
    }
    if (failWrites) {
      throw StateError('Simulated Keystore write failure');
    }
    writeCounts[key] = (writeCounts[key] ?? 0) + 1;
    if (value == null) {
      store.remove(key);
    } else {
      store[key] = corruptReadBack ? 'corrupted-value' : value;
    }
  }

  @override
  Future<void> delete({
    required String key,
    AppleOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    AppleOptions? mOptions,
    WindowsOptions? wOptions,
  }) async {
    store.remove(key);
  }
}

class _RecordedRequest {
  final String method;
  final Uri uri;
  final Map<String, String> headers;
  final String body;
  final bool followRedirects;

  _RecordedRequest({
    required this.method,
    required this.uri,
    required this.headers,
    required this.body,
    required this.followRedirects,
  });
}

class _FakeHttpHeaders extends Fake implements HttpHeaders {
  final Map<String, List<String>> _map = {};

  @override
  void set(String name, Object value, {bool preserveHeaderCase = false}) {
    _map[name.toLowerCase()] = [value.toString()];
  }

  @override
  void forEach(void Function(String name, List<String> values) action) {
    _map.forEach(action);
  }
}

class _FakeHttpClientResponse extends Fake implements HttpClientResponse {
  @override
  final int statusCode;
  final String _body;
  final _FakeHttpHeaders _headers = _FakeHttpHeaders();

  _FakeHttpClientResponse(this.statusCode, this._body);

  @override
  bool get isRedirect => const {301, 302, 303, 307, 308}.contains(statusCode);

  @override
  HttpHeaders get headers => _headers;

  @override
  Future<E> drain<E>([E? futureValue]) async => futureValue as E;

  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int> event)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) {
    return Stream<List<int>>.fromIterable([utf8.encode(_body)]).listen(
      onData,
      onError: onError,
      onDone: onDone,
      cancelOnError: cancelOnError,
    );
  }
}

class _FakeHttpClientRequest extends Fake implements HttpClientRequest {
  @override
  final String method;
  @override
  final Uri uri;
  final Future<HttpClientResponse> Function(_RecordedRequest) responder;
  final _FakeHttpHeaders _headers = _FakeHttpHeaders();
  final List<int> _bodyBytes = [];

  @override
  bool followRedirects = true;

  @override
  int maxRedirects = 5;

  _FakeHttpClientRequest(this.method, this.uri, this.responder);

  @override
  HttpHeaders get headers => _headers;

  @override
  void add(List<int> data) {
    _bodyBytes.addAll(data);
  }

  @override
  Future<HttpClientResponse> close() {
    final flatHeaders = <String, String>{};
    _headers.forEach((name, values) {
      flatHeaders[name] = values.join(', ');
    });
    return responder(
      _RecordedRequest(
        method: method,
        uri: uri,
        headers: flatHeaders,
        body: utf8.decode(_bodyBytes),
        followRedirects: followRedirects,
      ),
    );
  }
}

class _FakeHttpClient extends Fake implements HttpClient {
  final Future<HttpClientResponse> Function(_RecordedRequest) responder;

  _FakeHttpClient(this.responder);

  @override
  Duration? connectionTimeout;

  @override
  Future<HttpClientRequest> openUrl(String method, Uri url) async {
    return _FakeHttpClientRequest(method, url, responder);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  final fixedNow = DateTime.utc(2026, 6, 1);

  group('X.509 CA PEM & Canonical SHA-256 Validation', () {
    test('accepts valid single-cert CA PEM with whitespace and computes DER SHA-256', () {
      final pem = '\n  \n${_buildTestCertPem()}\n\n';
      final result = CaCertificateValidator.validateRootCaPem(pem, now: fixedNow);
      final expectedSha = sha256.convert(result.derBytes).toString().toLowerCase();
      expect(result.sha256Fingerprint, expectedSha);
      expect(result.sha256Fingerprint, matches(RegExp(r'^[0-9a-f]{64}$')));
    });

    test('rejects zero, multiple, trailing-text, wrong-type, and malformed PEMs', () {
      final valid = _buildTestCertPem();
      expect(
        () => CaCertificateValidator.validateRootCaPem('', now: fixedNow),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(
        () => CaCertificateValidator.validateRootCaPem('$valid\n$valid', now: fixedNow),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(
        () => CaCertificateValidator.validateRootCaPem('$valid\nextra', now: fixedNow),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(
        () => CaCertificateValidator.validateRootCaPem(
          _buildTestCertPem(pemType: 'PUBLIC KEY'),
          now: fixedNow,
        ),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(
        () => CaCertificateValidator.validateRootCaPem(
          '-----BEGIN CERTIFICATE-----\n@@@invalid@@@\n-----END CERTIFICATE-----',
          now: fixedNow,
        ),
        throwsA(isA<TlsVerificationException>()),
      );
    });

    test('rejects duplicate OIDs, missing/false BasicConstraints, keyCertSign=false, unknown critical ext, and expired CA', () {
      expect(
        () => CaCertificateValidator.validateRootCaPem(
          _buildTestCertPem(duplicateBasicConstraints: true),
          now: fixedNow,
        ),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(
        () => CaCertificateValidator.validateRootCaPem(
          _buildTestCertPem(includeBasicConstraints: false),
          now: fixedNow,
        ),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(
        () => CaCertificateValidator.validateRootCaPem(
          _buildTestCertPem(basicConstraintsCa: false),
          now: fixedNow,
        ),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(
        () => CaCertificateValidator.validateRootCaPem(
          _buildTestCertPem(includeKeyUsage: true, keyCertSign: false),
          now: fixedNow,
        ),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(
        () => CaCertificateValidator.validateRootCaPem(
          _buildTestCertPem(includeUnknownCritical: true),
          now: fixedNow,
        ),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(
        () => CaCertificateValidator.validateRootCaPem(
          _buildTestCertPem(notBeforeUtc: '200101000000Z', notAfterUtc: '250101000000Z'),
          now: fixedNow,
        ),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(
        () => CaCertificateValidator.validateRootCaPem(
          _buildTestCertPem(notBeforeUtc: '270101000000Z', notAfterUtc: '350101000000Z'),
          now: fixedNow,
        ),
        throwsA(isA<TlsVerificationException>()),
      );
    });

    test('accepts valid CA certificate when KeyUsage extension is absent', () {
      final pem = _buildTestCertPem(
        includeBasicConstraints: true,
        basicConstraintsCa: true,
        includeKeyUsage: false,
      );
      final result = CaCertificateValidator.validateRootCaPem(pem, now: fixedNow);
      expect(result.sha256Fingerprint, matches(RegExp(r'^[0-9a-f]{64}$')));
    });

    test('normalizes user fingerprint with colons/spaces/case and rejects malformed', () {
      final pem = _buildTestCertPem();
      final fp = CaCertificateValidator.computeDerSha256FromPem(pem, now: fixedNow);
      final spaced = fp.toUpperCase().replaceAllMapped(RegExp(r'.{2}'), (m) => '${m.group(0)}:');
      expect(CaCertificateValidator.normalizeUserFingerprint(spaced), fp);
      expect(
        () => CaCertificateValidator.normalizeUserFingerprint('abcd'),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(
        () => CaCertificateValidator.normalizeUserFingerprint('z' * 64),
        throwsA(isA<TlsVerificationException>()),
      );
    });
  });

  group('AuthService Token Migration & CA Persistence', () {
    test('migrates legacy plaintext token with read-back check and deletes plaintext', () async {
      final pem = _buildTestCertPem();
      final fp = CaCertificateValidator.computeDerSha256FromPem(pem, now: fixedNow);
      final storage = FakeFlutterSecureStorage();
      SharedPreferences.setMockInitialValues({
        'paired_ip': '192.168.1.50',
        'paired_port': '3001',
        'auth_token': 'tok-secret-123',
      });
      final auth = AuthService(
        secureStorage: storage,
        nowProvider: () => fixedNow,
      );
      await auth.saveTrustedCa(pem: pem, confirmedUserFingerprint: fp);

      final token = await auth.getAuthToken();
      expect(token, 'tok-secret-123');
      expect(storage.store['auth_token'], 'tok-secret-123');

      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('auth_token'), isNull);
      expect(await auth.getApiPort(), '3000');
      expect(await auth.getBridgePort(), '3001');
    });

    test('fails closed and cleans up plaintext on migration read-back mismatch', () async {
      final pem = _buildTestCertPem();
      final fp = CaCertificateValidator.computeDerSha256FromPem(pem, now: fixedNow);
      final storage = FakeFlutterSecureStorage();
      SharedPreferences.setMockInitialValues({
        'paired_ip': '192.168.1.50',
        'paired_port': '3000',
        'auth_token': 'tok-secret-123',
      });
      final auth = AuthService(
        secureStorage: storage,
        nowProvider: () => fixedNow,
      );
      await auth.saveTrustedCa(pem: pem, confirmedUserFingerprint: fp);
      storage.corruptReadBack = true;

      await expectLater(
        auth.getAuthToken(),
        throwsA(isA<TokenMigrationException>()),
      );
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('auth_token'), isNull);
      expect(storage.store['auth_token'], isNull);
    });

    test('handles interrupted migration and corrupted secure storage safely', () async {
      final storage = FakeFlutterSecureStorage()..store['auth_token'] = 'tok-good';
      SharedPreferences.setMockInitialValues({
        'paired_ip': '192.168.1.50',
        'auth_token': 'tok-good',
      });
      final auth = AuthService(
        secureStorage: storage,
        nowProvider: () => fixedNow,
      );
      expect(await auth.getAuthToken(), 'tok-good');
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('auth_token'), isNull);

      storage.failReads = true;
      await expectLater(
        auth.getAuthToken(),
        throwsA(isA<TokenMigrationException>()),
      );
    });

    test('detects CA fingerprint tampering at load time and fails closed', () async {
      final pem = _buildTestCertPem();
      final fp = CaCertificateValidator.computeDerSha256FromPem(pem, now: fixedNow);
      final storage = FakeFlutterSecureStorage();
      SharedPreferences.setMockInitialValues({});
      final auth = AuthService(
        secureStorage: storage,
        nowProvider: () => fixedNow,
      );
      await auth.saveTrustedCa(pem: pem, confirmedUserFingerprint: fp);
      storage.store['ca_sha256_fingerprint'] = '0' * 64;

      await expectLater(
        auth.getTrustedCa(),
        throwsA(isA<TlsVerificationException>()),
      );
      expect(storage.store['trusted_ca_pem'], isNull);
    });
  });

  group('SecureHttpClient, Dual-Port Routing, and Free-Only Enforcement', () {
    test('rejects cleartext http:// and HTTP redirects and enforces TLS >= 1.2', () async {
      final pem = _buildTestCertPem();
      final fp = CaCertificateValidator.computeDerSha256FromPem(pem, now: fixedNow);
      final ca = TrustedCaConfig(pem: pem, sha256Fingerprint: fp);

      final client = SecureHttpClient(
        loadTrustedCa: () async => ca,
        nowProvider: () => fixedNow,
        httpClientFactory: (_) => _FakeHttpClient((req) async {
          expect(req.followRedirects, isFalse);
          return _FakeHttpClientResponse(302, '');
        }),
      );

      final ctx = client.buildSecurityContext(ca);
      expect(ctx.minimumTlsProtocolVersion, TlsProtocolVersion.tls1_2);

      await expectLater(
        client.get(Uri.parse('http://192.168.1.50:3000/api/chat')),
        throwsA(isA<InsecureTransportException>()),
      );
      await expectLater(
        client.get(Uri.parse('https://192.168.1.50:3000/api/chat')),
        throwsA(isA<RedirectBlockedException>()),
      );
    });

    test('routes API (3000) and Bridge (3001) separately, attaches Bearer, clears token on 401, and never calls Gemini/Tavily directly', () async {
      final pem = _buildTestCertPem();
      final fp = CaCertificateValidator.computeDerSha256FromPem(pem, now: fixedNow);
      final storage = FakeFlutterSecureStorage();
      SharedPreferences.setMockInitialValues({});
      final auth = AuthService(
        secureStorage: storage,
        nowProvider: () => fixedNow,
      );
      await auth.saveTrustedCa(pem: pem, confirmedUserFingerprint: fp);
      await auth.savePairingData(
        '192.168.1.50',
        '3001',
        'secret-token-xyz',
        apiPort: '3000',
        bridgePort: '3001',
      );

      final recorded = <_RecordedRequest>[];
      var nextStatus = 200;
      final client = SecureHttpClient(
        loadTrustedCa: auth.getTrustedCa,
        nowProvider: () => fixedNow,
        httpClientFactory: (_) => _FakeHttpClient((req) async {
          recorded.add(req);
          if (req.uri.path == '/api/tavily/updates') {
            return _FakeHttpClientResponse(
              nextStatus,
              jsonEncode({
                'success': true,
                'updates': [
                  {'title': 'T1', 'url': 'https://nexus.local', 'snippet': 'S1'}
                ],
              }),
            );
          }
          if (req.uri.path == '/api/chat') {
            return _FakeHttpClientResponse(
              nextStatus,
              jsonEncode({'reply': 'Backend reply'}),
            );
          }
          return _FakeHttpClientResponse(
            nextStatus,
            jsonEncode({'ultron': 'online'}),
          );
        }),
      );

      final api = ApiService(authService: auth, httpClient: client);
      await api.fetchStatus();
      await api.sendMessage('latest news today', 'm1');
      // Inline AIzaSy key must NOT be saved locally; routed to backend /api/chat.
      await api.sendMessage('AIzaSyFakeKeyThatShouldNotBeStored12345', 'm2');

      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('gemini_api_key'), isNull);
      expect(prefs.getString('tavily_api_key'), isNull);

      expect(recorded.any((r) => r.uri.host.contains('googleapis.com')), isFalse);
      expect(recorded.any((r) => r.uri.host.contains('tavily.com')), isFalse);

      final statusReq = recorded.firstWhere((r) => r.uri.path == '/status');
      expect(statusReq.uri.port, 3001);
      expect(statusReq.headers['authorization'], 'Bearer secret-token-xyz');

      final tavilyReq =
          recorded.firstWhere((r) => r.uri.path == '/api/tavily/updates');
      expect(tavilyReq.uri.port, 3000);
      expect(tavilyReq.headers['authorization'], 'Bearer secret-token-xyz');

      final chatReq = recorded.firstWhere((r) => r.uri.path == '/api/chat');
      expect(chatReq.uri.port, 3000);
      expect(chatReq.headers['authorization'], 'Bearer secret-token-xyz');

      // 401 clears stored token and throws AuthUnauthorizedException without leaking token
      nextStatus = 401;
      try {
        await api.fetchStatus();
        fail('Expected AuthUnauthorizedException');
      } on AuthUnauthorizedException catch (e) {
        expect(e.toString(), isNot(contains('secret-token-xyz')));
        expect(e.toString(), isNot(contains('BEGIN CERTIFICATE')));
      }
      expect(await auth.getAuthToken(), isNull);
    });

    test('serializes concurrent legacy token migrations with _migrationLock', () async {
      final pem = _buildTestCertPem();
      final fp = CaCertificateValidator.computeDerSha256FromPem(pem, now: fixedNow);
      final storage = FakeFlutterSecureStorage()
        ..writeDelay = const Duration(milliseconds: 25);
      SharedPreferences.setMockInitialValues({
        'paired_ip': '192.168.1.50',
        'paired_port': '3001',
        'auth_token': 'tok-concurrent',
      });
      final auth = AuthService(
        secureStorage: storage,
        nowProvider: () => fixedNow,
      );
      await auth.saveTrustedCa(pem: pem, confirmedUserFingerprint: fp);
      storage.writeCounts.clear();

      final results = await Future.wait([
        auth.getAuthToken(),
        auth.getAuthToken(),
        auth.getAuthToken(),
      ]);
      expect(results, everyElement('tok-concurrent'));
      expect(storage.writeCounts['auth_token'], 1);
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('auth_token'), isNull);
    });

    test('propagates TLS failures from schedule operations instead of falling back to cache, while preserving offline fallback', () async {
      final pem = _buildTestCertPem();
      final fp = CaCertificateValidator.computeDerSha256FromPem(pem, now: fixedNow);
      final storage = FakeFlutterSecureStorage();
      SharedPreferences.setMockInitialValues({
        'local_saved_schedules': [
          jsonEncode({
            'scheduleId': 'sch_cached',
            'userId': 'user',
            'createdByDevice': 'phone',
            'title': 'Cached reminder',
            'date': '2026-06-02',
            'time': '09:00 AM',
            'timezone': 'Asia/Kolkata',
            'recurrence': 'none',
            'status': 'pending',
            'createdAt': '2026-06-01T00:00:00Z',
            'updatedAt': '2026-06-01T00:00:00Z',
            'nextTriggerAt': 'Tomorrow at 09:00 AM',
          }),
        ],
      });
      final auth = AuthService(
        secureStorage: storage,
        nowProvider: () => fixedNow,
      );
      await auth.saveTrustedCa(pem: pem, confirmedUserFingerprint: fp);
      await auth.savePairingData(
        '192.168.1.50',
        '3001',
        'tok-sched',
        apiPort: '3000',
        bridgePort: '3001',
      );

      var throwTls = true;
      final client = SecureHttpClient(
        loadTrustedCa: auth.getTrustedCa,
        nowProvider: () => fixedNow,
        httpClientFactory: (_) => _FakeHttpClient((_) async {
          if (throwTls) {
            throw const HandshakeException('SAN mismatch');
          }
          throw const SocketException('Offline');
        }),
      );
      final api = ApiService(authService: auth, httpClient: client);

      await expectLater(
        api.fetchSchedules(),
        throwsA(isA<TlsVerificationException>()),
      );
      await expectLater(
        api.createSchedule('New reminder'),
        throwsA(isA<TlsVerificationException>()),
      );
      await expectLater(
        api.deleteSchedule('sch_cached'),
        throwsA(isA<TlsVerificationException>()),
      );

      // Non-security offline failure still preserves local-cache fallback.
      throwTls = false;
      final cached = await api.fetchSchedules();
      expect(cached.map((s) => s.title), contains('New reminder'));
    });

    test('revokes token on unpair, clears pairing state, and routes inline tvly- chat input to backend without local storage', () async {
      final pem = _buildTestCertPem();
      final fp = CaCertificateValidator.computeDerSha256FromPem(pem, now: fixedNow);
      final storage = FakeFlutterSecureStorage();
      SharedPreferences.setMockInitialValues({});
      final auth = AuthService(
        secureStorage: storage,
        nowProvider: () => fixedNow,
      );
      await auth.saveTrustedCa(pem: pem, confirmedUserFingerprint: fp);
      await auth.savePairingData(
        '192.168.1.50',
        '3001',
        'tok-unpair',
        apiPort: '3000',
        bridgePort: '3001',
      );

      final recorded = <_RecordedRequest>[];
      final client = SecureHttpClient(
        loadTrustedCa: auth.getTrustedCa,
        nowProvider: () => fixedNow,
        httpClientFactory: (_) => _FakeHttpClient((req) async {
          recorded.add(req);
          return _FakeHttpClientResponse(200, jsonEncode({'reply': 'ok'}));
        }),
      );
      final api = ApiService(authService: auth, httpClient: client);

      await api.sendMessage('tvly-FakeTavilyKeyShouldNotBeStored123', 'm3');
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('tavily_api_key'), isNull);
      expect(
        recorded.any(
          (r) => r.uri.path == '/api/chat' && r.uri.port == 3000,
        ),
        isTrue,
      );

      await api.revokeToken();
      await auth.clearPairingData();
      final revokeReq =
          recorded.firstWhere((r) => r.uri.path == '/api/sync/revoke-token');
      expect(revokeReq.uri.port, 3000);
      expect(revokeReq.headers['authorization'], 'Bearer tok-unpair');
      expect(await auth.isPaired(), isFalse);
      expect(await auth.getAuthToken(), isNull);
      expect(await auth.getPairedIp(), isNull);
    });
  });
}
