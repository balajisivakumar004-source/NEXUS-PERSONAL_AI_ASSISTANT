import 'tavily_search_service.dart';

enum NexusIntentType {
  normalChat,
  realTimeSearch,
  phoneTask,
  pcTask,
  combinedTask,
  sleepCommand,
  wakeGreeting,
  mapsPlaces,
}

class NexusIntentResult {
  final NexusIntentType type;
  final String primaryQuery;
  final String? secondaryQuery;
  final String? actionType;
  final String? actionTarget;
  final Map<String, dynamic> actionParams;

  NexusIntentResult({
    required this.type,
    required this.primaryQuery,
    this.secondaryQuery,
    this.actionType,
    this.actionTarget,
    this.actionParams = const {},
  });
}


class NexusIntentRouter {
  /// Master Intent Router: Evaluates user input and routes to the optimal execution layer
  static NexusIntentResult routeIntent(String text, {List<dynamic>? history}) {
    final cleanText = text.trim();
    final lowerText = cleanText.toLowerCase();

    // 0. Wake-Up Greeting Detection ("nexus", "wake up nexus", "hey nexus", etc.)
    final wakeGreetingPhrases = [
      'nexus',
      'wake up nexus',
      'hey nexus',
      'nexus wake up',
      'hi nexus',
      'hello nexus',
      'wake up',
      'ok nexus',
      'okay nexus',
    ];
    for (final phrase in wakeGreetingPhrases) {
      if (lowerText == phrase) {
        return NexusIntentResult(
          type: NexusIntentType.wakeGreeting,
          primaryQuery: 'Yes sir, tell me!',
        );
      }
    }

    // 0.5 Sleep / Take Rest Voice Command Detection
    final sleepPhrases = [
      'off the wake up',
      'off wake up',
      'off nexus',
      'take rest',
      'go to sleep',
      'stop listening',
      'take a rest',
      'rest nexus',
      'turn off wake up',
    ];
    for (final phrase in sleepPhrases) {
      if (lowerText.contains(phrase)) {
        return NexusIntentResult(
          type: NexusIntentType.sleepCommand,
          primaryQuery: 'Understood. Turning off wake-up mode and taking rest now. Say "Wake up NEXUS" whenever you need me!',
        );
      }
    }

    // 0.8 Maps & Places Detection
    final bool isMapsRequest = lowerText.contains('near me') ||
        lowerText.contains('nearby') ||
        lowerText.contains('nearest') ||
        lowerText.contains('closest') ||
        lowerText.contains('around me') ||
        lowerText.contains('directions to') ||
        ((lowerText.contains(' in ') || lowerText.contains(' at ')) && (lowerText.contains('cafe') || lowerText.contains('coffee') || lowerText.contains('restaurant') || lowerText.contains('hospital') || lowerText.contains('pharmacy') || lowerText.contains('petrol') || lowerText.contains('atm') || lowerText.contains('hotel')));

    if (isMapsRequest) {
      return NexusIntentResult(
        type: NexusIntentType.mapsPlaces,
        primaryQuery: cleanText,
        actionType: 'SEARCH_MAPS_PLACES',
        actionTarget: 'maps',
      );
    }

    // 1. Combined Request Detection (e.g. "Check the latest news about Chennai and then open WhatsApp")

    final bool hasCombinedKeyword = lowerText.contains('and then open') ||
        lowerText.contains('and open') ||
        lowerText.contains('then open');
    final bool hasSearchKeyword = lowerText.contains('news') ||
        lowerText.contains('latest') ||
        lowerText.contains('search') ||
        lowerText.contains('weather') ||
        lowerText.contains('score');

    if (hasCombinedKeyword && hasSearchKeyword) {
      final parts = cleanText.split(RegExp(r'\b(and then|and|then)\b', caseSensitive: false));
      if (parts.length >= 2) {
        final searchPart = parts[0].trim();
        final actionPart = parts[1].trim();

        String actTarget = 'whatsapp';
        if (actionPart.toLowerCase().contains('gallery')) actTarget = 'gallery';
        if (actionPart.toLowerCase().contains('instagram')) actTarget = 'instagram';
        if (actionPart.toLowerCase().contains('camera')) actTarget = 'camera';

        return NexusIntentResult(
          type: NexusIntentType.combinedTask,
          primaryQuery: searchPart,
          secondaryQuery: actionPart,
          actionType: 'OPEN_APP',
          actionTarget: actTarget,
        );
      }
    }

        // 1.5 Spotify Media Control Intent Detection
    final bool isUnpause = lowerText.contains('unpause');
    final isPauseCommand = !isUnpause && (
        lowerText == 'pause' ||
        lowerText == 'pause song' ||
        lowerText == 'pause music' ||
        lowerText == 'pause spotify' ||
        lowerText == 'stop music' ||
        lowerText == 'stop song' ||
        lowerText == 'stop playing' ||
        lowerText.startsWith('pause') ||
        lowerText.startsWith('stop music') ||
        lowerText.startsWith('stop song') ||
        lowerText.startsWith('stop playing')
    );

    final isPlayCommand = isUnpause ||
        lowerText == 'play' ||
        lowerText == 'resume' ||
        lowerText == 'play music' ||
        lowerText == 'play song' ||
        lowerText == 'play spotify' ||
        lowerText == 'resume music' ||
        lowerText == 'resume song' ||
        lowerText.startsWith('play ') ||
        lowerText.startsWith('resume') ||
        lowerText.contains('resume') ||
        (lowerText.contains('spotify') && (lowerText.contains('play') || lowerText.contains('resume') || lowerText.contains('song') || lowerText.contains('music')));

    if (isPauseCommand || isPlayCommand) {
      String actType = isPauseCommand ? 'PAUSE_SPOTIFY' : 'PLAY_SPOTIFY';
      Map<String, dynamic> params = {};

      if (isPlayCommand && !isPauseCommand) {
        final songMatch = RegExp(r'(?:play|listen to|search)\s+(.+?)(?:\s+on\s+spotify|\s+in\s+spotify|$)', caseSensitive: false).firstMatch(cleanText);
        if (songMatch != null) {
          final query = songMatch.group(1)?.trim();
          if (query != null &&
              query.toLowerCase() != 'music' &&
              query.toLowerCase() != 'song' &&
              query.toLowerCase() != 'spotify' &&
              query.toLowerCase() != 'the song') {
            params['query'] = query;
          }
        }
      }

      return NexusIntentResult(
        type: NexusIntentType.phoneTask,
        primaryQuery: cleanText,
        actionType: actType,
        actionTarget: 'spotify',
        actionParams: params,
      );
    }

    // 2. Direct Phone Task Detection
    final phoneKeywords = ['open ', 'launch ', 'message ', 'call ', 'send ', 'whatsapp ', 'text '];
    bool isPhoneAction = false;
    for (final kw in phoneKeywords) {
      if (lowerText.startsWith(kw) ||
          lowerText == 'open whatsapp' ||
          lowerText == 'open gallery' ||
          lowerText == 'open instagram' ||
          lowerText == 'open camera') {
        isPhoneAction = true;
        break;
      }
    }

    if (isPhoneAction) {
      String actType = 'OPEN_APP';
      String actTarget = 'whatsapp';
      Map<String, dynamic> params = {};

      if (lowerText.contains('gallery') || lowerText.contains('photos')) {
        actTarget = 'gallery';
      } else if (lowerText.contains('instagram')) {
        actTarget = 'instagram';
      } else if (lowerText.contains('camera')) {
        actTarget = 'camera';
      } else if (lowerText.contains('whatsapp') || lowerText.contains('message') || lowerText.contains('text ')) {
        actTarget = 'whatsapp';
        if (lowerText.contains('message') || lowerText.contains('send') || lowerText.contains('text')) {
          actType = 'SEND_WHATSAPP_MESSAGE';
          
          final patterns = [
            RegExp(r'(?:send\s+)?(?:whatsapp\s+)?(?:message|text)\s+to\s+([a-zA-Z0-9_\+\#\.]+)\s+(?:saying|texting|that|with|message|text)?\s*(.+)', caseSensitive: false),
            RegExp(r'(?:send\s+)?(?:whatsapp\s+)?(?:message|text)\s+to\s+([a-zA-Z0-9_\s\+\#\.]+?)\s+(?:saying|texting|that|with|message|text)\s+(.+)', caseSensitive: false),
            RegExp(r'(?:send\s+)?whatsapp\s+to\s+([a-zA-Z0-9_\s\+\#\.]+?)\s+(?:saying|texting|that|with|message|text)\s+(.+)', caseSensitive: false),
            RegExp(r'message\s+([a-zA-Z0-9_\+\#\.]+)\s+(.+)', caseSensitive: false),
            RegExp(r'text\s+([a-zA-Z0-9_\+\#\.]+)\s+(.+)', caseSensitive: false),
            RegExp(r'(?:send\s+)?(?:whatsapp\s+)?(?:message|text)\s+to\s+([a-zA-Z0-9_\s\+\#\.]+)', caseSensitive: false),
          ];

          for (final pattern in patterns) {
            final match = pattern.firstMatch(cleanText);
            if (match != null) {
              params['contact'] = match.group(1)?.trim();
              if (match.groupCount >= 2 && match.group(2) != null) {
                params['message'] = match.group(2)?.trim();
              }
              break;
            }
          }

          if (params['message'] == null || (params['message'] as String).isEmpty) {
            params['message'] = cleanText;
          }
        }
      }

      return NexusIntentResult(
        type: NexusIntentType.phoneTask,
        primaryQuery: cleanText,
        actionType: actType,
        actionTarget: actTarget,
        actionParams: params,
      );
    }

    // 3. Real-Time Web Search Detection (Tavily)
    if (TavilySearchService.requiresRealtimeSearch(cleanText, history: history)) {
      return NexusIntentResult(
        type: NexusIntentType.realTimeSearch,
        primaryQuery: cleanText,
      );
    }

    // 4. Default: Normal Chat (Gemini AI Brain)
    return NexusIntentResult(
      type: NexusIntentType.normalChat,
      primaryQuery: cleanText,
    );
  }
}
