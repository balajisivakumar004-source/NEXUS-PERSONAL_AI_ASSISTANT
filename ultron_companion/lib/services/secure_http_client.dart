import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:x509_plus/x509.dart';

/// Base typed exception for all NEXUS companion network and security errors.
///
/// Exception messages must never contain tokens, PEM contents, or raw headers.
abstract class NexusClientException implements Exception {
  final String message;
  const NexusClientException(this.message);

  @override
  String toString() => '$runtimeType: $message';
}

class TlsVerificationException extends NexusClientException {
  const TlsVerificationException(super.message);
}

class InsecureTransportException extends NexusClientException {
  const InsecureTransportException(super.message);
}

class RedirectBlockedException extends NexusClientException {
  final int statusCode;
  const RedirectBlockedException(super.message, {required this.statusCode});
}

class AuthUnauthorizedException extends NexusClientException {
  const AuthUnauthorizedException(super.message);
}

class TokenMigrationException extends NexusClientException {
  const TokenMigrationException(super.message);
}

class BackendUnavailableException extends NexusClientException {
  const BackendUnavailableException(super.message);
}

class ServerErrorException extends NexusClientException {
  final int statusCode;
  const ServerErrorException(super.message, {required this.statusCode});
}

class TrustedCaConfig {
  final String pem;
  final String sha256Fingerprint;

  const TrustedCaConfig({
    required this.pem,
    required this.sha256Fingerprint,
  });
}

class CaCertificateValidationResult {
  final String normalizedPem;
  final Uint8List derBytes;
  final String sha256Fingerprint;
  final X509Certificate certificate;

  const CaCertificateValidationResult({
    required this.normalizedPem,
    required this.derBytes,
    required this.sha256Fingerprint,
    required this.certificate,
  });
}

class SecureHttpResponse {
  final int statusCode;
  final String body;
  final Map<String, String> headers;

  const SecureHttpResponse({
    required this.statusCode,
    required this.body,
    required this.headers,
  });
}

class CaCertificateValidator {
  static const String _beginCert = '-----BEGIN CERTIFICATE-----';
  static const String _endCert = '-----END CERTIFICATE-----';
  static final RegExp _hex64Regex = RegExp(r'^[0-9a-f]{64}$');

  /// Normalizes a user-entered SHA-256 fingerprint by removing permitted
  /// whitespace and colon separators, converting to lowercase, and requiring
  /// exactly 64 hexadecimal characters. Never applied to DER bytes.
  static String normalizeUserFingerprint(String input) {
    final cleaned = input.replaceAll(RegExp(r'[\s:]+'), '').toLowerCase();
    if (!_hex64Regex.hasMatch(cleaned)) {
      throw const TlsVerificationException(
        'Fingerprint must contain exactly 64 hexadecimal characters.',
      );
    }
    return cleaned;
  }

  /// Constant-time string comparison for fixed-format fingerprints/tokens.
  static bool constantTimeEquals(String a, String b) {
    if (a.length != b.length) {
      return false;
    }
    var diff = 0;
    for (var i = 0; i < a.length; i++) {
      diff |= a.codeUnitAt(i) ^ b.codeUnitAt(i);
    }
    return diff == 0;
  }

