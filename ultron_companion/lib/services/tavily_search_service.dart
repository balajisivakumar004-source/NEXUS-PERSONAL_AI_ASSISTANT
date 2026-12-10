import 'dart:convert';

import 'auth_service.dart';
import 'secure_http_client.dart';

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
  /// Intent check: determines whether the question requires real-time web search.
  static bool requiresRealtimeSearch(String query, {List<dynamic>? history}) {
    final cleanQuery = query.toLowerCase().trim();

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

    final followUpWords = [
      'what about',
      'how about',
      'who is he',
      'who is she',
      'who are they',
      'where is it',
      'and chennai',
      'and India',
    ];
    if (history != null && history.isNotEmpty) {
      for (final fu in followUpWords) {
        if (cleanQuery.contains(fu)) {
          return true;
        }
      }
    }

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

  /// Routes real-time search strictly through the NEXUS backend `/api/tavily/updates`
  /// endpoint over HTTPS on `api_port` with Bearer token attached.
  ///
  /// Note (Decision B): Android attaches `Authorization: Bearer <token>`,
  /// while the current backend `/api/tavily/updates` endpoint does not enforce
  /// Companion authentication. Never falls back to direct `api.tavily.com`.
  static Future<TavilySearchResponse> search(
    String query, {
    AuthService? authService,
    SecureHttpClient? httpClient,
  }) async {
    final auth = authService ?? AuthService();
    final client =
        httpClient ?? SecureHttpClient(loadTrustedCa: auth.getTrustedCa);

    final ip = await auth.getPairedIp();
    final apiPort = await auth.getApiPort();
    final token = await auth.getAuthToken();

    if (ip == null || ip.isEmpty || token == null || token.isEmpty) {
      throw const AuthUnauthorizedException(
        'Device is not paired with NEXUS backend; real-time search requires pairing.',
      );
    }

    final backendUrl = Uri(
      scheme: 'https',
      host: ip,
      port: int.parse(apiPort),
      path: '/api/tavily/updates',
    );

    final response = await client.post(
      backendUrl,
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $token',
      },
      body: jsonEncode({'query': query}),
      timeout: const Duration(seconds: 8),
    );

    if (response.statusCode == 401) {
      await auth.clearAuthToken();
      throw const AuthUnauthorizedException(
        'Session unauthorized; please re-pair with NEXUS backend.',
      );
    }

    if (response.statusCode != 200) {
      throw ServerErrorException(
        'Backend Tavily search failed with status ${response.statusCode}.',
        statusCode: response.statusCode,
      );
    }

    final bData = jsonDecode(response.body);
    if (bData is Map<String, dynamic> &&
        bData['success'] == true &&
        bData['updates'] is List) {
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

    return TavilySearchResponse(
      success: false,
      results: const [],
      error: 'Backend returned no search updates.',
    );
  }
}
