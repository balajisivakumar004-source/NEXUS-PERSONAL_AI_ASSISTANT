import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import '../services/voice_service.dart';
import '../services/api_service.dart';
import '../services/nexus_intent_router.dart';
import '../widgets/wave_background.dart';
import 'chat_screen.dart';
import 'home_screen.dart';

class VoiceScreen extends StatefulWidget {
  const VoiceScreen({Key? key}) : super(key: key);

  @override
  State<VoiceScreen> createState() => _VoiceScreenState();
}

class _VoiceScreenState extends State<VoiceScreen> {
  final VoiceService _voiceService = VoiceService();
  final ApiService _apiService = ApiService();

  bool _isListening = false;
  bool _isWakeUpMode = false;
  bool _isProcessing = false;
  String _recognizedText = "Tap mic or enable 'Wake Up Mode'";
  String _aiReply = "";

  @override
  void initState() {
    super.initState();
    _initVoice();
  }

  Future<void> _initVoice() async {
    await _voiceService.initSpeech();
    await _voiceService.loadWakeUpMode();
    if (mounted) {
      setState(() {
        _isWakeUpMode = _voiceService.isWakeUpMode;
      });
      if (_isWakeUpMode) {
        _startWakeUpListening();
      }
    }
  }

  void _startWakeUpListening() async {
    if (!_isWakeUpMode) return;

    setState(() {
      _isListening = true;
      _recognizedText = "🟢 Wake Up Mode Active! Listening for commands...";
    });

    await _voiceService.startListening(
      onResult: (text) async {
        if (!mounted) return;

        setState(() {
          _recognizedText = text;
        });

        // Evaluate intent immediately
        final result = NexusIntentRouter.routeIntent(text);

        if (result.type == NexusIntentType.wakeGreeting) {
          setState(() {
            _aiReply = result.primaryQuery;
            _recognizedText = "👂 Listening... Speak your command!";
          });
          await _voiceService.speak(result.primaryQuery);
          if (_isWakeUpMode && mounted) {
            Future.delayed(const Duration(seconds: 2), () {
              if (_isWakeUpMode && mounted && !_voiceService.isSpeaking) {
                _startWakeUpListening();
              }
            });
          }
          return;
        }

        if (result.type == NexusIntentType.sleepCommand) {
          // Sleep / Take Rest voice command executed!
          await _voiceService.setWakeUpMode(false);
          setState(() {
            _isWakeUpMode = false;
            _isListening = false;
            _aiReply = result.primaryQuery;
            _recognizedText = "😴 NEXUS is resting. Say 'Wake Up NEXUS' to resume.";
          });
          await _voiceService.speak(result.primaryQuery);
          return;
        }

        // Process standard voice task on phone
        _handleVoiceCommand(text);
      },
    );
  }

  Future<void> _handleVoiceCommand(String text) async {
    if (_isProcessing || text.isEmpty) return;
    _isProcessing = true;

    try {
      final res = await _apiService.sendMessage('voice_session', text);
      final reply = res['reply'] ?? 'Done.';

      if (mounted) {
        setState(() {
          _aiReply = reply;
        });
      }

      await _voiceService.speak(reply);
    } catch (_) {
    } finally {
      _isProcessing = false;
      // Auto-restart listening if Wake Up mode is still active
      if (_isWakeUpMode && mounted) {
        Future.delayed(const Duration(seconds: 1), () {
          if (_isWakeUpMode && mounted && !_voiceService.isSpeaking) {
            _startWakeUpListening();
          }
        });
      }
    }
  }

  void _toggleWakeUpMode() async {
    final nextState = !_isWakeUpMode;
    await _voiceService.setWakeUpMode(nextState);

    setState(() {
      _isWakeUpMode = nextState;
    });

    if (nextState) {
      await _voiceService.speak("Wake up mode active. I am listening for your commands.");
      _startWakeUpListening();
    } else {
      await _voiceService.stopListening();
      await _voiceService.speak("Taking rest now.");
      setState(() {
        _isListening = false;
        _recognizedText = "😴 Wake up mode turned off.";
      });
    }
  }