  /// Validates an imported Root CA PEM string using `x509_plus: 1.0.0` with
  /// all mandatory Gate 2 caller-side safeguards.
  static CaCertificateValidationResult validateRootCaPem(
    String pem, {
    DateTime? now,
  }) {
    final trimmed = pem.trim();
    if (trimmed.isEmpty) {
      throw const TlsVerificationException('CA certificate PEM is empty.');
    }

    final rawLines = LineSplitter.split(trimmed)
        .map((line) => line.trim())
        .where((line) => line.isNotEmpty)
        .toList();

    if (rawLines.length < 3 ||
        rawLines.first != _beginCert ||
        rawLines.last != _endCert) {
      throw const TlsVerificationException(
        'CA PEM must contain exactly one complete CERTIFICATE block with no extra content.',
      );
    }

    final bodyLines = rawLines.sublist(1, rawLines.length - 1);
    for (final line in bodyLines) {
      if (line.startsWith('-----BEGIN ') || line.startsWith('-----END ')) {
        throw const TlsVerificationException(
          'CA PEM must contain exactly one certificate block.',
        );
      }
    }

    final Uint8List derBytes;
    try {
      derBytes = base64.decode(bodyLines.join());
    } on FormatException {
      throw const TlsVerificationException(
        'CA PEM contains invalid Base64 certificate data.',
      );
    }
    if (derBytes.isEmpty) {
      throw const TlsVerificationException('CA certificate DER body is empty.');
    }

    // Canonical 64-lowercase-hex SHA-256 over the original Base64-decoded DER bytes.
    final digestHex = sha256.convert(derBytes).toString().toLowerCase();

    final normalizedPem =
        '$_beginCert\n${bodyLines.join('\n')}\n$_endCert';

    final List<Object?> parsed;
    try {
      parsed = parsePem(normalizedPem).cast<Object?>().toList();
    } on UnimplementedError {
      throw const TlsVerificationException(
        'CA certificate contains an unsupported critical X.509 extension.',
      );
    } catch (_) {
      throw const TlsVerificationException(
        'CA certificate could not be parsed as valid X.509 DER.',
      );
    }

    if (parsed.length != 1 || parsed.single is! X509Certificate) {
      throw const TlsVerificationException(
        'PEM did not decode to a single X.509 certificate.',
      );
    }

    final cert = parsed.single as X509Certificate;
    final tbs = cert.tbsCertificate;
    final extensions = tbs.extensions;
    if (extensions == null || extensions.isEmpty) {
      throw const TlsVerificationException(
        'CA certificate is missing required X.509 extensions.',
      );
    }

    final seenOids = <String>{};
    BasicConstraints? basicConstraints;
    KeyUsage? keyUsage;

    for (final ext in extensions) {
      final oidKey = ext.extnId.nodes.join('.');
      if (!seenOids.add(oidKey)) {
        throw TlsVerificationException(
          'CA certificate contains duplicate X.509 extension OID: $oidKey.',
        );
      }
      final value = ext.extnValue;
      if (value is UnknownExtension && ext.isCritical) {
        throw const TlsVerificationException(
          'CA certificate contains an unsupported critical X.509 extension.',
        );
      }
      if (value is BasicConstraints) {
        basicConstraints = value;
      } else if (value is KeyUsage) {
        keyUsage = value;
      }
    }

    if (basicConstraints == null || !basicConstraints.cA) {
      throw const TlsVerificationException(
        'Certificate is not a CA (BasicConstraints cA must be true).',
      );
    }
    if (keyUsage != null && !keyUsage.keyCertSign) {
      throw const TlsVerificationException(
        'CA certificate KeyUsage extension must permit keyCertSign.',
      );
    }

    final validity = tbs.validity;
    if (validity == null) {
      throw const TlsVerificationException(
        'CA certificate is missing validity dates.',
      );
    }
    final checkNow = (now ?? DateTime.now()).toUtc();
    final notBefore = validity.notBefore.toUtc();
    final notAfter = validity.notAfter.toUtc();
    if (checkNow.isBefore(notBefore) || !checkNow.isBefore(notAfter)) {
      throw const TlsVerificationException(
        'CA certificate is expired or not yet valid.',
      );
    }

    return CaCertificateValidationResult(
      normalizedPem: normalizedPem,
      derBytes: derBytes,
      sha256Fingerprint: digestHex,
      certificate: cert,
    );
  }

  /// Computes the canonical 64-lowercase-hex SHA-256 fingerprint of a single
  /// PEM certificate's original Base64-decoded DER bytes without re-encoding.
  static String computeDerSha256FromPem(String pem, {DateTime? now}) {
    return validateRootCaPem(pem, now: now).sha256Fingerprint;
  }
}

typedef TrustedCaLoader = Future<TrustedCaConfig?> Function();
typedef HttpClientFactory = HttpClient Function(SecurityContext context);

/// Dedicated HTTPS-only Dart `HttpClient` wrapper enforcing private-CA-only
/// trust (`SecurityContext(withTrustedRoots: false)`), TLS >= 1.2, strict
/// hostname/SAN validation, and redirect blocking.
class SecureHttpClient {
  final TrustedCaLoader loadTrustedCa;
  final HttpClientFactory _httpClientFactory;
  final DateTime Function() _nowProvider;

  SecureHttpClient({
    required this.loadTrustedCa,
    HttpClientFactory? httpClientFactory,
    DateTime Function()? nowProvider,
  })  : _httpClientFactory =
            httpClientFactory ?? ((context) => HttpClient(context: context)),
        _nowProvider = nowProvider ?? DateTime.now;

