import 'nexus_intent_router.dart';
import 'phone_task_engine.dart';
import '../models/phone_task.dart';
import 'tavily_search_service.dart';
import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:intl/intl.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../models/message.dart';
import '../models/schedule.dart';
import 'auth_service.dart';
import 'action_manager.dart';

class ApiService {
  final AuthService _authService = AuthService();

  Future<Map<String, dynamic>> pairDevice(String ip, String port, String code) async {
    final url = Uri.parse('http://$ip:$port/pair');
    final response = await http.post(
      url,
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'code': code}),
    ).timeout(const Duration(seconds: 5));

    if (response.statusCode == 200) {
      return jsonDecode(response.body);
    } else {
      throw Exception(response.body.isNotEmpty ? jsonDecode(response.body)['error'] ?? 'Pairing failed' : 'Pairing failed');
    }
  }

  Future<Map<String, dynamic>> fetchStatus() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getPairedPort();
    final token = await _authService.getAuthToken();

    if (ip == null || token == null) throw Exception("Device not paired");

    final url = Uri.parse('http://$ip:$port/status');
    final response = await http.get(
      url,
      headers: {'Authorization': 'Bearer $token'},
    ).timeout(const Duration(seconds: 4));

    if (response.statusCode == 200) {
      return jsonDecode(response.body);
    } else if (response.statusCode == 401) {
      throw Exception("Unauthorized");
    } else {
      throw Exception("Failed to load status");
    }
  }

  Future<Map<String, dynamic>> turnOn() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getPairedPort();
    final token = await _authService.getAuthToken();

    final url = Uri.parse('http://$ip:$port/start');
    final response = await http.post(
      url,
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $token',
      },
    ).timeout(const Duration(seconds: 5));

    return jsonDecode(response.body);
  }

  Future<Map<String, dynamic>> turnOff() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getPairedPort();
    final token = await _authService.getAuthToken();

    final url = Uri.parse('http://$ip:$port/stop');
    final response = await http.post(
      url,
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $token',
      },
    ).timeout(const Duration(seconds: 5));

    return jsonDecode(response.body);
  }

  Future<void> _saveLocalHistory(String sessionId, List<Message> history) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final gmail = await _authService.getGmailEmail() ?? 'guest';
      final encoded = history.map((m) => jsonEncode(m.toJson())).toList();
      await prefs.setStringList('local_history_${gmail}_$sessionId', encoded);
      await prefs.setStringList('local_history_$sessionId', encoded);
    } catch (_) {}
  }

  Future<List<Message>> _getLocalHistory(String sessionId) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final gmail = await _authService.getGmailEmail() ?? 'guest';
      var encoded = prefs.getStringList('local_history_${gmail}_$sessionId');
      if (encoded == null || encoded.isEmpty) {
        encoded = prefs.getStringList('local_history_$sessionId') ?? [];
      }
      return encoded.map((x) => Message.fromJson(jsonDecode(x))).toList();
    } catch (_) {
      return [];
    }
  }

  Future<List<Message>> fetchHistory({String sessionId = 'default_session'}) async {
    try {
      final ip = await _authService.getPairedIp();
      final port = await _authService.getPairedPort();
      final token = await _authService.getAuthToken();

      if (ip != null && token != null) {
        final gmail = await _authService.getGmailEmail() ?? 'guest';
        final url = Uri.parse('http://$ip:$port/api/sync/history?sessionId=$sessionId&gmail=$gmail');
        final response = await http.get(
          url,
          headers: {
            'Authorization': 'Bearer $token',
            'x-gmail-user': gmail,
          },
        ).timeout(const Duration(seconds: 3));

        if (response.statusCode == 200) {
          final List<dynamic> list = jsonDecode(response.body);
          final pcMsgs = list.map((x) => Message.fromJson(x)).toList();
          await _saveLocalHistory(sessionId, pcMsgs);
          return pcMsgs;
        }
      }
    } catch (_) {
      // PC offline: load from local phone storage
    }
    return await _getLocalHistory(sessionId);
  }

  Future<String> _generateGeminiResponse(String text, {List<Message>? conversationHistory}) async {
    // 1. If paired with NEXUS Backend, route through centralized backend LLM provider
    try {
      final ip = await _authService.getPairedIp();
      final port = await _authService.getPairedPort();
      if (ip != null && port != null) {
        final backendUrl = Uri.parse('http://$ip:$port/api/chat');
        final historyPayload = (conversationHistory ?? []).map((m) => {
          'role': m.sender == 'user' ? 'user' : 'assistant',
          'content': m.content
        }).toList();
        historyPayload.add({'role': 'user', 'content': text});

        final response = await http.post(
          backendUrl,
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode({
            'message': text,
            'messages': historyPayload,
            'page': 'chat'
          }),
        ).timeout(const Duration(seconds: 12));

        if (response.statusCode == 200) {
          final data = jsonDecode(response.body);
          final reply = data['reply'] ?? data['response'] ?? '';
          if (reply.toString().isNotEmpty) {
            return reply.toString();
          }
        }
      }
    } catch (_) {
      // Fallback to standalone client if backend is temporarily unreachable
    }

    final prefs = await SharedPreferences.getInstance();
    String key = (prefs.getString('gemini_api_key') ?? '').trim();
    
    final List<Map<String, dynamic>> contents = [];
    
    if (conversationHistory != null && conversationHistory.isNotEmpty) {
      final recent = conversationHistory.length > 15
          ? conversationHistory.sublist(conversationHistory.length - 15)
          : conversationHistory;
      for (final m in recent) {
        contents.add({
          'role': m.sender == 'user' ? 'user' : 'model',
          'parts': [{'text': m.content}]
        });
      }
    }
    
    contents.add({
      'role': 'user',
      'parts': [{'text': text}]
    });

    if (key.isNotEmpty) {
      final modelsToTry = [
        'gemma-4-26b-a4b-it',
        'gemini-flash-lite-latest',
        'gemini-flash-latest',
        'gemini-2.5-flash',
        'gemini-2.0-flash',
        'gemini-1.5-flash'
      ];

      for (final model in modelsToTry) {
        try {
          final url = Uri.parse('https://generativelanguage.googleapis.com/v1beta/models/$model:generateContent?key=$key');
          final response = await http.post(
            url,
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({
              'systemInstruction': {
                'parts': [{
                  'text': 'You are NEXUS, a natural, intelligent, highly capable, and human-like AI companion on an Android smartphone.\n\n=== PERSONALITY & STYLE ===\n- Be warm, intelligent, conversational, and direct. Speak like a smart human friend or assistant.\n- NEVER use robotic phrases such as: "Command received", "Processing request", "Request acknowledged", "Analysis complete", "System initialized", "According to my database".\n- Use natural conversational phrasing such as: "Yeah, sure", "Got it", "Alright", "Yep, I can do that", "Let me check", "Sure, give me a second", "Looks like...", "Done".\n- Vary your responses naturally depending on the context without repeating fixed robotic templates.\n\n=== LANGUAGE MATCHING ===\n- Automatically detect the user\'s language and script.\n- English -> Respond naturally in English.\n- Tamil script -> Respond naturally in Tamil script.\n- Tanglish (Tamil written in Roman/English letters) -> Respond naturally in Tanglish.\n\n=== CONTEXT & MULTI-TURN AWARENESS ===\n- Maintain full conversation context across turns.\n- Resolve pronouns ("he", "she", "it", "they", "this", "that") and follow-up phrases ("What about Chennai?") using previous conversation history.\n\n=== PHONE ACTIONS ===\nIf the user explicitly asks to open an app or perform a phone task, return a JSON object:\n{\n  "reply": "Natural conversational reply here",\n  "action": {"type": "OPEN_APP", "target": "camera"}\n}\nSupported targets: camera, gallery, instagram, youtube, whatsapp, settings, calculator, browser, phone, maps.\n\nIf the action involves sending a message (e.g. "Open WhatsApp and message Balaji saying what are you doing?"), include parameters:\n{\n  "reply": "Sure, I\'ll take care of it.",\n  "action": {\n    "type": "SEND_WHATSAPP_MESSAGE",\n    "target": "whatsapp",\n    "parameters": {\n      "contact": "Balaji",\n      "message": "what are you doing?"\n    }\n  }\n}\nOtherwise for regular chat return:\n{\n  "reply": "Natural conversational reply here",\n  "action": null\n}'
                }]
              },
              'contents': contents,
              'generationConfig': {
                'temperature': 0.7,
                'maxOutputTokens': 2048,
              }
            }),
          ).timeout(const Duration(seconds: 12));

          if (response.statusCode == 200) {
            final data = jsonDecode(response.body);
            final String resText = data['candidates']?[0]?['content']?['parts']?[0]?['text'] ?? '';
            if (resText.isNotEmpty) {
              final cleanedText = resText.trim();
              // Parse potential structured action JSON from Gemini
              try {
                final jsonStart = cleanedText.indexOf('{');
                final jsonEnd = cleanedText.lastIndexOf('}');
                if (jsonStart != -1 && jsonEnd != -1 && jsonEnd > jsonStart) {
                  final jsonStr = cleanedText.substring(jsonStart, jsonEnd + 1);
                  final Map<String, dynamic> parsed = jsonDecode(jsonStr);
                  final String replyStr = parsed['reply'] ?? cleanedText;
                  if (parsed['action'] != null && parsed['action'] is Map) {
                    final String actType = parsed['action']['type'] ?? '';
                    final String actTarget = parsed['action']['target'] ?? '';
                    final Map<String, dynamic> actParams = (parsed['action']['parameters'] is Map)
                        ? Map<String, dynamic>.from(parsed['action']['parameters'])
                        : {};

                    if (actType.isNotEmpty && actTarget.isNotEmpty) {
                      // STEP 4: Enqueue into PhoneTaskEngine for async background execution
                      final engine = PhoneTaskEngine();
                      engine.enqueueTask(
                        action: actType,
                        target: actTarget,
                        parameters: actParams,
                      );
                    }
                  }
                  return replyStr;
                }
              } catch (_) {}
              return cleanedText;
            }
          } else {
            print("[NEXUS Gemini API] Model $model returned status ${response.statusCode}: ${response.body}");
          }
        } catch (err) {
          print("[NEXUS Gemini API Exception] Model $model: $err");
        }
      }
    }

    throw Exception("API Key is missing or invalid! Tap Settings ⚙️ to save your Gemini API Key, or paste it here in chat.");
  }

  Future<Map<String, dynamic>> sendMessage(
    String text,
    String messageId, {
    String sessionId = 'default_session',
    List<Message>? conversationHistory,
    String? ocrText,
  }) async {
    // Auto-detect if user pasted Gemini API Key directly in chat
    if (text.startsWith('AIzaSy') && text.length > 25) {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString('gemini_api_key', text.trim());
      return {
        'success': true,
        'reply': '🔑 Google Gemini API Key detected & saved successfully! I am now ready to assist you.',
      };
    }

    // Auto-detect if user pasted Tavily API Key directly in chat
    if (text.startsWith('tvly-') && text.length > 15) {
      await TavilySearchService.setApiKey(text.trim());
      return {
        'success': true,
        'reply': '🔑 Tavily Web Search API Key detected & saved successfully! Real-time search is now active.',
      };
    }

    final userMsg = Message(
      id: messageId,
      conversationId: sessionId,
      userId: 'user',
      deviceId: 'phone',
      sender: 'user',
      content: text,
      timestamp: DateTime.now().millisecondsSinceEpoch,
      messageType: 'text',
      syncStatus: 'completed',
    );

    // 0. Route Intent via NexusIntentRouter for direct phone tasks, sleep commands, & Spotify controls
    final intentResult = NexusIntentRouter.routeIntent(text, history: conversationHistory);

    if (intentResult.type == NexusIntentType.sleepCommand || intentResult.type == NexusIntentType.wakeGreeting) {
      final reply = intentResult.primaryQuery;
      final aiMsg = Message(
        id: 'msg-ai-${DateTime.now().millisecondsSinceEpoch}',
        conversationId: sessionId,
        userId: 'nexus_ai',
        deviceId: 'phone',
        sender: 'assistant',
        content: reply,
        timestamp: DateTime.now().millisecondsSinceEpoch,
        messageType: 'text',
        syncStatus: 'completed',
      );
      final current = await _getLocalHistory(sessionId);
      current.add(userMsg);
      current.add(aiMsg);
      await _saveLocalHistory(sessionId, current);
      return {'reply': reply, 'status': 'success', 'messageId': messageId};
    }

    if (intentResult.type == NexusIntentType.phoneTask || intentResult.type == NexusIntentType.combinedTask) {
      if (intentResult.actionType != null && intentResult.actionType!.isNotEmpty) {
        final engine = PhoneTaskEngine();
        await engine.enqueueTask(
          action: intentResult.actionType!,
          target: intentResult.actionTarget ?? 'phone',
          parameters: intentResult.actionParams,
        );

        String replyText = "Action executed on your phone.";
        if (intentResult.actionType == 'PAUSE_SPOTIFY') {
          replyText = "Pausing Spotify music now.";
        } else if (intentResult.actionType == 'PLAY_SPOTIFY') {
          replyText = "Resuming Spotify song for you!";
        } else if (intentResult.actionType == 'OPEN_APP') {
          replyText = "Opening ${intentResult.actionTarget} for you!";
        } else if (intentResult.actionType == 'SEND_WHATSAPP_MESSAGE') {
          final contact = intentResult.actionParams['contact'] ?? '';
          replyText = contact.toString().isNotEmpty ? "Opening WhatsApp to message $contact." : "Opening WhatsApp with your message.";
        }

        final aiMsg = Message(
          id: 'msg-ai-${DateTime.now().millisecondsSinceEpoch}',
          conversationId: sessionId,
          userId: 'nexus_ai',
          deviceId: 'phone',
          sender: 'assistant',
          content: replyText,
          timestamp: DateTime.now().millisecondsSinceEpoch,
          messageType: 'text',
          syncStatus: 'completed',
        );

        final current = await _getLocalHistory(sessionId);
        current.add(userMsg);
        current.add(aiMsg);
        await _saveLocalHistory(sessionId, current);

        return {'reply': replyText, 'status': 'success', 'messageId': messageId};
      }
    }

    // 1. Intent Check: Determine if real-time web search is required
    String promptToProcess = text;
    bool searchAttempted = false;

    // Build context-enhanced query for search if query is a follow-up (e.g. "What about Chennai?")
    String searchQuery = text;
    if (conversationHistory != null && conversationHistory.isNotEmpty) {
      final lastMsgs = conversationHistory.where((m) => m.content.isNotEmpty).toList();
      if (lastMsgs.isNotEmpty) {
        final lastTopic = lastMsgs.last.content;
        if (text.toLowerCase().startsWith('what about') || text.toLowerCase().startsWith('how about') || text.toLowerCase().startsWith('who is he')) {
          searchQuery = "$text (Context: $lastTopic)";
        }
      }
    }

    if (TavilySearchService.requiresRealtimeSearch(text, history: conversationHistory)) {
      searchAttempted = true;
      final searchResult = await TavilySearchService.search(searchQuery);

      if (searchResult.success && searchResult.results.isNotEmpty) {
        final StringBuffer searchContext = StringBuffer();
        searchContext.writeln("[REAL-TIME WEB SEARCH CONTEXT FROM TAVILY]");
        searchContext.writeln("Base your answer ONLY on the verified current web information below:");

        for (int i = 0; i < searchResult.results.length; i++) {
          final item = searchResult.results[i];
          searchContext.writeln("Source ${i + 1}: ${item.title} (${item.url})");
          searchContext.writeln("Snippet: ${item.content}\n");
        }

        searchContext.writeln("USER QUESTION: $text");
        searchContext.writeln("\nInstructions for NEXUS AI:");
        searchContext.writeln("- Synthesize a clear, natural answer based strictly on the retrieved Tavily search results above.");
        searchContext.writeln("- Do NOT invent or speculate facts not present in the search results.");
        searchContext.writeln("- When appropriate, cite the source title and URL at the bottom of your answer.");

        promptToProcess = searchContext.toString();
      } else if (!searchResult.success && searchResult.error != null && searchResult.error!.contains('not configured')) {
        // Fallback notice if Tavily key is missing for explicit search query
        promptToProcess = "$text\n\nNote: Real-time search key is missing. Answer with existing knowledge if possible or inform user.";
      }
    }

    // 2. OCR Context: If an image with OCR extracted text was attached
    if (ocrText != null && ocrText.isNotEmpty) {
      if (ocrText == '[NO_TEXT_FOUND]') {
        final isDirectRead = text.isEmpty ||
            RegExp(r'^(?:what\s+does\s+this\s+(?:image|picture)\s+say|read\s+(?:this\s+)?(?:image|text)|can\s+you\s+read\s+this|what\s+is\s+written)', caseSensitive: false).hasMatch(text);
        if (isDirectRead) {
          final noTextReply = "I couldn't find any readable text in that image.";
          final aiMsg = Message(
            id: 'msg-ai-${DateTime.now().millisecondsSinceEpoch}',
            conversationId: sessionId,
            userId: 'nexus_ai',
            deviceId: 'phone',
            sender: 'assistant',
            content: noTextReply,
            timestamp: DateTime.now().millisecondsSinceEpoch,
            messageType: 'text',
            syncStatus: 'completed',
          );
          final current = await _getLocalHistory(sessionId);
          current.add(userMsg);
          current.add(aiMsg);
          await _saveLocalHistory(sessionId, current);
          return {'reply': noTextReply, 'status': 'success', 'messageId': messageId};
        }
      } else {
        final isDirectRead = text.isEmpty ||
            RegExp(r'^(?:what\s+does\s+this\s+(?:image|picture)\s+say|read\s+(?:this\s+)?(?:image|text)|extract\s+(?:the\s+)?text|can\s+you\s+read\s+this|what\s+is\s+written)', caseSensitive: false).hasMatch(text);
        if (isDirectRead && ocrText.split('\n').length <= 2 && ocrText.length < 120) {
          final directReply = "The image says: $ocrText";
          final aiMsg = Message(
            id: 'msg-ai-${DateTime.now().millisecondsSinceEpoch}',
            conversationId: sessionId,
            userId: 'nexus_ai',
            deviceId: 'phone',
            sender: 'assistant',
            content: directReply,
            timestamp: DateTime.now().millisecondsSinceEpoch,
            messageType: 'text',
            syncStatus: 'completed',
          );
          final current = await _getLocalHistory(sessionId);
          current.add(userMsg);
          current.add(aiMsg);
          await _saveLocalHistory(sessionId, current);
          return {'reply': directReply, 'status': 'success', 'messageId': messageId};
        }

        final StringBuffer ocrContext = StringBuffer();
        ocrContext.writeln("[OCR EXTRACTED TEXT FROM ATTACHED IMAGE]");
        ocrContext.writeln(ocrText);
        ocrContext.writeln("\nUSER QUESTION: ${text.isNotEmpty ? text : 'What does this image say?'}");
        ocrContext.writeln("\nInstructions for NEXUS AI:");
        ocrContext.writeln("- Answer the user's question directly based STRICTLY on the OCR extracted text above.");
        ocrContext.writeln("- STYLE: Short, soft, conversational, natural, and direct (1-2 sentences).");
        ocrContext.writeln("- Do NOT give long explanations unless the user specifically asks for detailed breakdowns.");
        promptToProcess = ocrContext.toString();
      }
    }

    String reply;
    try {
      reply = await _generateGeminiResponse(promptToProcess, conversationHistory: conversationHistory);
    } catch (e) {
      if (searchAttempted && TavilySearchService.requiresRealtimeSearch(text)) {
        reply = "I couldn't get the latest information right now. Please try again.";
      } else {
        rethrow;
      }
    }

    final aiMsg = Message(
      id: 'msg-ai-${DateTime.now().millisecondsSinceEpoch}',
      conversationId: sessionId,
      userId: 'nexus_ai',
      deviceId: 'phone',
      sender: 'assistant',
      content: reply,
      timestamp: DateTime.now().millisecondsSinceEpoch,
      messageType: 'text',
      syncStatus: 'completed',
    );

    final current = await _getLocalHistory(sessionId);
    current.add(userMsg);
    current.add(aiMsg);
    await _saveLocalHistory(sessionId, current);

    // 2. Async background sync to PC if paired & online
    _asyncSyncWithPc(userMsg, aiMsg, sessionId);

    return {
      'reply': reply,
      'status': 'success',
      'messageId': messageId,
    };
  }

  Future<void> _asyncSyncWithPc(Message userMsg, Message aiMsg, String sessionId) async {
    try {
      final ip = await _authService.getPairedIp();
      final port = await _authService.getPairedPort();
      final token = await _authService.getAuthToken();

      if (ip != null && ip.isNotEmpty) {
        final url = Uri.parse('http://$ip:$port/api/sync/message');
        await http.post(
          url,
          headers: {
            'Content-Type': 'application/json',
            if (token != null) 'Authorization': 'Bearer $token',
          },
          body: jsonEncode({
            'message': userMsg.content,
            'messageId': userMsg.id,
            'timestamp': userMsg.timestamp,
            'device': 'phone',
            'sessionId': sessionId
          }),
        ).timeout(const Duration(seconds: 3));
      }
    } catch (_) {}
  }

  Future<List<Map<String, dynamic>>> fetchConversations() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getPairedPort();
    final token = await _authService.getAuthToken();

    final url = Uri.parse('http://$ip:$port/api/sync/conversations');
    final response = await http.get(
      url,
      headers: {'Authorization': 'Bearer $token'},
    ).timeout(const Duration(seconds: 8));

    if (response.statusCode == 200) {
      final data = jsonDecode(response.body);
      final List<dynamic> conversations = data['conversations'] ?? [];
      return List<Map<String, dynamic>>.from(conversations);
    } else {
      throw Exception("Failed to load conversations");
    }
  }

  Future<bool> deleteConversation(String sessionId) async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getPairedPort();
    final token = await _authService.getAuthToken();

    final url = Uri.parse('http://$ip:$port/api/sync/conversation?sessionId=$sessionId');
    final response = await http.delete(
      url,
      headers: {'Authorization': 'Bearer $token'},
    ).timeout(const Duration(seconds: 5));

    if (response.statusCode == 200) {
      final data = jsonDecode(response.body);
      return data['success'] ?? false;
    } else {
      throw Exception("Failed to delete conversation");
    }
  }

  Future<void> sendSyncBatch(List<Message> messages) async {
    if (messages.isEmpty) return;

    final ip = await _authService.getPairedIp();
    final port = await _authService.getPairedPort();
    final token = await _authService.getAuthToken();

    final url = Uri.parse('http://$ip:$port/api/sync/batch');
    await http.post(
      url,
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $token',
      },
      body: jsonEncode({
        'messages': messages.map((m) => m.toJson()).toList()
      }),
    ).timeout(const Duration(seconds: 15));
  }

  Future<void> clearSession() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getPairedPort();
    final token = await _authService.getAuthToken();

    final url = Uri.parse('http://$ip:$port/api/sync/new-session');
    await http.post(
      url,
      headers: {'Authorization': 'Bearer $token'},
    ).timeout(const Duration(seconds: 5));
  }

  Future<void> revokeToken() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getPairedPort();
    final token = await _authService.getAuthToken();

    if (ip != null && token != null) {
      final url = Uri.parse('http://$ip:$port/api/sync/revoke-token');
      try {
        await http.post(
          url,
          headers: {'Authorization': 'Bearer $token'},
        ).timeout(const Duration(seconds: 4));
      } catch (_) {}
    }
  }

    Future<List<Schedule>> fetchSchedules() async {
    List<Schedule> list = [];
    final prefs = await SharedPreferences.getInstance();
    final localJson = prefs.getStringList('local_saved_schedules') ?? [];
    for (final item in localJson) {
      try {
        list.add(Schedule.fromJson(jsonDecode(item)));
      } catch (_) {}
    }

    try {
      final ip = await _authService.getPairedIp();
      final port = await _authService.getPairedPort();
      final token = await _authService.getAuthToken();

      if (ip != null && token != null) {
        final url = Uri.parse('http://$ip:$port/api/scheduler/list');
        final response = await http.get(
          url,
          headers: {'Authorization': 'Bearer $token'},
        ).timeout(const Duration(seconds: 3));

        if (response.statusCode == 200) {
          final data = jsonDecode(response.body);
          final List<dynamic> reminders = data['reminders'] ?? [];
          final remoteList = reminders.map((x) => Schedule.fromJson(x)).toList();
          for (final r in remoteList) {
            if (!list.any((s) => s.scheduleId == r.scheduleId)) {
              list.add(r);
            }
          }
        }
      }
    } catch (_) {}
    return list;
  }

  Future<Map<String, dynamic>> createSchedule(String queryText) async {
    final now = DateTime.now();
    final newSchedule = Schedule(
      scheduleId: 'sch_${now.millisecondsSinceEpoch}',
      userId: 'user',
      createdByDevice: 'phone',
      title: queryText,
      date: '${now.year}-${now.month.toString().padLeft(2, "0")}-${(now.day + 1).toString().padLeft(2, "0")}',
      time: '09:00 AM',
      timezone: 'Asia/Kolkata',
      recurrence: 'none',
      status: 'pending',
      createdAt: now.toIso8601String(),
      updatedAt: now.toIso8601String(),
      nextTriggerAt: 'Tomorrow at 09:00 AM',
    );

    // Always save locally to SharedPreferences first so it never fails!
    try {
      final prefs = await SharedPreferences.getInstance();
      final localJson = prefs.getStringList('local_saved_schedules') ?? [];
      localJson.insert(0, jsonEncode(newSchedule.toJson()));
      await prefs.setStringList('local_saved_schedules', localJson);
    } catch (_) {}

    // Now try pushing to PC Server if connected
    try {
      final ip = await _authService.getPairedIp();
      final port = await _authService.getPairedPort();
      final token = await _authService.getAuthToken();

      if (ip != null && token != null) {
        final url = Uri.parse('http://$ip:$port/api/scheduler/create');
        final response = await http.post(
          url,
          headers: {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer $token',
          },
          body: jsonEncode({
            'message': queryText,
            'device': 'phone'
          }),
        ).timeout(const Duration(seconds: 4));

        if (response.statusCode == 200) {
          return jsonDecode(response.body);
        }
      }
    } catch (_) {}

    return {
      'success': true,
      'reply': 'Schedule "$queryText" saved & phone reminder activated!',
      'schedule': newSchedule.toJson(),
    };
  }

  Future<bool> deleteSchedule(String scheduleId) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final localJson = prefs.getStringList('local_saved_schedules') ?? [];
      final updatedList = <String>[];
      for (final item in localJson) {
        try {
          final s = Schedule.fromJson(jsonDecode(item));
          if (s.scheduleId != scheduleId) {
            updatedList.add(item);
          }
        } catch (_) {
          updatedList.add(item);
        }
      }
      await prefs.setStringList('local_saved_schedules', updatedList);
    } catch (_) {}

    try {
      final ip = await _authService.getPairedIp();
      final port = await _authService.getPairedPort();
      final token = await _authService.getAuthToken();

      if (ip != null && token != null) {
        final url = Uri.parse('http://$ip:$port/api/scheduler/cancel');
        await http.post(
          url,
          headers: {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer $token',
          },
          body: jsonEncode({'scheduleId': scheduleId}),
        ).timeout(const Duration(seconds: 4));
      }
    } catch (_) {}

    return true;
  }
}


  Future<void> clearAllLocalHistory() async {
    final prefs = await SharedPreferences.getInstance();
    final keys = prefs.getKeys().toList();
    for (final k in keys) {
      if (k.startsWith('local_history_') || k.startsWith('nexus_saved_recent_chats')) {
        await prefs.remove(k);
      }
    }
  }
