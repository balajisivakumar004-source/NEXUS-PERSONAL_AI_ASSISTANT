import '../services/auth_service.dart';
import '../services/secure_http_client.dart';
import 'package:image_picker/image_picker.dart';
import 'package:file_picker/file_picker.dart';
import 'dart:io';
import '../widgets/wave_background.dart';
import 'home_screen.dart';
import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:intl/intl.dart';
import '../models/message.dart';
import 'package:flutter/services.dart';
import '../services/api_service.dart';
import '../services/voice_service.dart';
import '../services/ocr_service.dart';

class ChatScreen extends StatefulWidget {
  final String? sessionId;
  final String? initialQuery;
  const ChatScreen({Key? key, this.sessionId, this.initialQuery}) : super(key: key);

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final _apiService = ApiService();
  final _voiceService = VoiceService();
  final _ocrService = OCRService();
  final _inputController = TextEditingController();
  final _searchController = TextEditingController();
  final _scrollController = ScrollController();
  late String _sessionId;

  List<Message> _messages = [];
  List<Message> _filteredMessages = [];
  bool _isLoading = false;
  bool _isSending = false;

  String? _attachedFilePath;
  String? _attachedFileName;
  String _attachedFileType = ''; // 'image', 'document'
  bool _isOcrProcessing = false;
  String? _extractedOcrText;
  String? _ocrStatusMessage;


  // Voice Interaction states: IDLE, LISTENING, PROCESSING, SPEAKING, ERROR
  String _voiceState = 'IDLE'; 
  String _voiceRecognizedText = 'Tap microphone to speak';
  String _ultronState = 'OFFLINE';
  String _gmailEmail = '';
  Timer? _refreshTimer;

