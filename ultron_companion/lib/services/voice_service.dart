import 'dart:convert';
import 'package:permission_handler/permission_handler.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;
import 'package:flutter_tts/flutter_tts.dart';
import 'package:shared_preferences/shared_preferences.dart';

class VoiceService {
  final stt.SpeechToText _speech = stt.SpeechToText();
  final FlutterTts _tts = FlutterTts();
  bool _isSpeechInitialized = false;
  bool _isListening = false;
  bool _isSpeaking = false;
  bool _isWakeUpMode = false;

  bool get isWakeUpMode => _isWakeUpMode;

  Function()? onSpeakingStart;
  Function()? onSpeakingEnd;

  bool get isListening => _isListening;
  bool get isSpeaking => _isSpeaking;

    Future<void> loadWakeUpMode() async {
    final prefs = await SharedPreferences.getInstance();
    _isWakeUpMode = prefs.getBool('wake_up_mode') ?? false;
  }

  Future<void> setWakeUpMode(bool active) async {
    _isWakeUpMode = active;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool('wake_up_mode', active);
    if (!active) {
      await stopListening();
    }
  }

  VoiceService({this.onSpeakingStart, this.onSpeakingEnd}) {
    _initTtsHandlers();
  }

  void _initTtsHandlers() {
    _tts.setStartHandler(() {
      _isSpeaking = true;
      if (onSpeakingStart != null) onSpeakingStart!();
    });

    _tts.setCompletionHandler(() {
      _isSpeaking = false;
      if (onSpeakingEnd != null) onSpeakingEnd!();
    });

    _tts.setErrorHandler((msg) {
      _isSpeaking = false;
      if (onSpeakingEnd != null) onSpeakingEnd!();
    });

    _tts.setCancelHandler(() {
      _isSpeaking = false;
      if (onSpeakingEnd != null) onSpeakingEnd!();
    });
  }

  Future<bool> requestMicrophonePermission() async {
    try {
      if (await Permission.contacts.isDenied) {
        await Permission.contacts.request();
      }
      final status = await Permission.microphone.status;
      if (status.isGranted) return true;
      final res = await Permission.microphone.request();
      return res.isGranted;
    } catch (e) {
      return false;
    }
  }

  /// Automatically configures voice engine, pitch, speech rate & language matching
  Future<void> _configureVoiceForText(String text) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final bool voiceEnabled = prefs.getBool('voice_enabled') ?? true;
      if (!voiceEnabled) return;

      final double userRate = prefs.getDouble('voice_speech_rate') ?? 0.48;
      final String voiceGender = prefs.getString('voice_gender') ?? 'male';
      final double defaultPitch = 1.0;
      final double userPitch = prefs.getDouble('voice_pitch') ?? defaultPitch;

      await _tts.setSpeechRate(userRate);
      await _tts.setVolume(1.0);
      await _tts.setPitch(userPitch);

      // Language Auto-Detection
      final bool hasTamilScript = RegExp(r'[஀-௿]').hasMatch(text);
      final bool hasTanglishWords = RegExp(
        r'(enna|panra|pesitu|iruken|bro|vanakkam|nandri|sollu|aama|illa|seri|vandhu|vanga|poda|vaada|kuduthu|paaru)',
        caseSensitive: false,
      ).hasMatch(text);

      if (hasTamilScript) {
        await _tts.setLanguage("ta-IN");
      } else if (hasTanglishWords) {
        try {
          await _tts.setLanguage("ta-IN");
        } catch (_) {
          await _tts.setLanguage("en-IN");
        }
      } else {
        await _tts.setLanguage("en-US");
      }

