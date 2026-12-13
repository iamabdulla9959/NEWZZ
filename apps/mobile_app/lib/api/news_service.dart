import 'package:dio/dio.dart';
import '../core/l10n/locale_controller.dart';
import '../core/network/api_client.dart';
import '../models/feed.dart';
import '../models/user_preferences.dart';

class NewsService {
  final Dio _dio;

  NewsService() : _dio = ApiClient().dio;

  // Named constructor for testing
  NewsService.withDio(this._dio);

  /// Reader feed fetch & pull-to-refresh: strictly reads the canonical published feed from FastAPI.
  /// Never triggers external crawling and never falls back to stale bundled JSON assets.
  Future<FeedOut> getFeed({
    String? category,
    String? district,
    String? state,
    String? deviceId,
    String? lang,
    String? script,
    String? q,
    int offset = 0,
    int limit = 20,
    bool refresh = false,
  }) async {
    final activeScript = (script != null && script.isNotEmpty)
        ? script
        : appLocaleNotifier.value.scriptCode;
    final response = await _dio.get('/feed', queryParameters: {
      if (category != null && category.isNotEmpty) 'category': category,
      if (district != null && district.isNotEmpty) 'district': district,
      if (state != null && state.isNotEmpty) 'state': state,
      if (deviceId != null && deviceId.isNotEmpty) 'device_id': deviceId,
      if (lang != null && lang.isNotEmpty) 'lang': lang,
      if (activeScript.isNotEmpty) 'script': activeScript,
      if (q != null && q.isNotEmpty) 'q': q,
      'offset': offset,
      'limit': limit,
      't': DateTime.now().millisecondsSinceEpoch,
    });

    if (response.statusCode == 200 && response.data is Map<String, dynamic>) {
      return FeedOut.fromJson(response.data as Map<String, dynamic>);
    }
    throw Exception('Failed to load feed (HTTP ${response.statusCode})');
  }

  /// Reader feedback & issue reporting endpoint (factual inaccuracies, translation issues, harmful AI content).
  Future<Map<String, dynamic>> submitCardReport({
    required String cardId,
    required String reason,
    String details = '',
    String? deviceId,
  }) async {
    final response = await _dio.post(
      '/card/$cardId/report',
      data: {
        'reason': reason,
        'details': details,
        if (deviceId != null && deviceId.isNotEmpty) 'device_id': deviceId,
      },
    );
    if (response.statusCode == 200 && response.data is Map<String, dynamic>) {
      return Map<String, dynamic>.from(response.data as Map<String, dynamic>);
    }
    throw Exception('Failed to submit report (HTTP ${response.statusCode})');
  }

  /// Privileged administrative operation only: queues background worker ingestion via POST /feed/refresh.
  /// Must never be called automatically by reader pull-to-refresh.
  Future<Map<String, dynamic>> triggerAdminIngestionRefresh({
    required String adminToken,
  }) async {
    final token = adminToken.trim();
    if (token.isEmpty) {
      throw ArgumentError('Administrative credentials required for ingestion refresh.');
    }
    final response = await _dio.post(
      '/feed/refresh',
      options: Options(headers: {'X-Admin-Key': token}),
    );
    if (response.statusCode == 200 && response.data is Map<String, dynamic>) {
      return Map<String, dynamic>.from(response.data as Map<String, dynamic>);
    }
    throw Exception('Admin ingestion refresh failed (HTTP ${response.statusCode})');
  }

  /// Translate a single news card on the backend with factual & script verification.
  Future<Map<String, dynamic>> translateCard(
    String cardId, {
    required String targetLang,
    bool includeContent = false,
  }) async {
    final response = await _dio.get(
      '/translate/card/$cardId',
      queryParameters: {
        'lang': targetLang,
        'include_content': includeContent,
      },
    );
    if (response.statusCode == 200 && response.data is Map<String, dynamic>) {
      return Map<String, dynamic>.from(response.data as Map<String, dynamic>);
    }
    throw Exception('Failed to translate card (HTTP ${response.statusCode})');
  }

  /// Translate a batch of news cards on the backend with server-side caching.
  Future<List<Map<String, dynamic>>> translateBatch(
    List<String> cardIds, {
    required String targetLang,
    String? targetScript,
    bool includeContent = false,
  }) async {
    if (cardIds.isEmpty || targetLang == 'en') return const [];
    final activeScript = (targetScript != null && targetScript.isNotEmpty)
        ? targetScript
        : appLocaleNotifier.value.scriptCode;
    final response = await _dio.post(
      '/translate/batch',
      data: {
        'card_ids': cardIds,
        'target_lang': targetLang,
        if (activeScript.isNotEmpty) 'target_script': activeScript,
        'include_content': includeContent,
      },
    );
    if (response.statusCode == 200 && response.data is Map<String, dynamic>) {
      final rawItems = (response.data as Map<String, dynamic>)['items'];
      if (rawItems is List) {
        return rawItems
            .whereType<Map>()
            .map((e) => Map<String, dynamic>.from(e))
            .toList();
      }
    }
    return const [];
  }

  Future<UserPreferencesOut> getUserPreferences(String deviceId) async {
    try {
      final response = await _dio.get('/user/$deviceId/preferences');
      if (response.statusCode == 200) {
        return UserPreferencesOut.fromJson(response.data as Map<String, dynamic>);
      } else {
        throw Exception('Failed to load preferences');
      }
    } catch (e) {
      throw Exception('Error loading preferences: $e');
    }
  }

  Future<UserPreferencesOut> updateUserPreferences(
    String deviceId,
    List<String> categoryOrder, {
    String? preferredLanguage,
    String? preferredState,
  }) async {
    try {
      final response = await _dio.put(
        '/user/$deviceId/preferences',
        data: {
          'category_order': categoryOrder,
          'preferred_language': ?preferredLanguage,
          'preferred_state': ?preferredState,
        },
      );
      if (response.statusCode == 200) {
        return UserPreferencesOut.fromJson(response.data as Map<String, dynamic>);
      } else {
        throw Exception('Failed to update preferences');
      }
    } catch (e) {
      throw Exception('Error updating preferences: $e');
    }
  }
}
