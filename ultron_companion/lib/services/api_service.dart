import 'nexus_intent_router.dart';
import 'phone_task_engine.dart';
import 'tavily_search_service.dart';
import 'dart:convert';
import 'package:shared_preferences/shared_preferences.dart';
import '../models/message.dart';
import '../models/schedule.dart';
import 'auth_service.dart';
import 'secure_http_client.dart';

class ApiService {
  final AuthService _authService;
  final SecureHttpClient _httpClient;

  ApiService({
    AuthService? authService,
    SecureHttpClient? httpClient,
  })  : _authService = authService ?? AuthService(),
        _httpClient = httpClient ??
            SecureHttpClient(
              loadTrustedCa: (authService ?? AuthService()).getTrustedCa,
            );

  Uri _buildHttpsUri(String ip, String port, String path,
      [Map<String, String>? queryParameters]) {
    return Uri(
      scheme: 'https',
      host: ip.trim(),
      port: int.parse(port.trim()),
      path: path,
      queryParameters: queryParameters,
    );
  }

  Future<void> _ensureSuccessOrThrow(
    SecureHttpResponse response, {
    required String errorContext,
    bool clearTokenOn401 = true,
  }) async {
    if (response.statusCode == 200) {
      return;
    }
    if (response.statusCode == 401) {
      if (clearTokenOn401) {
        await _authService.clearAuthToken();
      }
      throw const AuthUnauthorizedException(
        'Session unauthorized or expired; please re-pair.',
      );
    }
    throw ServerErrorException(
      '$errorContext (status ${response.statusCode}).',
      statusCode: response.statusCode,
    );
  }

