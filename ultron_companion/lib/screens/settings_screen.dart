import '../services/system_health_service.dart';
import '../services/tavily_search_service.dart';
import 'dart:async';
import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../services/api_service.dart';
import '../services/auth_service.dart';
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
  String _hostPort = '3001';
  final _apiKeyController = TextEditingController();
  String _savedApiKey = '';
  bool _voiceEnabled = true;
  double _speechRate = 0.48;
  String _maskedTavilyKey = 'Not configured';
  String _voiceGender = 'male';

  @override
  void initState() {
    super.initState();
    _loadSettings();
  }

  Future<void> _loadSettings() async {
    final ip = await _authService.getPairedIp() ?? '-';
    final port = await _authService.getPairedPort();
    final prefs = await SharedPreferences.getInstance();
    final key = prefs.getString('gemini_api_key') ?? '';
    final tavKey = await TavilySearchService.getApiKey();
    final bool vEnabled = prefs.getBool('voice_enabled') ?? true;
    final double sRate = prefs.getDouble('voice_speech_rate') ?? 0.48;

    setState(() {
      _hostIp = ip;
      _hostPort = port;
      _savedApiKey = key;
      _maskedTavilyKey = SystemHealthService.maskKey(tavKey);
      _voiceEnabled = vEnabled;
      _speechRate = sRate;
      _voiceGender = prefs.getString('voice_gender') ?? 'male';
    });
  }

  Future<void> _handleSaveApiKey() async {
    _apiKeyController.text = _savedApiKey;
    final newKey = await showDialog<String>(
      context: context,
      builder: (c) => AlertDialog(
        backgroundColor: const Color(0xFF161824),
        title: Text('Google AI Studio API Key', style: GoogleFonts.plusJakartaSans(color: Colors.white, fontWeight: FontWeight.bold)),
        content: TextField(
          controller: _apiKeyController,
          style: GoogleFonts.plusJakartaSans(color: Colors.white),
          decoration: InputDecoration(
            hintText: 'Enter your Gemini API key (AIzaSy...)',
            hintStyle: GoogleFonts.plusJakartaSans(color: Colors.white38),
            enabledBorder: const UnderlineInputBorder(borderSide: BorderSide(color: Color(0xFF00FFD2))),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(null),
            child: Text('Cancel', style: GoogleFonts.plusJakartaSans(color: Colors.white60)),
          ),
          TextButton(
            onPressed: () => Navigator.of(context).pop(_apiKeyController.text.trim()),
            child: Text('Save', style: GoogleFonts.plusJakartaSans(color: const Color(0xFF00FFD2), fontWeight: FontWeight.bold)),
          ),
        ],
      ),
    );

    if (newKey != null) {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString('gemini_api_key', newKey);
      setState(() {
        _savedApiKey = newKey;
      });
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Google AI Studio API Key saved successfully!'),
          backgroundColor: Color(0xFF10B981),
        ),
      );
    }
  }

  Future<void> _handleUnpair() async {
    final confirm = await showDialog<bool>(
          context: context,
          builder: (c) => AlertDialog(
            backgroundColor: const Color(0xFF161824),
            title: Text('Unpair Device?', style: GoogleFonts.plusJakartaSans(color: Colors.white, fontWeight: FontWeight.bold)),
            content: Text(
              'This will revoke paired authorization access and clear host settings.',
              style: GoogleFonts.plusJakartaSans(color: Colors.white70),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(context).pop(false),
                child: Text('Cancel', style: GoogleFonts.plusJakartaSans(color: Colors.white60)),
              ),
              TextButton(
                onPressed: () => Navigator.of(context).pop(true),
                child: Text('Unpair', style: GoogleFonts.plusJakartaSans(color: const Color(0xFFEF4444), fontWeight: FontWeight.bold)),
              ),
            ],
          ),
        ) ??
        false;

    if (confirm) {
      await _authService.clearPairingData();
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Device unpaired.')),
      );
      Navigator.pushNamedAndRemoveUntil(context, '/', (route) => false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.transparent,
      body: WaveBackgroundWrapper(
        activeIndex: 0,
        child: SafeArea(
          child: Column(
            children: [
              // Top Bar with Back Button
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 20.0, vertical: 16.0),
                child: Row(
                  children: [
                    Container(
                      width: 40,
                      height: 40,
                      decoration: BoxDecoration(
                        color: const Color(0xFF161824).withOpacity(0.65),
                        shape: BoxShape.circle,
                        border: Border.all(color: Colors.white.withOpacity(0.12)),
                      ),
                      child: IconButton(
                        icon: const Icon(Icons.arrow_back, color: Colors.white, size: 20),
                        onPressed: () {
                          if (Navigator.canPop(context)) {
                            Navigator.pop(context);
                          } else {
                            Navigator.pushReplacement(
                              context,
                              MaterialPageRoute(builder: (c) => const HomeScreen()),
                            );
                          }
                        },
                      ),
                    ),
                    const SizedBox(width: 14),
                    Text(
                      'Settings',
                      style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 20, fontWeight: FontWeight.w700),
                    ),
                  ],
                ),
              ),

              // Settings Items List
              Expanded(
                child: ListView(
                  padding: const EdgeInsets.symmetric(horizontal: 20.0),
                  children: [
                    _buildSectionHeader('HOST PAIRING & SYNC'),
                    _buildTile('Host IP', _hostIp, Icons.computer),
                    _buildTile('Port', _hostPort, Icons.numbers),
                    _buildSectionHeader('VOICE OUTPUT & ENGINE (STEP 3)'),
                    Container(
                      margin: const EdgeInsets.only(bottom: 8),
                      decoration: BoxDecoration(
                        color: const Color(0xFF141624).withOpacity(0.5),
                        borderRadius: BorderRadius.circular(16),
                        border: Border.all(color: Colors.white.withOpacity(0.06)),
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
                        secondary: const Icon(Icons.record_voice_over, color: Colors.white70, size: 20),
                        title: Text('Voice Output', style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 14)),
                        subtitle: Text('Human-like TTS speech playback', style: GoogleFonts.plusJakartaSans(color: Colors.white38, fontSize: 12)),
                      ),
                    ),
                    _buildTile(
                      'Voice Speech Speed',
                      _speechRate <= 0.45 ? 'Slow' : (_speechRate >= 0.55 ? 'Fast' : 'Normal (0.48)'),
                      Icons.speed,
                      onTap: () async {
                        final prefs = await SharedPreferences.getInstance();
                        double newRate = 0.48;
                        if (_speechRate == 0.48) newRate = 0.55;
                        else if (_speechRate == 0.55) newRate = 0.40;
                        else newRate = 0.48;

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
                    _buildSectionHeader('SYSTEM HEALTH & APIS (STEP 6)'),
                    _buildTile(
                      'Google Gemini API Key',
                      _savedApiKey.isNotEmpty ? SystemHealthService.maskKey(_savedApiKey) : 'Not configured',
                      Icons.key,
                      onTap: _handleSaveApiKey,
                    ),
                    _buildTile(
                      'Tavily Web Search API Key',
                      _maskedTavilyKey,
                      Icons.search,
                      onTap: () async {
                        final controller = TextEditingController();
                        final newKey = await showDialog<String>(
                          context: context,
                          builder: (c) => AlertDialog(
                            backgroundColor: const Color(0xFF161824),
                            title: Text('Tavily Search API Key', style: GoogleFonts.plusJakartaSans(color: Colors.white, fontWeight: FontWeight.bold)),
                            content: TextField(
                              controller: controller,
                              style: GoogleFonts.plusJakartaSans(color: Colors.white),
                              decoration: InputDecoration(
                                hintText: 'Enter Tavily Key (tvly-...)',
                                hintStyle: GoogleFonts.plusJakartaSans(color: Colors.white38),
                                enabledBorder: const UnderlineInputBorder(borderSide: BorderSide(color: Color(0xFF00FFD2))),
                              ),
                            ),
                            actions: [
                              TextButton(onPressed: () => Navigator.of(context).pop(null), child: Text('Cancel', style: GoogleFonts.plusJakartaSans(color: Colors.white60))),
                              TextButton(
                                onPressed: () => Navigator.of(context).pop(controller.text.trim()),
                                child: Text('Save', style: GoogleFonts.plusJakartaSans(color: const Color(0xFF00FFD2), fontWeight: FontWeight.bold)),
                              ),
                            ],
                          ),
                        );
                        if (newKey != null && newKey.isNotEmpty) {
                          await TavilySearchService.setApiKey(newKey);
                          setState(() {
                            _maskedTavilyKey = SystemHealthService.maskKey(newKey);
                          });
                        }
                      },
                    ),
                    _buildSectionHeader('DANGER ZONE'),
                    ListTile(
                      onTap: _handleUnpair,
                      leading: const Icon(Icons.link_off, color: Color(0xFFEF4444)),
                      title: Text('Unpair Device', style: GoogleFonts.plusJakartaSans(color: const Color(0xFFEF4444), fontWeight: FontWeight.w600)),
                      subtitle: Text('Remove authorization key', style: GoogleFonts.plusJakartaSans(color: Colors.white38, fontSize: 12)),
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
        style: GoogleFonts.plusJakartaSans(color: const Color(0xFF00F5C4), fontSize: 11, fontWeight: FontWeight.bold, letterSpacing: 0.8),
      ),
    );
  }

  Widget _buildTile(String title, String value, IconData icon, {VoidCallback? onTap}) {
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      decoration: BoxDecoration(
        color: const Color(0xFF141624).withOpacity(0.5),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white.withOpacity(0.06)),
      ),
      child: ListTile(
        onTap: onTap,
        leading: Icon(icon, color: Colors.white70, size: 20),
        title: Text(title, style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 14)),
        trailing: Text(value, style: GoogleFonts.plusJakartaSans(color: const Color(0xFF00F5C4), fontSize: 13, fontWeight: FontWeight.w500)),
      ),
    );
  }
}
