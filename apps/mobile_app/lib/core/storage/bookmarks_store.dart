import 'dart:convert';
import 'package:shared_preferences/shared_preferences.dart';
import '../../models/card.dart';

class BookmarksStore {
  static const String _storageKey = 'newzz_bookmarked_cards_v1';

  static Future<List<CardOut>> loadBookmarks() async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getStringList(_storageKey) ?? const [];
    final items = <CardOut>[];
    for (final entry in raw) {
      try {
        final decoded = jsonDecode(entry);
        if (decoded is Map<String, dynamic>) {
          items.add(CardOut.fromJson(decoded));
        }
      } catch (_) {
        // Skip malformed stored entry cleanly
      }
    }
    return items;
  }

  static Future<Set<String>> loadBookmarkedIds() async {
    final items = await loadBookmarks();
    return items.map((c) => c.id).toSet();
  }

  static Future<bool> isBookmarked(String cardId) async {
    final ids = await loadBookmarkedIds();
    return ids.contains(cardId);
  }

  static Future<bool> toggleBookmark(CardOut card) async {
    final prefs = await SharedPreferences.getInstance();
    final current = await loadBookmarks();
    final idx = current.indexWhere((c) => c.id == card.id);
    late final bool added;
    if (idx >= 0) {
      current.removeAt(idx);
      added = false;
    } else {
      current.insert(0, card);
      added = true;
    }
    final encoded = current.map((c) => jsonEncode(c.toJson())).toList();
    await prefs.setStringList(_storageKey, encoded);
    return added;
  }
}
