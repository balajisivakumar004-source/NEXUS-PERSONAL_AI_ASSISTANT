import 'package:flutter/material.dart';
import '../services/api_service.dart';
import '../services/auth_service.dart';

class PairingScreen extends StatefulWidget {
  const PairingScreen({Key? key}) : super(key: key);

  @override
  State<PairingScreen> createState() => _PairingScreenState();
}

class _PairingScreenState extends State<PairingScreen> {
  final _ipController = TextEditingController();
  final _portController = TextEditingController(text: '3001');
  final _codeController = TextEditingController();
  final _apiService = ApiService();
  final _authService = AuthService();

  bool _isLoading = false;
  String _statusMsg = '';

  Future<void> _handlePairing() async {
    final ip = _ipController.text.trim();
    final port = _portController.text.trim();
    final code = _codeController.text.trim();

    if (ip.isEmpty || port.isEmpty || code.isEmpty) {
      setState(() {
        _statusMsg = 'Please fill in all pairing details.';
      });
      return;
    }

    setState(() {
      _isLoading = true;
      _statusMsg = 'Verifying pairing code...';
    });

    try {
      final res = await _apiService.pairDevice(ip, port, code);
      final token = res['token'];
      if (token != null && token.isNotEmpty) {
        await _authService.savePairingData(ip, port, token);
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
    } catch (e) {
      setState(() {
        _statusMsg = 'Pairing failed: ${e.toString()}';
      });
    } finally {
      setState(() {
        _isLoading = false;
      });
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
              // Logo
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
                'Enter pairing details to connect with Host PC',
                textAlign: TextAlign.center,
                style: TextStyle(
                  color: Colors.grey,
                  fontSize: 12,
                ),
              ),
              const SizedBox(height: 32),
              
              // Inputs Card
              Container(
                padding: const EdgeInsets.all(20.0),
                decoration: BoxDecoration(
                  color: const Color(0xFF1B182E),
                  border: Border.all(color: Colors.white10),
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Column(
                  children: [
                    TextField(
                      controller: _ipController,
                      style: const TextStyle(color: Colors.white),
                      decoration: const InputDecoration(
                        labelText: 'PC IP Address',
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
                    TextField(
                      controller: _portController,
                      style: const TextStyle(color: Colors.white),
                      keyboardType: TextInputType.number,
                      decoration: const InputDecoration(
                        labelText: 'PC Bridge Port',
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
                  ],
                ),
              ),
              const SizedBox(height: 24),

              // Status message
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

              // Button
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
