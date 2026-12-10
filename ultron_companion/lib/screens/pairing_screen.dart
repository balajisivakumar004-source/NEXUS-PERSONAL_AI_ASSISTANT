import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../services/api_service.dart';
import '../services/auth_service.dart';
import '../services/secure_http_client.dart';

class PairingScreen extends StatefulWidget {
  final ApiService? apiService;
  final AuthService? authService;

  const PairingScreen({
    Key? key,
    this.apiService,
    this.authService,
  }) : super(key: key);

  @override
  State<PairingScreen> createState() => _PairingScreenState();
}

class _PairingScreenState extends State<PairingScreen> {
  final _ipController = TextEditingController();
  final _apiPortController =
      TextEditingController(text: AuthService.defaultApiPort);
  final _bridgePortController =
      TextEditingController(text: AuthService.defaultBridgePort);
  final _codeController = TextEditingController();
  final _caPemController = TextEditingController();
  final _expectedFingerprintController = TextEditingController();

  late final ApiService _apiService;
  late final AuthService _authService;

  bool _isLoading = false;
  String _statusMsg = '';
  String _computedFingerprint = '';

  @override
  void initState() {
    super.initState();
    _authService = widget.authService ?? AuthService();
    _apiService = widget.apiService ?? ApiService(authService: _authService);
  }

  @override
  void dispose() {
    _ipController.dispose();
    _apiPortController.dispose();
    _bridgePortController.dispose();
    _codeController.dispose();
    _caPemController.dispose();
    _expectedFingerprintController.dispose();
    super.dispose();
  }

  void _inspectCaPem(String pem) {
    if (pem.trim().isEmpty) {
      setState(() {
        _computedFingerprint = '';
      });
      return;
    }
    try {
      final result = CaCertificateValidator.validateRootCaPem(pem);
      setState(() {
        _computedFingerprint = result.sha256Fingerprint;
        if (_statusMsg.startsWith('CA error:')) {
          _statusMsg = '';
        }
      });
    } on TlsVerificationException catch (e) {
      setState(() {
        _computedFingerprint = '';
        _statusMsg = 'CA error: ${e.message}';
      });
    }
  }

  Future<void> _pickCaFile() async {
    try {
      final result = await FilePicker.pickFiles(
        type: FileType.custom,
        allowedExtensions: ['crt', 'pem', 'cer'],
      );
      if (result.isNotEmpty && result.single.path != null) {
        final content = await File(result.single.path!).readAsString();
        _caPemController.text = content;
        _inspectCaPem(content);
      }
    } catch (_) {
      setState(() {
        _statusMsg = 'CA error: Unable to read selected certificate file.';
      });
    }
  }

