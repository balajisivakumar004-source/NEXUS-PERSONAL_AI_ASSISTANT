import 'dart:async';

import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../services/api_service.dart';
import '../services/auth_service.dart';
import '../services/system_health_service.dart';
import '../widgets/wave_background.dart';
import 'home_screen.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({Key? key}) : super(key: key);

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  final _apiService = ApiService();
  final _authService = AuthService();

  String _hostIp = '-';
  String _apiPort = AuthService.defaultApiPort;
  String _bridgePort = AuthService.defaultBridgePort;
  String _caFingerprint = 'Not configured';
  bool _voiceEnabled = true;
  double _speechRate = 0.48;

  @override
  void initState() {
    super.initState();
    _loadSettings();
  }

  Future<void> _loadSettings() async {
    final health = await SystemHealthService.checkHealth(
      authService: _authService,
    );
    final prefs = await SharedPreferences.getInstance();
    final bool vEnabled = prefs.getBool('voice_enabled') ?? true;
    final double sRate = prefs.getDouble('voice_speech_rate') ?? 0.48;

    if (!mounted) return;
    setState(() {
      _hostIp = health.pairedPcIp;
      _apiPort = health.apiPort;
      _bridgePort = health.bridgePort;
      _caFingerprint = health.caFingerprint;
      _voiceEnabled = vEnabled;
      _speechRate = sRate;
    });
  }

  Future<void> _handleReplaceCa() async {
    final confirm = await showDialog<bool>(
          context: context,
          builder: (c) => AlertDialog(
            backgroundColor: const Color(0xFF161824),
            title: Text(
              'Replace Trusted CA?',
              style: GoogleFonts.plusJakartaSans(
                color: Colors.white,
                fontWeight: FontWeight.bold,
              ),
            ),
            content: Text(
              'This will revoke your current pairing token and open the pairing screen to import and confirm a new Root CA.',
              style: GoogleFonts.plusJakartaSans(color: Colors.white70),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(c).pop(false),
                child: Text(
                  'Cancel',
                  style: GoogleFonts.plusJakartaSans(color: Colors.white60),
                ),
              ),
              TextButton(
                onPressed: () => Navigator.of(c).pop(true),
                child: Text(
                  'Continue',
                  style: GoogleFonts.plusJakartaSans(
                    color: const Color(0xFF00FFD2),
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ],
          ),
        ) ??
        false;

    if (confirm) {
      await _apiService.revokeToken();
      await _authService.clearPairingData();
      if (!mounted) return;
      Navigator.pushNamedAndRemoveUntil(context, '/pairing', (route) => false);
    }
  }

  Future<void> _handleUnpair() async {
    final confirm = await showDialog<bool>(
          context: context,
          builder: (c) => AlertDialog(
            backgroundColor: const Color(0xFF161824),
            title: Text(
              'Unpair Device?',
              style: GoogleFonts.plusJakartaSans(
                color: Colors.white,
                fontWeight: FontWeight.bold,
              ),
            ),
            content: Text(
              'This will revoke paired authorization access and clear host settings.',
              style: GoogleFonts.plusJakartaSans(color: Colors.white70),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(c).pop(false),
                child: Text(
                  'Cancel',
                  style: GoogleFonts.plusJakartaSans(color: Colors.white60),
                ),
              ),
              TextButton(
                onPressed: () => Navigator.of(c).pop(true),
                child: Text(
                  'Unpair',
                  style: GoogleFonts.plusJakartaSans(
                    color: const Color(0xFFEF4444),
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ],
          ),
        ) ??
        false;

    if (confirm) {
      await _apiService.revokeToken();
      await _authService.clearPairingData();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Device unpaired.')),
      );
      Navigator.pushNamedAndRemoveUntil(context, '/', (route) => false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final shortFingerprint = _caFingerprint.length == 64
        ? '${_caFingerprint.substring(0, 12)}...${_caFingerprint.substring(52)}'
        : _caFingerprint;

    return Scaffold(
      backgroundColor: Colors.transparent,
      body: WaveBackgroundWrapper(
        activeIndex: 0,
        child: SafeArea(
          child: Column(
            children: [
              Padding(
                padding:
                    const EdgeInsets.symmetric(horizontal: 20.0, vertical: 16.0),
                child: Row(
                  children: [
                    Container(
                      width: 40,
                      height: 40,
                      decoration: BoxDecoration(
                        color: const Color(0xFF161824).withValues(alpha: 0.65),
                        shape: BoxShape.circle,
                        border: Border.all(
                          color: Colors.white.withValues(alpha: 0.12),
                        ),
                      ),
                      child: IconButton(
                        icon: const Icon(
                          Icons.arrow_back,
                          color: Colors.white,
                          size: 20,
                        ),
                        onPressed: () {
                          if (Navigator.canPop(context)) {
                            Navigator.pop(context);
                          } else {
                            Navigator.pushReplacement(
                              context,
                              MaterialPageRoute(
                                builder: (c) => const HomeScreen(),
                              ),
                            );
                          }
                        },
                      ),
                    ),
                    const SizedBox(width: 14),
                    Text(
                      'Settings',
                      style: GoogleFonts.plusJakartaSans(
                        color: Colors.white,
                        fontSize: 20,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: ListView(
                  padding: const EdgeInsets.symmetric(horizontal: 20.0),
                  children: [
                    _buildSectionHeader('HOST PAIRING & DUAL-PORT TLS'),
                    _buildTile('Host IP', _hostIp, Icons.computer),
                    _buildTile('API Port (HTTPS)', _apiPort, Icons.cloud_done),
                    _buildTile(
                      'Bridge Port (HTTPS)',
                      _bridgePort,
                      Icons.settings_ethernet,
                    ),
                    _buildTile(
                      'Trusted CA SHA-256',
                      shortFingerprint,
                      Icons.verified_user,
                      onTap: _handleReplaceCa,
                    ),
                    _buildSectionHeader('VOICE OUTPUT & ENGINE (STEP 3)'),
                    Container(
                      margin: const EdgeInsets.only(bottom: 8),
                      decoration: BoxDecoration(
                        color: const Color(0xFF141624).withValues(alpha: 0.5),
                        borderRadius: BorderRadius.circular(16),
                        border: Border.all(
                          color: Colors.white.withValues(alpha: 0.06),
                        ),
                      ),
                      child: SwitchListTile(
                        value: _voiceEnabled,
                        activeColor: const Color(0xFF00F5C4),
                        onChanged: (val) async {
                          final prefs = await SharedPreferences.getInstance();
                          await prefs.setBool('voice_enabled', val);
                          setState(() {
                            _voiceEnabled = val;
                          });
                        },
                        secondary: const Icon(
                          Icons.record_voice_over,
                          color: Colors.white70,
                          size: 20,
                        ),
                        title: Text(
                          'Voice Output',
                          style: GoogleFonts.plusJakartaSans(
                            color: Colors.white,
                            fontSize: 14,
                          ),
                        ),
                        subtitle: Text(
                          'Human-like TTS speech playback',
                          style: GoogleFonts.plusJakartaSans(
                            color: Colors.white38,
                            fontSize: 12,
                          ),
                        ),
                      ),
                    ),
                    _buildTile(
                      'Voice Speech Speed',
                      _speechRate <= 0.45
                          ? 'Slow'
                          : (_speechRate >= 0.55 ? 'Fast' : 'Normal (0.48)'),
                      Icons.speed,
                      onTap: () async {
                        final prefs = await SharedPreferences.getInstance();
                        double newRate = 0.48;
                        if (_speechRate == 0.48) {
                          newRate = 0.55;
                        } else if (_speechRate == 0.55) {
                          newRate = 0.40;
                        } else {
                          newRate = 0.48;
                        }

                        await prefs.setDouble('voice_speech_rate', newRate);
                        setState(() {
                          _speechRate = newRate;
                        });
                      },
                    ),
                    _buildTile(
                      'Voice Language Mode',
                      'Automatic (EN / TA / Tanglish)',
                      Icons.translate,
                    ),
                    _buildSectionHeader('BACKEND ROUTING POLICY'),
                    _buildTile(
                      'AI & Web Search',
                      'NEXUS Backend Only (HTTPS)',
                      Icons.shield,
                    ),
                    _buildSectionHeader('DANGER ZONE'),
                    ListTile(
                      onTap: _handleUnpair,
                      leading: const Icon(
                        Icons.link_off,
                        color: Color(0xFFEF4444),
                      ),
                      title: Text(
                        'Unpair Device',
                        style: GoogleFonts.plusJakartaSans(
                          color: const Color(0xFFEF4444),
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      subtitle: Text(
                        'Revoke token and clear pairing metadata',
                        style: GoogleFonts.plusJakartaSans(
                          color: Colors.white38,
                          fontSize: 12,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildSectionHeader(String title) {
    return Padding(
      padding: const EdgeInsets.only(top: 18, bottom: 8),
      child: Text(
        title,
        style: GoogleFonts.plusJakartaSans(
          color: const Color(0xFF00F5C4),
          fontSize: 11,
          fontWeight: FontWeight.bold,
          letterSpacing: 0.8,
        ),
      ),
    );
  }

  Widget _buildTile(
    String title,
    String value,
    IconData icon, {
    VoidCallback? onTap,
  }) {
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      decoration: BoxDecoration(
        color: const Color(0xFF141624).withValues(alpha: 0.5),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white.withValues(alpha: 0.06)),
      ),
      child: ListTile(
        onTap: onTap,
        leading: Icon(icon, color: Colors.white70, size: 20),
        title: Text(
          title,
          style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 14),
        ),
        trailing: Text(
          value,
          style: GoogleFonts.plusJakartaSans(
            color: const Color(0xFF00F5C4),
            fontSize: 13,
            fontWeight: FontWeight.w500,
          ),
        ),
      ),
    );
  }
}