  SecurityContext buildSecurityContext(
    TrustedCaConfig caConfig, {
    DateTime? now,
  }) {
    final validated = CaCertificateValidator.validateRootCaPem(
      caConfig.pem,
      now: now ?? _nowProvider(),
    );
    final storedFp =
        CaCertificateValidator.normalizeUserFingerprint(caConfig.sha256Fingerprint);
    if (!CaCertificateValidator.constantTimeEquals(
      validated.sha256Fingerprint,
      storedFp,
    )) {
      throw const TlsVerificationException(
        'Stored CA fingerprint does not match the trusted CA certificate.',
      );
    }

    final context = SecurityContext(withTrustedRoots: false);
    context.minimumTlsProtocolVersion = TlsProtocolVersion.tls1_2;
    context.setTrustedCertificatesBytes(utf8.encode(validated.normalizedPem));
    return context;
  }

  Future<SecureHttpResponse> get(
    Uri uri, {
    Map<String, String>? headers,
    Duration timeout = const Duration(seconds: 8),
    TrustedCaConfig? overrideCa,
  }) {
    return send(
      'GET',
      uri,
      headers: headers,
      timeout: timeout,
      overrideCa: overrideCa,
    );
  }

  Future<SecureHttpResponse> post(
    Uri uri, {
    Map<String, String>? headers,
    String? body,
    Duration timeout = const Duration(seconds: 8),
    TrustedCaConfig? overrideCa,
  }) {
    return send(
      'POST',
      uri,
      headers: headers,
      body: body,
      timeout: timeout,
      overrideCa: overrideCa,
    );
  }

  Future<SecureHttpResponse> send(
    String method,
    Uri uri, {
    Map<String, String>? headers,
    String? body,
    Duration timeout = const Duration(seconds: 8),
    TrustedCaConfig? overrideCa,
  }) async {
    if (uri.scheme.toLowerCase() != 'https') {
      throw const InsecureTransportException(
        'Cleartext HTTP transport is prohibited; HTTPS is required.',
      );
    }
    if (uri.host.trim().isEmpty || !uri.hasPort || uri.port <= 0) {
      throw const InsecureTransportException(
        'Target URI must include a valid host and explicit HTTPS port.',
      );
    }

    final caConfig = overrideCa ?? await loadTrustedCa();
    if (caConfig == null) {
      throw const TlsVerificationException(
        'No trusted NEXUS Root CA is configured.',
      );
    }

    final context = buildSecurityContext(caConfig);
    final client = _httpClientFactory(context);
    client.connectionTimeout = timeout;

    try {
      final request = await client.openUrl(method, uri).timeout(timeout);
      request.followRedirects = false;
      request.maxRedirects = 0;

      if (headers != null) {
        headers.forEach((key, value) {
          request.headers.set(key, value);
        });
      }
      if (body != null) {
        request.add(utf8.encode(body));
      }

      final response = await request.close().timeout(timeout);
      if (response.isRedirect ||
          const {301, 302, 303, 307, 308}.contains(response.statusCode)) {
        await response.drain<void>();
        throw RedirectBlockedException(
          'HTTP redirects are blocked for security.',
          statusCode: response.statusCode,
        );
      }

      final responseBody = await utf8.decodeStream(response).timeout(timeout);
      final responseHeaders = <String, String>{};
      response.headers.forEach((name, values) {
        if (values.isNotEmpty) {
          responseHeaders[name.toLowerCase()] = values.join(', ');
        }
      });

      return SecureHttpResponse(
        statusCode: response.statusCode,
        body: responseBody,
        headers: responseHeaders,
      );
    } on NexusClientException {
      rethrow;
    } on HandshakeException {
      throw const TlsVerificationException(
        'TLS handshake or certificate/SAN verification failed.',
      );
    } on TlsException {
      throw const TlsVerificationException(
        'TLS connection failed verification.',
      );
    } on TimeoutException {
      throw const BackendUnavailableException(
        'NEXUS backend request timed out.',
      );
    } on SocketException {
      throw const BackendUnavailableException(
        'Unable to reach NEXUS backend over HTTPS.',
      );
    } finally {
      client.close(force: true);
    }
  }
}