  Future<Map<String, dynamic>> pairDevice(
    String ip,
    String port,
    String code, {
    TrustedCaConfig? overrideCa,
  }) async {
    final url = _buildHttpsUri(ip, port, '/pair');
    final response = await _httpClient.post(
      url,
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'code': code}),
      timeout: const Duration(seconds: 5),
      overrideCa: overrideCa,
    );

    if (response.statusCode == 200) {
      return Map<String, dynamic>.from(jsonDecode(response.body) as Map);
    }
    String message = 'Pairing failed';
    if (response.body.isNotEmpty) {
      try {
        final decoded = jsonDecode(response.body);
        if (decoded is Map && decoded['error'] != null) {
          message = decoded['error'].toString();
        }
      } catch (_) {}
    }
    throw ServerErrorException(message, statusCode: response.statusCode);
  }

  Future<Map<String, dynamic>> fetchStatus() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getBridgePort();
    final token = await _authService.getAuthToken();

    if (ip == null || token == null) {
      throw const AuthUnauthorizedException('Device not paired.');
    }

    final url = _buildHttpsUri(ip, port, '/status');
    final response = await _httpClient.get(
      url,
      headers: {'Authorization': 'Bearer $token'},
      timeout: const Duration(seconds: 4),
    );

    await _ensureSuccessOrThrow(response, errorContext: 'Failed to load status');
    return Map<String, dynamic>.from(jsonDecode(response.body) as Map);
  }

  Future<Map<String, dynamic>> turnOn() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getBridgePort();
    final token = await _authService.getAuthToken();

    if (ip == null || token == null) {
      throw const AuthUnauthorizedException('Device not paired.');
    }

    final url = _buildHttpsUri(ip, port, '/start');
    final response = await _httpClient.post(
      url,
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $token',
      },
      timeout: const Duration(seconds: 5),
    );

    await _ensureSuccessOrThrow(response, errorContext: 'Bridge start request failed');
    return Map<String, dynamic>.from(jsonDecode(response.body) as Map);
  }

  Future<Map<String, dynamic>> turnOff() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getBridgePort();
    final token = await _authService.getAuthToken();

    if (ip == null || token == null) {
      throw const AuthUnauthorizedException('Device not paired.');
    }

    final url = _buildHttpsUri(ip, port, '/stop');
    final response = await _httpClient.post(
      url,
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $token',
      },
      timeout: const Duration(seconds: 5),
    );

    await _ensureSuccessOrThrow(response, errorContext: 'Bridge stop request failed');
    return Map<String, dynamic>.from(jsonDecode(response.body) as Map);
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
      final port = await _authService.getApiPort();
      final token = await _authService.getAuthToken();

      if (ip != null && token != null) {
        final gmail = await _authService.getGmailEmail() ?? 'guest';
        final url = _buildHttpsUri(ip, port, '/api/sync/history', {
          'sessionId': sessionId,
          'gmail': gmail,
        });
        final response = await _httpClient.get(
          url,
          headers: {
            'Authorization': 'Bearer $token',
            'x-gmail-user': gmail,
          },
          timeout: const Duration(seconds: 3),
        );

        await _ensureSuccessOrThrow(
          response,
          errorContext: 'Failed to fetch history',
        );
        final List<dynamic> list = jsonDecode(response.body) as List<dynamic>;
        final pcMsgs = list.map((x) => Message.fromJson(x)).toList();
        await _saveLocalHistory(sessionId, pcMsgs);
        return pcMsgs;
      }
    } on AuthUnauthorizedException {
      rethrow;
    } on TlsVerificationException {
      rethrow;
    } on InsecureTransportException {
      rethrow;
    } on RedirectBlockedException {
      rethrow;
    } on TokenMigrationException {
      rethrow;
    } catch (_) {
      // PC offline: load from local phone storage
    }
    return await _getLocalHistory(sessionId);
  }

  Future<String> _generateBackendChatResponse(
    String text, {
    List<Message>? conversationHistory,
  }) async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getApiPort();
    final token = await _authService.getAuthToken();

    if (ip == null || ip.isEmpty || token == null || token.isEmpty) {
      throw const AuthUnauthorizedException(
        'Device is not paired with NEXUS backend; please pair first.',
      );
    }

    final backendUrl = _buildHttpsUri(ip, port, '/api/chat');
    final historyPayload = (conversationHistory ?? [])
        .map((m) => {
              'role': m.sender == 'user' ? 'user' : 'assistant',
              'content': m.content,
            })
        .toList();
    historyPayload.add({'role': 'user', 'content': text});

    final response = await _httpClient.post(
      backendUrl,
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $token',
      },
      body: jsonEncode({
        'message': text,
        'messages': historyPayload,
        'page': 'chat',
      }),
      timeout: const Duration(seconds: 15),
    );

    await _ensureSuccessOrThrow(
      response,
      errorContext: 'NEXUS backend chat request failed',
    );

    final data = jsonDecode(response.body);
    if (data is Map) {
      final reply = (data['reply'] ?? data['response'] ?? '').toString().trim();
      if (reply.isNotEmpty) {
        try {
          final jsonStart = reply.indexOf('{');
          final jsonEnd = reply.lastIndexOf('}');
          if (jsonStart != -1 && jsonEnd != -1 && jsonEnd > jsonStart) {
            final parsed = jsonDecode(reply.substring(jsonStart, jsonEnd + 1));
            if (parsed is Map<String, dynamic>) {
              final replyStr = (parsed['reply'] ?? reply).toString();
              if (parsed['action'] is Map) {
                final actType = (parsed['action']['type'] ?? '').toString();
                final actTarget = (parsed['action']['target'] ?? '').toString();
                final actParams = (parsed['action']['parameters'] is Map)
                    ? Map<String, dynamic>.from(parsed['action']['parameters'])
                    : <String, dynamic>{};
                if (actType.isNotEmpty && actTarget.isNotEmpty) {
                  PhoneTaskEngine().enqueueTask(
                    action: actType,
                    target: actTarget,
                    parameters: actParams,
                  );
                }
              }
              return replyStr;
            }
          }
        } catch (_) {}
        return reply;
      }
    }

    throw ServerErrorException(
      'NEXUS backend returned an empty chat response.',
      statusCode: response.statusCode,
    );
  }

  Future<Map<String, dynamic>> sendMessage(
    String text,
    String messageId, {
    String sessionId = 'default_session',
    List<Message>? conversationHistory,
    String? ocrText,
  }) async {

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
      final searchResult = await TavilySearchService.search(
        searchQuery,
        authService: _authService,
        httpClient: _httpClient,
      );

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

    final String reply = await _generateBackendChatResponse(
      promptToProcess,
      conversationHistory: conversationHistory,
    );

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
      final port = await _authService.getApiPort();
      final token = await _authService.getAuthToken();

      if (ip != null && ip.isNotEmpty && token != null && token.isNotEmpty) {
        final url = _buildHttpsUri(ip, port, '/api/sync/message');
        await _httpClient.post(
          url,
          headers: {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer $token',
          },
          body: jsonEncode({
            'message': userMsg.content,
            'messageId': userMsg.id,
            'timestamp': userMsg.timestamp,
            'device': 'phone',
            'sessionId': sessionId
          }),
          timeout: const Duration(seconds: 3),
        );
      }
    } catch (_) {}
  }

  Future<List<Map<String, dynamic>>> fetchConversations() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getApiPort();
    final token = await _authService.getAuthToken();

    if (ip == null || token == null) {
      throw const AuthUnauthorizedException('Device not paired.');
    }

    final url = _buildHttpsUri(ip, port, '/api/sync/conversations');
    final response = await _httpClient.get(
      url,
      headers: {'Authorization': 'Bearer $token'},
      timeout: const Duration(seconds: 8),
    );

    await _ensureSuccessOrThrow(
      response,
      errorContext: 'Failed to load conversations',
    );
    final data = jsonDecode(response.body);
    final List<dynamic> conversations = data['conversations'] ?? [];
    return List<Map<String, dynamic>>.from(conversations);
  }

  Future<bool> deleteConversation(String sessionId) async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getApiPort();
    final token = await _authService.getAuthToken();

    if (ip == null || token == null) {
      throw const AuthUnauthorizedException('Device not paired.');
    }

    final url = _buildHttpsUri(
      ip,
      port,
      '/api/sync/conversation',
      {'sessionId': sessionId},
    );
    final response = await _httpClient.send(
      'DELETE',
      url,
      headers: {'Authorization': 'Bearer $token'},
      timeout: const Duration(seconds: 5),
    );

    await _ensureSuccessOrThrow(
      response,
      errorContext: 'Failed to delete conversation',
    );
    final data = jsonDecode(response.body);
    return data['success'] == true;
  }

  Future<void> sendSyncBatch(List<Message> messages) async {
    if (messages.isEmpty) return;

    final ip = await _authService.getPairedIp();
    final port = await _authService.getApiPort();
    final token = await _authService.getAuthToken();

    if (ip == null || token == null) {
      throw const AuthUnauthorizedException('Device not paired.');
    }

    final url = _buildHttpsUri(ip, port, '/api/sync/batch');
    final response = await _httpClient.post(
      url,
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $token',
      },
      body: jsonEncode({
        'messages': messages.map((m) => m.toJson()).toList()
      }),
      timeout: const Duration(seconds: 15),
    );
    await _ensureSuccessOrThrow(response, errorContext: 'Failed to sync batch');
  }

  Future<void> clearSession() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getApiPort();
    final token = await _authService.getAuthToken();

    if (ip == null || token == null) {
      throw const AuthUnauthorizedException('Device not paired.');
    }

    final url = _buildHttpsUri(ip, port, '/api/sync/new-session');
    final response = await _httpClient.post(
      url,
      headers: {'Authorization': 'Bearer $token'},
      timeout: const Duration(seconds: 5),
    );
    await _ensureSuccessOrThrow(response, errorContext: 'Failed to clear session');
  }

  Future<void> revokeToken() async {
    final ip = await _authService.getPairedIp();
    final port = await _authService.getApiPort();
    final token = await _authService.getAuthToken();

    if (ip != null && token != null) {
      final url = _buildHttpsUri(ip, port, '/api/sync/revoke-token');
      try {
        await _httpClient.post(
          url,
          headers: {'Authorization': 'Bearer $token'},
          timeout: const Duration(seconds: 4),
        );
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
      final port = await _authService.getBridgePort();
      final token = await _authService.getAuthToken();

      if (ip != null && token != null) {
        final url = _buildHttpsUri(ip, port, '/api/scheduler/list');
        final response = await _httpClient.get(
          url,
          headers: {'Authorization': 'Bearer $token'},
          timeout: const Duration(seconds: 3),
        );

        await _ensureSuccessOrThrow(
          response,
          errorContext: 'Failed to list schedules',
        );
        final data = jsonDecode(response.body);
        final List<dynamic> reminders = data['reminders'] ?? [];
        final remoteList = reminders.map((x) => Schedule.fromJson(x)).toList();
        for (final r in remoteList) {
          if (!list.any((s) => s.scheduleId == r.scheduleId)) {
            list.add(r);
          }
        }
      }
    } on TlsVerificationException {
      rethrow;
    } on RedirectBlockedException {
      rethrow;
    } on InsecureTransportException {
      rethrow;
    } on TokenMigrationException {
      rethrow;
    } on AuthUnauthorizedException {
      rethrow;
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

    // Now try pushing to PC Bridge if connected
    try {
      final ip = await _authService.getPairedIp();
      final port = await _authService.getBridgePort();
      final token = await _authService.getAuthToken();

      if (ip != null && token != null) {
        final url = _buildHttpsUri(ip, port, '/api/scheduler/create');
        final response = await _httpClient.post(
          url,
          headers: {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer $token',
          },
          body: jsonEncode({
            'message': queryText,
            'device': 'phone'
          }),
          timeout: const Duration(seconds: 4),
        );

        await _ensureSuccessOrThrow(
          response,
          errorContext: 'Failed to create schedule',
        );
        return Map<String, dynamic>.from(jsonDecode(response.body) as Map);
      }
    } on TlsVerificationException {
      rethrow;
    } on RedirectBlockedException {
      rethrow;
    } on InsecureTransportException {
      rethrow;
    } on TokenMigrationException {
      rethrow;
    } on AuthUnauthorizedException {
      rethrow;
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
      final port = await _authService.getBridgePort();
      final token = await _authService.getAuthToken();

      if (ip != null && token != null) {
        final url = _buildHttpsUri(ip, port, '/api/scheduler/cancel');
        final response = await _httpClient.post(
          url,
          headers: {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer $token',
          },
          body: jsonEncode({'scheduleId': scheduleId}),
          timeout: const Duration(seconds: 4),
        );
        await _ensureSuccessOrThrow(
          response,
          errorContext: 'Failed to cancel schedule',
        );
      }
    } on TlsVerificationException {
      rethrow;
    } on RedirectBlockedException {
      rethrow;
    } on InsecureTransportException {
      rethrow;
    } on TokenMigrationException {
      rethrow;
    } on AuthUnauthorizedException {
      rethrow;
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