      // Configure male voice matching for Android & iOS TTS engines
      final voices = await _tts.getVoices;
      if (voices != null && voices is List) {
        final targetLocale = hasTamilScript ? "ta" : "en";
        final String voiceGender = prefs.getString('voice_gender') ?? 'male';
        
        for (var voice in voices) {
          if (voice is Map) {
            final name = (voice["name"] ?? "").toString().toLowerCase();
            final locale = (voice["locale"] ?? "").toString().toLowerCase();
            
            if (locale.startsWith(targetLocale)) {
              if (voiceGender == 'male') {
                // Known male identifiers across Android Google TTS & Samsung TTS engines
                if (name.contains("male") ||
                    name.contains("man") ||
                    name.contains("guy") ||
                    name.contains("boy") ||
                    name.contains("-b-") ||
                    name.contains("-c-") ||
                    name.contains("-d-") ||
                    name.contains("x-iob") ||
                    name.contains("x-iom") ||
                    name.contains("x-jol") ||
                    name.contains("x-sfg")) {
                  await _tts.setVoice({"name": voice["name"], "locale": voice["locale"]});
                  break;
                }
              } else {
                if (name.contains("female") || name.contains("woman") || name.contains("-a-") || name.contains("x-sfc")) {
                  await _tts.setVoice({"name": voice["name"], "locale": voice["locale"]});
                  break;
                }
              }
            }
          }
        }
      }

      // Enforce pitch setting AFTER voice selection to guarantee deep male voice tone
      await _tts.setPitch(userPitch);
    } catch (_) {}
  }

  Future<bool> initSpeech() async {
    try {
      final permGranted = await requestMicrophonePermission();
      if (!permGranted) return false;

      if (!_isSpeechInitialized) {
        _isSpeechInitialized = await _speech.initialize();
      }
    } catch (_) {}
    return _isSpeechInitialized;
  }

  /// Interrupt support: stops active speech immediately
  Future<void> stop() async {
    try {
      _isSpeaking = false;
      await _tts.stop();
      if (onSpeakingEnd != null) onSpeakingEnd!();
    } catch (_) {}
  }

  Future<void> startListening({required Function(String) onResult}) async {
    // Interrupt ongoing voice playback when user speaks
    await stop();

    final available = await initSpeech();
    if (available) {
      _isListening = true;
      try {
        await _speech.listen(
          onResult: (result) {
            if (result.recognizedWords.isNotEmpty) {
              onResult(result.recognizedWords);
            }
          },
          listenOptions: stt.SpeechListenOptions(
            listenMode: stt.ListenMode.dictation,
            cancelOnError: false,
            partialResults: true,
          ),
        );
      } catch (_) {}
    }
  }

  Future<void> stopListening() async {
    _isListening = false;
    try {
      await _speech.stop();
    } catch (_) {}
  }

  /// Strips raw markdown and filters out internal robotic messages
  String _cleanTextForSpeech(String raw) {
    if (raw.isEmpty) return '';

    final lower = raw.toLowerCase().trim();
    // Do NOT speak raw internal system messages
    if (lower == 'processing request' ||
        lower == 'searching tavily' ||
        lower == 'task completed successfully' ||
        lower == 'command received' ||
        lower == 'initializing system') {
      return '';
    }

    String text = raw;

    // Remove markdown code blocks & JSON objects
    text = text.replaceAll(RegExp(r'```[^`]*```'), '');
    text = text.replaceAll(RegExp(r'\{[^\}]*\}'), '');

    // Remove URLs & markdown links
    text = text.replaceAll(RegExp(r'https?://[^\s]+'), '');
    text = text.replaceAll(RegExp(r'\[([^\]]+)\]\([^\)]+\)'), r'$1');

    // Remove Source: citations
    text = text.replaceAll(RegExp(r'Source:\s*.*$', multiLine: true, caseSensitive: false), '');

    // Remove formatting symbols
    text = text.replaceAll(RegExp(r'[*#_~`>]'), '');

    // Normalize spacing
    text = text.replaceAll(RegExp(r'\s+'), ' ').trim();

    return text;
  }

  Future<void> speak(String text) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final bool voiceEnabled = prefs.getBool('voice_enabled') ?? true;
      if (!voiceEnabled) return;

      // Interrupt support: cancel any active speech output
      await stop();

      final cleanSpeechText = _cleanTextForSpeech(text);
      if (cleanSpeechText.isEmpty) return;

      await _configureVoiceForText(cleanSpeechText);
      await _tts.speak(cleanSpeechText);
    } catch (e) {
      _isSpeaking = false;
      if (onSpeakingEnd != null) onSpeakingEnd!();
    }
  }
}