  Future<bool> _confirmCaReplacement(String newFingerprint) async {
    return await showDialog<bool>(
          context: context,
          builder: (c) => AlertDialog(
            backgroundColor: const Color(0xFF161824),
            title: const Text(
              'Replace Trusted Root CA?',
              style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold),
            ),
            content: Text(
              'A different Root CA is already trusted on this device. '
              'Replacing it clears any existing pairing token.\n\n'
              'New SHA-256:\n$newFingerprint',
              style: const TextStyle(color: Colors.white70, fontSize: 13),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(c).pop(false),
                child: const Text('Cancel', style: TextStyle(color: Colors.white60)),
              ),
              TextButton(
                onPressed: () => Navigator.of(c).pop(true),
                child: const Text(
                  'Replace CA',
                  style: TextStyle(
                    color: Color(0xFF00FFD2),
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ],
          ),
        ) ??
        false;
  }

  Future<void> _handlePairing() async {
    final ip = _ipController.text.trim();
    final apiPort = _apiPortController.text.trim();
    final bridgePort = _bridgePortController.text.trim();
    final code = _codeController.text.trim();
    final caPem = _caPemController.text;
    final expectedFp = _expectedFingerprintController.text.trim();

    if (ip.isEmpty ||
        !AuthService.isValidPortString(apiPort) ||
        !AuthService.isValidPortString(bridgePort) ||
        code.isEmpty ||
        caPem.trim().isEmpty ||
        expectedFp.isEmpty) {
      setState(() {
        _statusMsg =
            'Please fill in host IP, valid API/Bridge ports, pairing code, Root CA PEM, and expected SHA-256 fingerprint.';
      });
      return;
    }

    setState(() {
      _isLoading = true;
      _statusMsg = 'Validating Root CA and verifying pairing code...';
    });

    try {
      final validatedCa = CaCertificateValidator.validateRootCaPem(caPem);
      final normalizedExpected =
          CaCertificateValidator.normalizeUserFingerprint(expectedFp);
      if (!CaCertificateValidator.constantTimeEquals(
        validatedCa.sha256Fingerprint,
        normalizedExpected,
      )) {
        throw const TlsVerificationException(
          'Expected SHA-256 fingerprint does not match the imported Root CA.',
        );
      }

      if (await _authService.hasDifferentTrustedCa(validatedCa.sha256Fingerprint)) {
        final confirmed =
            await _confirmCaReplacement(validatedCa.sha256Fingerprint);
        if (!confirmed) {
          setState(() {
            _statusMsg = 'CA replacement cancelled.';
          });
          return;
        }
        await _authService.clearAuthToken();
      }

      final caConfig = await _authService.saveTrustedCa(
        pem: validatedCa.normalizedPem,
        confirmedUserFingerprint: normalizedExpected,
      );

      final res = await _apiService.pairDevice(
        ip,
        bridgePort,
        code,
        overrideCa: caConfig,
      );
      final token = res['token']?.toString();
      if (AuthService.isValidTokenFormat(token)) {
        await _authService.savePairingData(
          ip,
          bridgePort,
          token!,
          apiPort: apiPort,
          bridgePort: bridgePort,
        );
        setState(() {
          _statusMsg = 'Pairing successful!';
        });
        if (mounted) {
          Navigator.pushReplacementNamed(context, '/nav');
        }
      } else {
        setState(() {
          _statusMsg = 'Invalid pairing token received.';
        });
      }
    } on NexusClientException catch (e) {
      setState(() {
        _statusMsg = 'Pairing failed: ${e.message}';
      });
    } catch (_) {
      setState(() {
        _statusMsg = 'Pairing failed due to an unexpected error.';
      });
    } finally {
      if (mounted) {
        setState(() {
          _isLoading = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFF0F0C1B),
      body: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24.0),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Icon(
                Icons.radar,
                color: Color(0xFF00FFD2),
                size: 72,
              ),
              const SizedBox(height: 16),
              const Text(
                'ULTRON LINK',
                textAlign: TextAlign.center,
                style: TextStyle(
                  color: Colors.white,
                  fontSize: 22,
                  fontWeight: FontWeight.bold,
                  letterSpacing: 2,
                ),
              ),
              const SizedBox(height: 8),
              const Text(
                'Enter pairing details and Root CA trust to connect over HTTPS',
                textAlign: TextAlign.center,
                style: TextStyle(
                  color: Colors.grey,
                  fontSize: 12,
                ),
              ),
              const SizedBox(height: 24),
              Container(
                padding: const EdgeInsets.all(20.0),
                decoration: BoxDecoration(
                  color: const Color(0xFF1B182E),
                  border: Border.all(color: Colors.white10),
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    TextField(
                      controller: _ipController,
                      style: const TextStyle(color: Colors.white),
                      decoration: const InputDecoration(
                        labelText: 'PC IP Address or Hostname',
                        labelStyle: TextStyle(color: Colors.grey),
                        focusedBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Color(0xFF00FFD2)),
                        ),
                        enabledBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Colors.white24),
                        ),
                      ),
                    ),
                    const SizedBox(height: 12),
                    Row(
                      children: [
                        Expanded(
                          child: TextField(
                            controller: _apiPortController,
                            style: const TextStyle(color: Colors.white),
                            keyboardType: TextInputType.number,
                            decoration: const InputDecoration(
                              labelText: 'PC API Port',
                              labelStyle: TextStyle(color: Colors.grey),
                              focusedBorder: UnderlineInputBorder(
                                borderSide:
                                    BorderSide(color: Color(0xFF00FFD2)),
                              ),
                              enabledBorder: UnderlineInputBorder(
                                borderSide: BorderSide(color: Colors.white24),
                              ),
                            ),
                          ),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: TextField(
                            controller: _bridgePortController,
                            style: const TextStyle(color: Colors.white),
                            keyboardType: TextInputType.number,
                            decoration: const InputDecoration(
                              labelText: 'PC Bridge Port',
                              labelStyle: TextStyle(color: Colors.grey),
                              focusedBorder: UnderlineInputBorder(
                                borderSide:
                                    BorderSide(color: Color(0xFF00FFD2)),
                              ),
                              enabledBorder: UnderlineInputBorder(
                                borderSide: BorderSide(color: Colors.white24),
                              ),
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _codeController,
                      style: const TextStyle(color: Colors.white),
                      keyboardType: TextInputType.number,
                      decoration: const InputDecoration(
                        labelText: 'Pairing Code',
                        labelStyle: TextStyle(color: Colors.grey),
                        focusedBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Color(0xFF00FFD2)),
                        ),
                        enabledBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Colors.white24),
                        ),
                      ),
                    ),
                    const SizedBox(height: 16),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Text(
                          'NEXUS Root CA (PEM)',
                          style: TextStyle(color: Colors.white70, fontSize: 12),
                        ),
                        TextButton.icon(
                          onPressed: _isLoading ? null : _pickCaFile,
                          icon: const Icon(
                            Icons.upload_file,
                            size: 16,
                            color: Color(0xFF00FFD2),
                          ),
                          label: const Text(
                            'Import CA File',
                            style: TextStyle(
                              color: Color(0xFF00FFD2),
                              fontSize: 12,
                            ),
                          ),
                        ),
                      ],
                    ),
                    TextField(
                      controller: _caPemController,
                      minLines: 3,
                      maxLines: 5,
                      onChanged: _inspectCaPem,
                      style: const TextStyle(
                        color: Colors.white,
                        fontSize: 11,
                        fontFamily: 'monospace',
                      ),
                      decoration: const InputDecoration(
                        hintText: 'Paste -----BEGIN CERTIFICATE----- ...',
                        hintStyle: TextStyle(color: Colors.white30),
                        focusedBorder: OutlineInputBorder(
                          borderSide: BorderSide(color: Color(0xFF00FFD2)),
                        ),
                        enabledBorder: OutlineInputBorder(
                          borderSide: BorderSide(color: Colors.white24),
                        ),
                      ),
                    ),
                    if (_computedFingerprint.isNotEmpty) ...[
                      const SizedBox(height: 8),
                      Text(
                        'Imported CA SHA-256:\n$_computedFingerprint',
                        style: const TextStyle(
                          color: Color(0xFF00FFD2),
                          fontSize: 11,
                          fontFamily: 'monospace',
                        ),
                      ),
                    ],
                    const SizedBox(height: 12),
                    TextField(
                      controller: _expectedFingerprintController,
                      style: const TextStyle(
                        color: Colors.white,
                        fontSize: 12,
                        fontFamily: 'monospace',
                      ),
                      decoration: const InputDecoration(
                        labelText: 'Expected CA SHA-256 Fingerprint (64 hex)',
                        hintText: 'Compare with out-of-band PC fingerprint',
                        hintStyle: TextStyle(color: Colors.white30, fontSize: 11),
                        labelStyle: TextStyle(color: Colors.grey),
                        focusedBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Color(0xFF00FFD2)),
                        ),
                        enabledBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Colors.white24),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 20),
              if (_statusMsg.isNotEmpty) ...[
                Text(
                  _statusMsg,
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    color: _statusMsg.contains('successful')
                        ? const Color(0xFF00FFD2)
                        : Colors.orangeAccent,
                    fontSize: 13,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 16),
              ],
              ElevatedButton(
                onPressed: _isLoading ? null : _handlePairing,
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFF00FFD2),
                  foregroundColor: Colors.black,
                  padding: const EdgeInsets.symmetric(vertical: 14),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(8),
                  ),
                ),
                child: _isLoading
                    ? const SizedBox(
                        height: 20,
                        width: 20,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: Colors.black,
                        ),
                      )
                    : const Text(
                        'Verify & Pair Device',
                        style: TextStyle(fontWeight: FontWeight.bold),
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
