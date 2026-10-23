import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

class TavilySearchResultItem {
  final String title;
  final String url;
  final String content;
  final String source;

  TavilySearchResultItem({
    required this.title,
    required this.url,
    required this.content,
    required this.source,
  });

  Map<String, dynamic> toJson() => {
        'title': title,
        'url': url,
        'content': content,
        'source': source,
      };
}

class TavilySearchResponse {
  final bool success;
  final List<TavilySearchResultItem> results;
  final String? error;

  TavilySearchResponse({
    required this.success,
    required this.results,
    this.error,
  });
}

class TavilySearchService {
  static const String _defaultApiKey = 'YOUR_TAVILY_API_KEY';

  /// Securely retrieves the Tavily API key from SharedPreferences or environment config
  static Future<String> getApiKey() async {
    final prefs = await SharedPreferences.getInstance();
    final userKey = prefs.getString('tavily_api_key')?.trim() ?? '';
    if (userKey.isNotEmpty) return userKey;
    return _defaultApiKey;
  }

  /// Stores the Tavily API key securely in SharedPreferences
  static Future<void> setApiKey(String key) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('tavily_api_key', key.trim());
  }

/// Intent check: determines whether the question requires real-time web search
  static bool requiresRealtimeSearch(String query, {List<dynamic>? history}) {
    final cleanQuery = query.toLowerCase().trim();

    // Key trigger words specified in requirements
    final keywords = [
      'latest',
      'current',
      'today',
      'now',
      'recent',
      'recently',
      'this week',
      'this month',
      'breaking',
      'news',
      'update',
      'currently',
      'who is the current',
      'who won',
      'what happened',
      'current price',
      'recently released',
      'latest update',
    ];

    for (final kw in keywords) {
      if (cleanQuery.contains(kw)) {
        return true;
      }
    }

    // Follow-up indicator words if recent conversation was real-time
    final followUpWords = ['what about', 'how about', 'who is he', 'who is she', 'who are they', 'where is it', 'and chennai', 'and India'];
    if (history != null && history.isNotEmpty) {
      for (final fu in followUpWords) {
        if (cleanQuery.contains(fu)) {
          return true;
        }
      }
    }

    // RegEx patterns for dynamic questions
    final patterns = [
      RegExp(r'\b(who|what|where) is the current\b'),
      RegExp(r'\bwhat is the price of\b'),
      RegExp(r'\bwho won the\b'),
      RegExp(r'\blatest (news|update|score|version|release|match)\b'),
    ];

    for (final pattern in patterns) {
      if (pattern.hasMatch(cleanQuery)) {
        return true;
      }
    }

    return false;
  }

  /// Executes Tavily Search API query with clean error handling
  static Future<TavilySearchResponse> search(String query) async {
    try {
      // 1. Try querying via backend Tavily proxy if paired
      try {
        final prefs = await SharedPreferences.getInstance();
        final ip = prefs.getString('paired_ip');
        final port = prefs.getString('paired_port') ?? '3000';
        if (ip != null && ip.isNotEmpty) {
          final backendUrl = Uri.parse('http://$ip:$port/api/tavily/updates');
          final bRes = await http.post(
            backendUrl,
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({'query': query}),
          ).timeout(const Duration(seconds: 8));

          if (bRes.statusCode == 200) {
            final bData = jsonDecode(bRes.body);
            if (bData['success'] == true && bData['updates'] != null) {
              final rawUpdates = bData['updates'] as List<dynamic>;
              final results = rawUpdates.map((item) {
                return TavilySearchResultItem(
                  title: (item['title'] ?? 'Source').toString(),
                  url: (item['url'] ?? '').toString(),
                  content: (item['snippet'] ?? item['content'] ?? '').toString(),
                  source: 'Web Source',
                );
              }).toList();
              return TavilySearchResponse(success: true, results: results);
            }
          }
        }
      } catch (_) {}

      final apiKey = await getApiKey();
      if (apiKey.isEmpty || apiKey == 'YOUR_TAVILY_API_KEY') {
        return TavilySearchResponse(
          success: false,
          results: [],
          error: 'Tavily API key not configured',
        );
      }

      final url = Uri.parse('https://api.tavily.com/search');
      final response = await http.post(
        url,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({
          'api_key': apiKey,
          'query': query,
          'search_depth': 'basic',
          'include_answer': false,
          'max_results': 5,
        }),
      ).timeout(const Duration(seconds: 8));

      if (response.statusCode == 200) {
        final data = jsonDecode(response.body);
        final rawResults = data['results'] as List<dynamic>? ?? [];

        final results = rawResults.map((item) {
          final title = (item['title'] ?? 'Source').toString();
          final rawUrl = (item['url'] ?? '').toString();
          final content = (item['content'] ?? '').toString();

          String sourceName = 'Web Source';
          try {
            if (rawUrl.isNotEmpty) {
              final uri = Uri.parse(rawUrl);
              sourceName = uri.host.replaceFirst('www.', '');
            }
          } catch (_) {}

          return TavilySearchResultItem(
            title: title,
            url: rawUrl,
            content: content,
            source: sourceName,
          );
        }).toList();

        return TavilySearchResponse(
          success: true,
          results: results,
        );
      } else {
        // Internal logging only - do not show raw HTTP status to user
        print('[TavilySearchService] HTTP Error ${response.statusCode}: ${response.body}');
        return TavilySearchResponse(
          success: false,
          results: [],
          error: 'HTTP ${response.statusCode}',
        );
      }
    } catch (e) {
      // Internal logging only
      print('[TavilySearchService Exception] $e');
      return TavilySearchResponse(
        success: false,
        results: [],
        error: e.toString(),
      );
    }
  }
}