  void _toggleManualListening() async {
    if (_isListening) {
      await _voiceService.stopListening();
      setState(() {
        _isListening = false;
      });
      if (_recognizedText.isNotEmpty && !_recognizedText.contains("Tap mic")) {
        _handleVoiceCommand(_recognizedText);
      }
    } else {
      setState(() {
        _isListening = true;
        _recognizedText = "Listening... Speak now!";
      });
      await _voiceService.startListening(
        onResult: (text) {
          if (mounted) {
            setState(() {
              _recognizedText = text;
            });
          }
        },
      );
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
              // Top Bar with Back Button & Wake-Up Toggle
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 20.0, vertical: 16.0),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Row(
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
                          'Voice Assistant',
                          style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 20, fontWeight: FontWeight.w700),
                        ),
                      ],
                    ),
                    // Wake Up Always-On Switch
                    Row(
                      children: [
                        Text(
                          _isWakeUpMode ? 'Wake-Up ON' : 'Wake-Up OFF',
                          style: GoogleFonts.plusJakartaSans(
                            color: _isWakeUpMode ? const Color(0xFF00F5C4) : Colors.white54,
                            fontSize: 11,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                        Switch(
                          value: _isWakeUpMode,
                          activeColor: const Color(0xFF00F5C4),
                          onChanged: (_) => _toggleWakeUpMode(),
                        ),
                      ],
                    ),
                  ],
                ),
              ),

              // Wake Up Status Banner
              Container(
                margin: const EdgeInsets.symmetric(horizontal: 20, vertical: 6),
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                decoration: BoxDecoration(
                  color: _isWakeUpMode
                      ? const Color(0xFF00F5C4).withOpacity(0.15)
                      : const Color(0xFF161824).withOpacity(0.6),
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(
                    color: _isWakeUpMode ? const Color(0xFF00F5C4).withOpacity(0.5) : Colors.white.withOpacity(0.1),
                  ),
                ),
                child: Row(
                  children: [
                    Icon(
                      _isWakeUpMode ? Icons.bolt : Icons.bedtime,
                      color: _isWakeUpMode ? const Color(0xFF00F5C4) : Colors.white54,
                      size: 18,
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        _isWakeUpMode
                            ? 'Always-On Listening Active. Say "Take Rest" or "Off NEXUS" to stop.'
                            : 'Wake-Up Mode inactive. Tap switch above or mic to activate.',
                        style: GoogleFonts.plusJakartaSans(
                          color: _isWakeUpMode ? const Color(0xFF00F5C4) : Colors.white70,
                          fontSize: 11,
                          fontWeight: FontWeight.w500,
                        ),
                      ),
                    ),
                  ],
                ),
              ),

              Expanded(
                child: Center(
                  child: SingleChildScrollView(
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        GestureDetector(
                          onTap: _toggleManualListening,
                          child: AnimatedContainer(
                            duration: const Duration(milliseconds: 300),
                            width: 130,
                            height: 130,
                            decoration: BoxDecoration(
                              shape: BoxShape.circle,
                              gradient: LinearGradient(
                                colors: _isListening
                                    ? [const Color(0xFFFF5252), const Color(0xFFFF7A00)]
                                    : [const Color(0xFF2E1A47), const Color(0xFF0F5068), const Color(0xFF00BFA5)],
                                begin: Alignment.topLeft,
                                end: Alignment.bottomRight,
                              ),
                              border: Border.all(
                                color: _isListening ? const Color(0xFFFF5252) : const Color(0xFF00F5C4),
                                width: 3,
                              ),
                              boxShadow: [
                                BoxShadow(
                                  color: (_isListening ? const Color(0xFFFF5252) : const Color(0xFF00F5C4)).withOpacity(0.5),
                                  blurRadius: 35,
                                  spreadRadius: 5,
                                ),
                              ],
                            ),
                            child: Icon(
                              _isListening ? Icons.mic : Icons.mic_none,
                              color: Colors.white,
                              size: 52,
                            ),
                          ),
                        ),
                        const SizedBox(height: 24),
                        Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 24.0),
                          child: Text(
                            _recognizedText,
                            textAlign: TextAlign.center,
                            style: GoogleFonts.plusJakartaSans(
                              color: Colors.white,
                              fontSize: 15,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ),
                        if (_aiReply.isNotEmpty) ...[
                          const SizedBox(height: 16),
                          Container(
                            margin: const EdgeInsets.symmetric(horizontal: 24),
                            padding: const EdgeInsets.all(14),
                            decoration: BoxDecoration(
                              color: const Color(0xFF141624).withOpacity(0.8),
                              borderRadius: BorderRadius.circular(16),
                              border: Border.all(color: const Color(0xFF00F5C4).withOpacity(0.3)),
                            ),
                            child: Text(
                              _aiReply,
                              textAlign: TextAlign.center,
                              style: GoogleFonts.plusJakartaSans(color: const Color(0xFF00F5C4), fontSize: 13),
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