  @override
  void initState() {
    super.initState();
    _sessionId = widget.sessionId ?? 'default_session';
    _loadGmailAccount();
    _fetchHistory();
    _refreshConnectionStatus();
    _voiceService.initSpeech();
    if (widget.initialQuery != null && widget.initialQuery!.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        _inputController.text = widget.initialQuery!;
        _handleSendMessage();
      });
    }
    _refreshTimer = Timer.periodic(const Duration(seconds: 4), (_) {
      _fetchHistory(silent: true);
      _refreshConnectionStatus();
    });
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    _inputController.dispose();
    _searchController.dispose();
    _scrollController.dispose();
    _ocrService.dispose();
    super.dispose();
  }

  List<Message> _normalizeAndDeduplicate(List<Message> list) {
    final seenIds = <String>{};
    final seenKeys = <String>{};
    final result = <Message>[];
    for (final m in list) {
      final clean = m.content.trim();
      if (clean.isEmpty) continue;
      final dedupKey = '${m.sender}_$clean';
      if (m.id.isNotEmpty && seenIds.contains(m.id)) continue;
      if (seenKeys.contains(dedupKey)) continue;

      if (m.id.isNotEmpty) seenIds.add(m.id);
      seenKeys.add(dedupKey);
      result.add(m);
    }
    return result;
  }

  bool _addMessage(Message msg) {
    final clean = msg.content.trim();
    if (clean.isEmpty) return false;
    final exists = _messages.any((m) =>
      (msg.id.isNotEmpty && m.id == msg.id) ||
      (m.sender == msg.sender && m.content.trim() == clean &&
       (m.timestamp - msg.timestamp).abs() < 4000)
    );
    if (exists) return false;
    _messages.add(msg);
    _filterMessages();
    return true;
  }

  void _handleSecurityRedirectToPairing(String message) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(message),
        backgroundColor: const Color(0xFFEF4444),
      ),
    );
    Navigator.pushNamedAndRemoveUntil(context, '/pairing', (route) => false);
  }

  Future<void> _fetchHistory({bool silent = false}) async {
    if (!silent) {
      setState(() {
        _isLoading = true;
      });
    }

    try {
      final history = await _apiService.fetchHistory(sessionId: _sessionId);
      if (mounted) {
        setState(() {
          _messages = _normalizeAndDeduplicate(history);
          _filterMessages();
        });
        if (!silent) {
          _scrollToBottom();
        }
      }
    } on AuthUnauthorizedException catch (e) {
      if (mounted) {
        _handleSecurityRedirectToPairing(e.message);
      }
    } on TokenMigrationException catch (e) {
      if (mounted) {
        _handleSecurityRedirectToPairing(e.message);
      }
    } catch (_) {
      // Quietly ignore network failures in background polls
    } finally {
      if (mounted && !silent) {
        setState(() {
          _isLoading = false;
        });
      }
    }
  }

  
  void _showAttachmentOptionsModal() {
    showModalBottomSheet(
      context: context,
      backgroundColor: const Color(0xFF171426),
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (context) {
        return Container(
          padding: const EdgeInsets.all(20),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: 40,
                height: 4,
                decoration: BoxDecoration(
                  color: Colors.white24,
                  borderRadius: BorderRadius.circular(10),
                ),
              ),
              const SizedBox(height: 16),
              Row(
                children: [
                  const Icon(Icons.attach_file, color: Color(0xFF00F5C4), size: 22),
                  const SizedBox(width: 8),
                  Text(
                    'Attach File or Image',
                    style: GoogleFonts.plusJakartaSans(
                      color: Colors.white,
                      fontSize: 16,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 18),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceAround,
                children: [
                  _buildAttachmentOptionItem(
                    icon: Icons.camera_alt_outlined,
                    color: const Color(0xFF00F5C4),
                    label: 'Camera',
                    onTap: () async {
                      Navigator.pop(context);
                      try {
                        final picker = ImagePicker();
                        final photo = await picker.pickImage(source: ImageSource.camera);
                        if (photo != null) {
                          _processImageForOcr(photo.path, photo.name);
                        }
                      } catch (e) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(
                            content: Text('Camera access failed: ${e.toString()}'),
                            backgroundColor: const Color(0xFFEF4444),
                          ),
                        );
                      }
                    },
                  ),
                  _buildAttachmentOptionItem(
                    icon: Icons.photo_library_outlined,
                    color: const Color(0xFFFF5252),
                    label: 'Gallery',
                    onTap: () async {
                      Navigator.pop(context);
                      try {
                        final picker = ImagePicker();
                        final image = await picker.pickImage(source: ImageSource.gallery);
                        if (image != null) {
                          _processImageForOcr(image.path, image.name);
                        }
                      } catch (e) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(
                            content: Text('Gallery access failed: ${e.toString()}'),
                            backgroundColor: const Color(0xFFEF4444),
                          ),
                        );
                      }
                    },
                  ),
                  _buildAttachmentOptionItem(
                    icon: Icons.insert_drive_file_outlined,
                    color: const Color(0xFF8A2387),
                    label: 'Document',
                    onTap: () async {
                      Navigator.pop(context);
                      try {
                        final picker = ImagePicker();
                        final file = await picker.pickMedia();
                        if (file != null) {
                          final lower = file.name.toLowerCase();
                          if (lower.endsWith('.jpg') || lower.endsWith('.jpeg') || lower.endsWith('.png') || lower.endsWith('.webp')) {
                            _processImageForOcr(file.path, file.name);
                          } else {
                            setState(() {
                              _attachedFilePath = file.path;
                              _attachedFileName = file.name;
                              _attachedFileType = 'document';
                              _extractedOcrText = null;
                              _ocrStatusMessage = null;
                            });
                          }
                        }
                      } catch (e) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(
                            content: Text('File access failed: ${e.toString()}'),
                            backgroundColor: const Color(0xFFEF4444),
                          ),
                        );
                      }
                    },
                  ),
                ],
              ),
              const SizedBox(height: 16),
            ],
          ),
        );
      },
    );
  }

  Future<void> _processImageForOcr(String imagePath, String fileName) async {
    setState(() {
      _attachedFilePath = imagePath;
      _attachedFileName = fileName;
      _attachedFileType = 'image';
      _isOcrProcessing = true;
      _ocrStatusMessage = 'Reading image...';
      _extractedOcrText = null;
    });

    try {
      final res = await _ocrService.processImagePath(imagePath);
      if (mounted) {
        setState(() {
          _isOcrProcessing = false;
          if (res.success && res.hasText) {
            _extractedOcrText = res.text;
            _ocrStatusMessage = '✓ Text detected';
          } else if (res.success && !res.hasText) {
            _extractedOcrText = '[NO_TEXT_FOUND]';
            _ocrStatusMessage = 'No text detected';
          } else {
            _extractedOcrText = null;
            _ocrStatusMessage = 'OCR unreadable';
          }
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _isOcrProcessing = false;
          _extractedOcrText = null;
          _ocrStatusMessage = 'OCR error';
        });
      }
    }
  }

  Widget _buildAttachmentOptionItem({
    required IconData icon,
    required Color color,
    required String label,
    required VoidCallback onTap,
  }) {
    return GestureDetector(
      onTap: onTap,
      child: Column(
        children: [
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: color.withOpacity(0.18),
              shape: BoxShape.circle,
              border: Border.all(color: color.withOpacity(0.4)),
            ),
            child: Icon(icon, color: color, size: 24),
          ),
          const SizedBox(height: 8),
          Text(
            label,
            style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 12, fontWeight: FontWeight.w600),
          ),
        ],
      ),
    );
  }

  
  Future<void> _loadGmailAccount() async {
    final auth = AuthService();
    final email = await auth.getGmailEmail();
    if (mounted) {
      setState(() {
        _gmailEmail = email ?? '';
      });
    }
  }

  void _filterMessages() {
    final query = _searchController.text.toLowerCase().trim();
    if (query.isEmpty) {
      setState(() {
        _filteredMessages = List.from(_messages);
      });
    } else {
      setState(() {
        _filteredMessages = _messages
            .where((m) => m.content.toLowerCase().contains(query))
            .toList();
      });
    }
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _handleSendMessage({bool isVoice = false}) async {
    if (_isSending) return;

    String text = _inputController.text.trim();
    if (text.isEmpty && _attachedFilePath == null) return;
    if (text.isEmpty && _attachedFilePath != null) {
      text = "What does this image say?";
    }

    final attachedName = _attachedFileName;
    final ocrTextToSend = _extractedOcrText;
    final reqId = 'req-${DateTime.now().millisecondsSinceEpoch}';
    final msgId = 'msg-user-$reqId';

    _inputController.clear();
    setState(() {
      _attachedFilePath = null;
      _attachedFileName = null;
      _attachedFileType = '';
      _extractedOcrText = null;
      _ocrStatusMessage = null;
      _isSending = true;
      if (isVoice) {
        _voiceState = 'PROCESSING';
        _voiceRecognizedText = 'Processing speech input...';
      }
    });

    final userMsg = Message(
      id: msgId,
      conversationId: _sessionId,
      userId: 'authenticated_user',
      deviceId: 'phone',
      sender: 'user',
      content: attachedName != null ? '[Attached: $attachedName]\n$text' : text,
      timestamp: DateTime.now().millisecondsSinceEpoch,
      messageType: 'text',
      syncStatus: 'pending',
    );

    setState(() {
      _addMessage(userMsg);
    });
    _scrollToBottom();

    try {
      final res = await _apiService.sendMessage(
        text,
        msgId,
        sessionId: _sessionId,
        conversationHistory: _messages,
        ocrText: ocrTextToSend,
      );
      final replyText = res['reply'] ?? '';
      final assistantMsgId = res['assistantMessageId'] ?? 'msg-ai-$reqId';
      
      final aiMsg = Message(
        id: assistantMsgId,
        conversationId: _sessionId,
        userId: 'nexus_ai',
        deviceId: 'phone',
        sender: 'assistant',
        content: replyText,
        timestamp: DateTime.now().millisecondsSinceEpoch,
        messageType: 'text',
        syncStatus: 'completed',
      );

      setState(() {
        _addMessage(aiMsg);
      });
      _scrollToBottom();

      if (isVoice) {
        setState(() {
          _voiceState = 'SPEAKING';
          _voiceRecognizedText = replyText;
        });
      }

      if (replyText.isNotEmpty) {
        await _voiceService.speak(replyText);
      }

      if (isVoice) {
        await Future.delayed(const Duration(seconds: 3));
        if (mounted) {
          setState(() {
            _voiceState = 'IDLE';
            _voiceRecognizedText = 'Tap microphone to speak';
          });
        }
      }
    } catch (e) {
      if (isVoice) {
        setState(() {
          _voiceState = 'ERROR';
          _voiceRecognizedText = "Sorry, I couldn't connect to my AI brain.";
        });
        Future.delayed(const Duration(seconds: 3)).then((_) {
          if (mounted) {
            setState(() {
              _voiceState = 'IDLE';
              _voiceRecognizedText = 'Tap microphone to speak';
            });
          }
        });
      }

      if (e is AuthUnauthorizedException || e is TokenMigrationException) {
        if (mounted) {
          _handleSecurityRedirectToPairing(
            e is NexusClientException ? e.message : 'Session expired; please re-pair.',
          );
        }
        return;
      }

      final errorMsg = e is NexusClientException
          ? e.message
          : 'Request failed. Please check your NEXUS backend connection.';
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(errorMsg),
            backgroundColor: const Color(0xFFEF4444),
            action: SnackBarAction(
              label: 'Retry',
              textColor: Colors.white,
              onPressed: () {
                _inputController.text = text;
                _handleSendMessage(isVoice: isVoice);
              },
            ),
          ),
        );
      }
    } finally {
      if (mounted) {
        setState(() {
          _isSending = false;
        });
      }
    }
  }

  Future<void> _handleNewSession() async {
    if (!await _confirmDialog('Clear Conversation Chat?', 'This will remove all messages on this conversation chat page.')) return;

    try {
      final prefs = await SharedPreferences.getInstance();
      final auth = AuthService();
      final gmail = await auth.getGmailEmail() ?? '';

      await prefs.remove('local_history_$_sessionId');
      if (gmail.isNotEmpty) {
        await prefs.remove('local_history_${gmail}_$_sessionId');
      }
      try {
        await _apiService.clearSession();
      } on AuthUnauthorizedException catch (e) {
      if (mounted) {
        _handleSecurityRedirectToPairing(e.message);
      }
    } on TokenMigrationException catch (e) {
      if (mounted) {
        _handleSecurityRedirectToPairing(e.message);
      }
    } catch (_) {}

      setState(() {
        _messages.clear();
        _filteredMessages.clear();
      });

      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Conversation chat cleared successfully!'),
          backgroundColor: Color(0xFF10B981),
        ),
      );
    } catch (e) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Failed to clear conversation: ${e.toString()}')),
      );
    }
  }

  Future<bool> _confirmDialog(String title, String content) async {
    return await showDialog<bool>(
          context: context,
          builder: (c) => AlertDialog(
            backgroundColor: const Color(0xFF1B182E),
            title: Text(title, style: const TextStyle(color: Colors.white)),
            content: Text(content, style: const TextStyle(color: Colors.grey)),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(context).pop(false),
                child: const Text('Cancel', style: TextStyle(color: Colors.grey)),
              ),
              TextButton(
                onPressed: () => Navigator.of(context).pop(true),
                child: const Text('Confirm', style: TextStyle(color: Color(0xFF00FFD2))),
              ),
            ],
          ),
        ) ??
        false;
  }

  // Handle voice recording pulser interactions
  Future<void> _handleMicInteraction() async {
    if (_voiceState == 'LISTENING') {
      setState(() {
        _voiceState = 'PROCESSING';
        _voiceRecognizedText = 'Processing speech input...';
      });
      await _voiceService.stopListening();
      
      final queryText = _inputController.text.trim();
      if (queryText.isNotEmpty) {
        await _handleSendMessage(isVoice: true);
      } else {
        setState(() {
          _voiceState = 'IDLE';
          _voiceRecognizedText = 'Tap microphone to speak';
        });
      }
    } else {
      final available = await _voiceService.initSpeech();
      if (!available) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Microphone permission is required for NEXUS voice input.'),
            backgroundColor: Color(0xFFEF4444),
          ),
        );
        return;
      }

      setState(() {
        _voiceState = 'LISTENING';
        _voiceRecognizedText = 'Listening... Speak now.';
      });
      
      await _voiceService.startListening(
        onResult: (result) {
          setState(() {
            _inputController.text = result;
            _voiceRecognizedText = result;
          });
        },
      );
    }
  }

  Widget _buildVoicePanel() {
    Color micBg;
    Widget centerWidget;

    switch (_voiceState) {
      case 'LISTENING':
        micBg = const Color(0xFFF59E0B).withOpacity(0.2); // Glowing orange
        centerWidget = const Icon(Icons.mic, color: Color(0xFFF59E0B), size: 32);
        break;
      case 'PROCESSING':
        micBg = Colors.white10;
        centerWidget = const SizedBox(
          width: 24,
          height: 24,
          child: CircularProgressIndicator(strokeWidth: 2, color: Color(0xFF00FFD2)),
        );
        break;
      case 'SPEAKING':
        micBg = const Color(0xFF10B981).withOpacity(0.2);
        centerWidget = const Icon(Icons.volume_up, color: Color(0xFF10B981), size: 32);
        break;
      case 'ERROR':
        micBg = const Color(0xFFEF4444).withOpacity(0.2);
        centerWidget = const Icon(Icons.error_outline, color: Color(0xFFEF4444), size: 32);
        break;
      default:
        micBg = const Color(0xFF00FFD2).withOpacity(0.1);
        centerWidget = const Icon(Icons.mic_none, color: Color(0xFF00FFD2), size: 32);
    }

    return Container(
      padding: const EdgeInsets.symmetric(vertical: 16, horizontal: 20),
      decoration: const BoxDecoration(
        color: Color(0xFF1B182E),
        border: Border(top: BorderSide(color: Colors.white10)),
      ),
      child: Column(
        children: [
          Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'VOICE: $_voiceState',
                      style: const TextStyle(color: Colors.grey, fontSize: 10, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      _voiceRecognizedText,
                      style: const TextStyle(color: Colors.white70, fontSize: 13, fontStyle: FontStyle.italic),
                      overflow: TextOverflow.ellipsis,
                    ),
                  ],
                ),
              ),
              GestureDetector(
                onTap: _handleMicInteraction,
                child: Container(
                  width: 56,
                  height: 56,
                  decoration: BoxDecoration(
                    color: micBg,
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: _voiceState == 'LISTENING'
                          ? const Color(0xFFF59E0B)
                          : const Color(0xFF00FFD2).withOpacity(0.5),
                    ),
                  ),
                  child: Center(child: centerWidget),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Future<void> _refreshConnectionStatus() async {
    try {
      final data = await _apiService.fetchStatus();
      final String uState = (data['ultron'] ?? 'offline').toString().toUpperCase();
      if (mounted) {
        setState(() {
          _ultronState = uState;
        });
      }

      if (uState == 'ONLINE') {
        final prefs = await SharedPreferences.getInstance();
        final pendingList = prefs.getStringList('pending_sync_$_sessionId') ?? [];
        if (pendingList.isNotEmpty) {
          final List<Message> toSync = [];
          for (final item in pendingList) {
            toSync.add(Message.fromJson(jsonDecode(item)));
          }
          await _apiService.sendSyncBatch(toSync);
          await prefs.remove('pending_sync_$_sessionId');
          _fetchHistory(silent: true);
        }
      }
    } on AuthUnauthorizedException catch (e) {
      if (mounted) {
        _handleSecurityRedirectToPairing(e.message);
      }
    } on TokenMigrationException catch (e) {
      if (mounted) {
        _handleSecurityRedirectToPairing(e.message);
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _ultronState = 'OFFLINE';
        });
      }
    }
  }

  Widget _buildAppBarStatusIndicator() {
    Color indicatorColor;
    switch (_ultronState) {
      case 'ONLINE':
        indicatorColor = const Color(0xFF10B981);
        break;
      case 'CONNECTING':
      case 'STARTING':
      case 'STOPPING':
        indicatorColor = const Color(0xFFF59E0B);
        break;
      default:
        indicatorColor = const Color(0xFFEF4444);
    }
    return Container(
      width: 8,
      height: 8,
      decoration: BoxDecoration(
        color: indicatorColor,
        shape: BoxShape.circle,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final mediaQuery = MediaQuery.of(context);
    final bool isLandscape = mediaQuery.orientation == Orientation.landscape;
    final bool isKeyboardOpen = mediaQuery.viewInsets.bottom > 0;
    final bool isCompact = isLandscape || isKeyboardOpen;

    return Scaffold(
      backgroundColor: Colors.transparent,
      resizeToAvoidBottomInset: true,
      body: WaveBackgroundWrapper(
        activeIndex: 0,
        child: SafeArea(
          bottom: !isKeyboardOpen,
          top: !isLandscape,
          child: Column(
            children: [
              // Top App Bar Header (hides subtitle in compact mode to save vertical space)
              Padding(
                padding: EdgeInsets.symmetric(
                  horizontal: 12.0,
                  vertical: isCompact ? 2.0 : 8.0,
                ),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Container(
                      width: 40,
                      height: 40,
                      decoration: BoxDecoration(
                        color: const Color(0xFF221A42).withOpacity(0.6),
                        shape: BoxShape.circle,
                        border: Border.all(color: Colors.white.withOpacity(0.15)),
                      ),
                      child: IconButton(
                        icon: const Icon(Icons.arrow_back, color: Colors.white, size: 18),
                        onPressed: () {
                          if (Navigator.canPop(context)) {
                            Navigator.pop(context);
                          } else {
                            Navigator.pushReplacement(
                              context,
                              MaterialPageRoute(builder: (c) => HomeScreen()),
                            );
                          }
                        },
                      ),
                    ),
                    Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          'Ai Wave',
                          style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 15, fontWeight: FontWeight.bold),
                        ),
                        if (!isCompact)
                          Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              const Icon(Icons.cloud_done, color: Color(0xFF00F5C4), size: 11),
                              const SizedBox(width: 4),
                              Text(
                                'Gmail Storage Active',
                                style: GoogleFonts.plusJakartaSans(color: const Color(0xFF00F5C4), fontSize: 10, fontWeight: FontWeight.w600),
                              ),
                            ],
                          ),
                      ],
                    ),
                    Container(
                      width: 40,
                      height: 40,
                      decoration: BoxDecoration(
                        color: const Color(0xFF221A42).withOpacity(0.6),
                        shape: BoxShape.circle,
                        border: Border.all(color: Colors.white.withOpacity(0.15)),
                      ),
                      child: IconButton(
                        icon: const Icon(Icons.delete_outline, color: Color(0xFFEF4444), size: 18),
                        tooltip: 'Clear Conversation Chat Page',
                        onPressed: _handleNewSession,
                      ),
                    ),
                  ],
                ),
              ),
            // White Rounded Message Container (matches reference mockup)
            Expanded(
              child: Container(
                margin: EdgeInsets.fromLTRB(12, isCompact ? 2 : 8, 12, isCompact ? 2 : 12),
                padding: EdgeInsets.all(isCompact ? 8 : 14),
                decoration: BoxDecoration(
                  color: Colors.white,
                  borderRadius: BorderRadius.circular(28),
                ),
                child: Column(
                  children: [
                    Expanded(
                      child: _isLoading
                          ? const Center(child: CircularProgressIndicator(color: Color(0xFF0D0B14)))
                          : _filteredMessages.isEmpty
                              ? const Center(
                                  child: Text(
                                    'No messages yet. Ask anything!',
                                    style: TextStyle(color: Colors.black45, fontStyle: FontStyle.italic),
                                  ),
                                )
                              : ListView.builder(
                                  controller: _scrollController,
                                  itemCount: _filteredMessages.length + (_isSending ? 1 : 0),
                                  itemBuilder: (context, index) {
                                    if (index == _filteredMessages.length) {
                                      return _buildThinkingBubble();
                                    }
                                    final msg = _filteredMessages[index];
                                    final isUser = msg.sender == 'user';
                                    return _buildChatBubble(msg, isUser);
                                  },
                                ),
                    ),
                    if (!isCompact) ...[
                      const SizedBox(height: 4),
                      // Reload Response Pill
                      OutlinedButton.icon(
                      onPressed: () => _fetchHistory(),
                      icon: const Icon(Icons.refresh, size: 14, color: Colors.black54),
                      label: const Text(
                        'Reload Response',
                        style: TextStyle(color: Colors.black54, fontSize: 12, fontWeight: FontWeight.w500),
                      ),
                      style: OutlinedButton.styleFrom(
                        side: const BorderSide(color: Colors.black26),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
                        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
                      ),
                    ),
                  ],
                  ],
                ),
              ),
            ),

                        // Bottom Input Bar with Attachment Preview Chip & Paperclip Icon 📎
            Padding(
              padding: EdgeInsets.fromLTRB(12, 0, 12, isCompact ? 2 : 12),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (_attachedFilePath != null) ...[
                    Container(
                      margin: const EdgeInsets.only(bottom: 8),
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                      decoration: BoxDecoration(
                        color: const Color(0xFF171426),
                        borderRadius: BorderRadius.circular(20),
                        border: Border.all(color: const Color(0xFF00F5C4).withOpacity(0.5)),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            _attachedFileType == 'image' ? Icons.image : Icons.insert_drive_file,
                            color: const Color(0xFF00F5C4),
                            size: 18,
                          ),
                          const SizedBox(width: 8),
                          Flexible(
                            child: Text(
                              _attachedFileName ?? 'Attached File',
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 12, fontWeight: FontWeight.w600),
                            ),
                          ),
                          if (_isOcrProcessing) ...[
                            const SizedBox(width: 8),
                            const SizedBox(
                              width: 12,
                              height: 12,
                              child: CircularProgressIndicator(strokeWidth: 1.5, color: Color(0xFF00F5C4)),
                            ),
                            const SizedBox(width: 6),
                            Text(
                              'Reading image...',
                              style: GoogleFonts.plusJakartaSans(color: const Color(0xFF00F5C4), fontSize: 10, fontStyle: FontStyle.italic),
                            ),
                          ] else if (_ocrStatusMessage != null) ...[
                            const SizedBox(width: 8),
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                              decoration: BoxDecoration(
                                color: const Color(0xFF00F5C4).withOpacity(0.15),
                                borderRadius: BorderRadius.circular(8),
                              ),
                              child: Text(
                                _ocrStatusMessage!,
                                style: GoogleFonts.plusJakartaSans(color: const Color(0xFF00F5C4), fontSize: 10, fontWeight: FontWeight.w600),
                              ),
                            ),
                          ],
                          const SizedBox(width: 8),
                          GestureDetector(
                            onTap: () {
                              setState(() {
                                _attachedFilePath = null;
                                _attachedFileName = null;
                                _attachedFileType = '';
                                _extractedOcrText = null;
                                _ocrStatusMessage = null;
                                _isOcrProcessing = false;
                              });
                            },
                            child: const Icon(Icons.cancel, color: Colors.white54, size: 18),
                          ),
                        ],
                      ),
                    ),
                  ],
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
                    decoration: BoxDecoration(
                      color: const Color(0xFF171426),
                      borderRadius: BorderRadius.circular(30),
                      border: Border.all(color: Colors.white.withOpacity(0.08)),
                    ),
                    child: Row(
                      children: [
                        IconButton(
                          icon: const Icon(Icons.attach_file, color: Color(0xFF00F5C4), size: 20),
                          onPressed: _showAttachmentOptionsModal,
                        ),
                        Expanded(
                          child: TextField(
                            controller: _inputController,
                            style: const TextStyle(color: Colors.white, fontSize: 13),
                            decoration: const InputDecoration(
                              hintText: 'Write anything here ...',
                              hintStyle: TextStyle(color: Colors.white38, fontSize: 13),
                              border: InputBorder.none,
                              contentPadding: EdgeInsets.symmetric(vertical: 12),
                            ),
                            onSubmitted: (_) => _handleSendMessage(),
                          ),
                        ),
                        IconButton(
                          icon: const Icon(Icons.send_rounded, color: Colors.white54, size: 20),
                          onPressed: _isSending ? null : _handleSendMessage,
                        ),
                        const SizedBox(width: 4),
                        GestureDetector(
                          onTap: _handleMicInteraction,
                          child: AnimatedContainer(
                            duration: const Duration(milliseconds: 300),
                            width: 44,
                            height: 44,
                            decoration: BoxDecoration(
                              shape: BoxShape.circle,
                              gradient: LinearGradient(
                                colors: _voiceState == 'LISTENING'
                                    ? [const Color(0xFFFF5252), const Color(0xFFFF0055)]
                                    : [const Color(0xFF8A2387), const Color(0xFFE94057), const Color(0xFFF27121)],
                              ),
                              boxShadow: [
                                BoxShadow(
                                  color: (_voiceState == 'LISTENING' ? const Color(0xFFFF5252) : const Color(0xFF00FFD2)).withOpacity(0.5),
                                  blurRadius: _voiceState == 'LISTENING' ? 16 : 10,
                                  spreadRadius: _voiceState == 'LISTENING' ? 2 : 0,
                                ),
                              ],
                            ),
                            child: Icon(
                              _voiceState == 'LISTENING' ? Icons.mic : Icons.mic_none,
                              color: Colors.white,
                              size: 22,
                            ),
                          ),
                        ),
                      ],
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

  Widget _buildThinkingBubble() {
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 8),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        decoration: BoxDecoration(
          color: const Color(0xFFF3F4F6),
          borderRadius: BorderRadius.circular(16),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: const [
            SizedBox(
              width: 14,
              height: 14,
              child: CircularProgressIndicator(strokeWidth: 2, color: Colors.black54),
            ),
            SizedBox(width: 8),
            Text('Thinking...', style: TextStyle(color: Colors.black54, fontSize: 13)),
          ],
        ),
      ),
    );
  }

  Widget _buildChatBubble(Message msg, bool isUser) {
    if (isUser) {
      return Align(
        alignment: Alignment.centerRight,
        child: Container(
          margin: const EdgeInsets.symmetric(vertical: 6),
          padding: const EdgeInsets.all(14),
          constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.75),
          decoration: BoxDecoration(
            color: const Color(0xFF171426),
            borderRadius: BorderRadius.circular(18),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Expanded(
                    child: Text(
                      msg.content,
                      style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 13, fontWeight: FontWeight.w500, height: 1.35),
                    ),
                  ),
                  const SizedBox(width: 8),
                  const CircleAvatar(
                    radius: 12,
                    backgroundColor: Colors.white24,
                    child: Icon(Icons.person, size: 14, color: Colors.white),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  GestureDetector(
                    onTap: () {
                      _inputController.text = msg.content;
                      _inputController.selection = TextSelection.fromPosition(
                        TextPosition(offset: _inputController.text.length),
                      );
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(
                          content: Text('Message copied to input box for editing!'),
                          duration: Duration(seconds: 2),
                          backgroundColor: Color(0xFF00F5C4),
                        ),
                      );
                    },
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.edit_outlined, color: Colors.white38, size: 12),
                        const SizedBox(width: 4),
                        Text('Edit', style: GoogleFonts.plusJakartaSans(color: Colors.white38, fontSize: 11)),
                      ],
                    ),
                  ),
                  const SizedBox(width: 14),
                  GestureDetector(
                    onTap: () {
                      Clipboard.setData(ClipboardData(text: msg.content));
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(
                          content: Text('Copied to clipboard!'),
                          duration: Duration(seconds: 2),
                          backgroundColor: Color(0xFF10B981),
                        ),
                      );
                    },
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.copy_outlined, color: Colors.white38, size: 12),
                        const SizedBox(width: 4),
                        Text('Copy', style: GoogleFonts.plusJakartaSans(color: Colors.white38, fontSize: 11)),
                      ],
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      );
    } else {
      return Align(
        alignment: Alignment.centerLeft,
        child: Container(
          margin: const EdgeInsets.symmetric(vertical: 6),
          padding: const EdgeInsets.all(14),
          constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.8),
          decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(18),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              SelectableText(
                msg.content,
                style: GoogleFonts.plusJakartaSans(color: const Color(0xFF1F2937), fontSize: 13, height: 1.45, fontWeight: FontWeight.w400),
              ),
              const SizedBox(height: 8),
              Align(
                alignment: Alignment.centerRight,
                child: GestureDetector(
                  onTap: () {
                    Clipboard.setData(ClipboardData(text: msg.content));
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(
                        content: Text('Copied to clipboard!'),
                        duration: Duration(seconds: 2),
                        backgroundColor: Color(0xFF10B981),
                      ),
                    );
                  },
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const Icon(Icons.copy_outlined, color: Colors.black38, size: 12),
                      const SizedBox(width: 4),
                      Text('Copy', style: GoogleFonts.plusJakartaSans(color: Colors.black38, fontSize: 11)),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      );
    }
  }
}
