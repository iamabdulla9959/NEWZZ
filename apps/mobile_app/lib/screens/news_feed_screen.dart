import 'dart:async';
import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../api/news_service.dart';
import '../core/constants/supported_languages.dart';
import '../core/l10n/app_strings.dart';
import '../core/l10n/locale_controller.dart';
import '../core/storage/bookmarks_store.dart';
import '../models/card.dart';
import '../widgets/editorial_components.dart';
import '../widgets/news_card.dart';
import 'preferences_screen.dart';
import 'story_detail_screen.dart';

class NewsFeedScreen extends StatefulWidget {
  final NewsService? newsService;
  const NewsFeedScreen({super.key, this.newsService});

  @override
  State<NewsFeedScreen> createState() => _NewsFeedScreenState();
}

class _NewsFeedScreenState extends State<NewsFeedScreen> {
  late final NewsService _newsService = widget.newsService ?? NewsService();
  final ScrollController _scrollController = ScrollController();
  final TextEditingController _searchController = TextEditingController();

  List<CardOut> _stories = [];
  List<CardOut> _savedStories = [];
  bool _isLoading = true;
  bool _isFetchingMore = false;
  bool _hasError = false;
  String _errorMessage = '';

  int _offset = 0;
  final int _limit = 20;
  bool _hasMore = true;

  String? _deviceId;
  String? _selectedState;
  String _selectedLanguage = 'en';
  String _searchQuery = '';
  bool _showOriginal = false;
  Set<String> _bookmarkedIds = {};
  Timer? _autoRefreshTimer;

  // 0 = Home, 1 = Saved, 2 = Search
  int _navIndex = 0;
  int _selectedTabIndex = 0;

  final List<String> _tabs = const [
    'All',
    'Technology',
    'National',
    'Politics',
    'Business',
    'World',
    'Science',
    'Sports',
    'Environment',
    'State',
  ];

  @override
  void initState() {
    super.initState();
    _scrollController.addListener(_onScroll);
    appLocaleNotifier.addListener(_onLocaleChanged);
    _autoRefreshTimer = Timer.periodic(const Duration(minutes: 13), (_) {
      if (mounted && !_isLoading && !_isFetchingMore) {
        _fetchFeed(refresh: true);
      }
    });
    _initApp();
  }

  void _onLocaleChanged() {
    if (!mounted) return;
    final nextLang = appLocaleNotifier.value.languageCode;
    if (nextLang != _selectedLanguage) {
      setState(() {
        _selectedLanguage = nextLang;
        _showOriginal = false;
      });
      _fetchFeed(refresh: true);
    } else {
      setState(() {});
    }
  }

  @override
  void dispose() {
    appLocaleNotifier.removeListener(_onLocaleChanged);
    _autoRefreshTimer?.cancel();
    _scrollController.dispose();
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _initApp() async {
    final prefs = await SharedPreferences.getInstance();
    _deviceId = prefs.getString('device_id');
    _selectedState = prefs.getString('selected_state');
    _selectedLanguage = prefs.getString('preferred_language') ?? 'en';
    _bookmarkedIds = await BookmarksStore.loadBookmarkedIds();
    _savedStories = await BookmarksStore.loadBookmarks();

    if (_deviceId == null) {
      _deviceId = 'dev_${DateTime.now().millisecondsSinceEpoch}';
      await prefs.setString('device_id', _deviceId!);
    }

    _fetchFeed(refresh: true);
  }

  Future<void> _refreshBookmarks() async {
    final ids = await BookmarksStore.loadBookmarkedIds();
    final items = await BookmarksStore.loadBookmarks();
    if (!mounted) return;
    setState(() {
      _bookmarkedIds = ids;
      _savedStories = items;
    });
  }

  Future<void> _toggleBookmark(CardOut card) async {
    final added = await BookmarksStore.toggleBookmark(card);
    final items = await BookmarksStore.loadBookmarks();
    if (!mounted) return;
    setState(() {
      if (added) {
        _bookmarkedIds.add(card.id);
      } else {
        _bookmarkedIds.remove(card.id);
      }
      _savedStories = items;
    });
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(added ? 'Saved to bookmarks' : 'Removed from bookmarks'),
        duration: const Duration(seconds: 2),
      ),
    );
  }

  void _onScroll() {
    if (_scrollController.hasClients &&
        _scrollController.position.pixels >=
            _scrollController.position.maxScrollExtent - 200 &&
        !_isLoading &&
        !_isFetchingMore &&
        _hasMore) {
      _fetchFeed(refresh: false);
    }
  }

  Future<void> _fetchFeed({required bool refresh}) async {
    if (!mounted) return;

    if (refresh) {
      setState(() {
        _isLoading = true;
        _hasError = false;
        _offset = 0;
        _hasMore = true;
      });
    } else {
      setState(() {
        _isFetchingMore = true;
        _hasError = false;
      });
    }

    try {
      final currentTab = _tabs[_selectedTabIndex];
      String? categoryParam;
      if (currentTab != 'All' && currentTab != 'Top Stories') {
        categoryParam = currentTab;
      }

      final feed = await _newsService.getFeed(
        category: categoryParam,
        state: _selectedState,
        deviceId: _deviceId,
        lang: _selectedLanguage,
        q: _searchQuery.trim().isNotEmpty ? _searchQuery.trim() : null,
        offset: _offset,
        limit: _limit,
        refresh: refresh,
      );

      if (!mounted) return;

      setState(() {
        if (refresh) {
          _stories = feed.items;
        } else {
          _stories.addAll(feed.items);
        }

        _offset += feed.items.length;
        _hasMore = _offset < feed.total && feed.items.isNotEmpty;
        _isLoading = false;
        _isFetchingMore = false;
      });

      if (_selectedLanguage != 'en') {
        _translatePendingCards(_selectedLanguage, feed.items);
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _isLoading = false;
        _isFetchingMore = false;
        _hasError = true;
        _errorMessage = e.toString();
      });
    }
  }

  Future<void> _translatePendingCards(
    String targetLang,
    List<CardOut> loadedCards,
  ) async {
    final pendingIds = loadedCards
        .where((c) => !(c.hasTranslation && c.translationLanguage == targetLang))
        .map((c) => c.id)
        .take(18)
        .toList();
    if (pendingIds.isEmpty) return;

    const chunkSize = 3;
    for (var start = 0; start < pendingIds.length; start += chunkSize) {
      if (!mounted || _selectedLanguage != targetLang) return;
      final end = (start + chunkSize > pendingIds.length)
          ? pendingIds.length
          : start + chunkSize;
      final chunk = pendingIds.sublist(start, end);
      try {
        final translations = await _newsService.translateBatch(
          chunk,
          targetLang: targetLang,
        );
        if (!mounted ||
            _selectedLanguage != targetLang ||
            translations.isEmpty) {
          continue;
        }

        final byId = <String, Map<String, dynamic>>{};
        for (final item in translations) {
          final cid = item['card_id']?.toString();
          if (cid != null && cid.isNotEmpty) {
            byId[cid] = item;
          }
        }
        if (byId.isEmpty) continue;

        setState(() {
          _stories = _stories.map((c) {
            final payload = byId[c.id];
            return payload != null ? c.applyTranslationPayload(payload) : c;
          }).toList();
        });
      } catch (_) {
        // Fail closed cleanly; original text remains preserved.
      }
    }
  }

  Future<void> _openPreferences() async {
    final result = await Navigator.push(
      context,
      MaterialPageRoute(
        builder: (context) => PreferencesScreen(newsService: _newsService),
      ),
    );

    if (result == true) {
      final prefs = await SharedPreferences.getInstance();
      _selectedState = prefs.getString('selected_state');
      _selectedLanguage = prefs.getString('preferred_language') ?? 'en';
      _showOriginal = false;
      await _refreshBookmarks();
      _fetchFeed(refresh: true);
    }
  }

  void _openStoryDetail(CardOut card) {
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (context) => StoryDetailScreen(
          card: card,
          newsService: _newsService,
        ),
      ),
    ).then((_) => _refreshBookmarks());
  }

  void _selectCategory(int index) {
    if (_selectedTabIndex == index && _navIndex == 0) return;
    setState(() {
      _selectedTabIndex = index;
      _navIndex = 0;
    });
    _fetchFeed(refresh: true);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final lang = _selectedLanguage;

    return Scaffold(
      body: SafeArea(
        child: _buildMainView(theme, isDark),
      ),
      bottomNavigationBar: BottomNavigationBar(
        currentIndex: _navIndex,
        type: BottomNavigationBarType.fixed,
        backgroundColor: theme.cardColor,
        selectedItemColor: theme.colorScheme.primary,
        unselectedItemColor:
            isDark ? const Color(0xFF9CA3AF) : const Color(0xFF6B7280),
        selectedFontSize: 11.5,
        unselectedFontSize: 11.5,
        elevation: 4,
        onTap: (idx) {
          if (idx == 3) {
            _openPreferences();
            return;
          }
          if (idx == 1) {
            _refreshBookmarks();
          }
          setState(() => _navIndex = idx);
        },
        items: [
          BottomNavigationBarItem(
            icon: const Icon(Icons.home_outlined),
            activeIcon: const Icon(Icons.home),
            label: AppStrings.tr('home', lang: lang),
          ),
          BottomNavigationBarItem(
            icon: const Icon(Icons.bookmark_border),
            activeIcon: const Icon(Icons.bookmark),
            label: AppStrings.tr('saved', lang: lang),
          ),
          BottomNavigationBarItem(
            icon: const Icon(Icons.search),
            activeIcon: const Icon(Icons.search),
            label: AppStrings.tr('search', lang: lang),
          ),
          BottomNavigationBarItem(
            icon: const Icon(Icons.settings_outlined),
            activeIcon: const Icon(Icons.settings),
            label: AppStrings.tr('settings', lang: lang),
          ),
        ],
      ),
    );
  }

  Widget _buildInContentFilterBar(ThemeData theme, bool isDark) {
    final lang = _selectedLanguage;
    final activeCategory = _tabs[_selectedTabIndex];
    return Padding(
      padding: const EdgeInsets.fromLTRB(14, 10, 14, 4),
      child: Row(
        children: [
          OutlinedButton.icon(
            onPressed: _openFilterSheet,
            icon: const Icon(Icons.tune, size: 17),
            label: Text(AppStrings.tr('filters', lang: lang)),
            style: OutlinedButton.styleFrom(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(999)),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  Chip(
                    label: Text(
                      AppStrings.categoryLabel(activeCategory, lang: lang),
                      style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600),
                    ),
                    backgroundColor: theme.colorScheme.primary.withValues(alpha: 0.12),
                    side: BorderSide(color: theme.colorScheme.primary.withValues(alpha: 0.3)),
                    visualDensity: VisualDensity.compact,
                  ),
                  if (_selectedState != null && _selectedState!.trim().isNotEmpty) ...[
                    const SizedBox(width: 6),
                    Chip(
                      label: Text(_selectedState!, style: const TextStyle(fontSize: 12.5)),
                      visualDensity: VisualDensity.compact,
                    ),
                  ],
                ],
              ),
            ),
          ),
          IconButton(
            icon: const Icon(Icons.refresh, size: 20),
            tooltip: AppStrings.tr('refresh', lang: lang),
            onPressed: () => _fetchFeed(refresh: true),
          ),
        ],
      ),
    );
  }

  void _openFilterSheet() {
    final lang = _selectedLanguage;
    showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      builder: (ctx) {
        return SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 20),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  AppStrings.tr('all_categories', lang: lang),
                  style: Theme.of(ctx).textTheme.titleMedium,
                ),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: List.generate(_tabs.length, (index) {
                    final cat = _tabs[index];
                    final selected = _selectedTabIndex == index;
                    return ChoiceChip(
                      label: Text(AppStrings.categoryLabel(cat, lang: lang)),
                      selected: selected,
                      onSelected: (_) {
                        Navigator.pop(ctx);
                        _selectCategory(index);
                      },
                    );
                  }),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _buildMainView(ThemeData theme, bool isDark) {
    if (_navIndex == 1) {
      return _buildSavedView(theme, isDark);
    }
    if (_navIndex == 2) {
      return _buildSearchView(theme, isDark);
    }
    return Column(
      children: [
        if (_selectedLanguage != 'en' && _stories.isNotEmpty)
          _buildFeedTranslationBanner(),
        Expanded(child: _buildFeedBody(theme)),
      ],
    );
  }

  Widget _buildFeedTranslationBanner() {
    final langOpt = SupportedLanguages.byCode(_selectedLanguage);
    final langName = langOpt?.name ?? _selectedLanguage.toUpperCase();
    final hasAnyTranslated = _stories.any((c) => c.hasTranslation);
    final hasUnavailable =
        _stories.any((c) => c.translationStatus == 'unavailable');

    if (hasAnyTranslated) {
      return Padding(
        padding: const EdgeInsets.fromLTRB(14, 10, 14, 2),
        child: TranslationNoticeBanner(
          title: _showOriginal
              ? 'Original English shown'
              : 'Translated to $langName',
          subtitle: _showOriginal
              ? 'Showing original source text across cards.'
              : 'Unvalidated automated translation — tap to read original English.',
          isUnavailable: false,
          toggleLabel: _showOriginal ? 'Show Translation' : 'Show Original',
          onToggleOriginal: () => setState(() => _showOriginal = !_showOriginal),
        ),
      );
    }

    if (hasUnavailable) {
      return Padding(
        padding: const EdgeInsets.fromLTRB(14, 10, 14, 2),
        child: TranslationNoticeBanner(
          title: 'Original language shown',
          subtitle: 'Translation unavailable for one or more articles below.',
          isUnavailable: true,
        ),
      );
    }

    return const SizedBox.shrink();
  }

  Widget _buildSavedView(ThemeData theme, bool isDark) {
    if (_savedStories.isEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              const Icon(Icons.bookmark_border, size: 56, color: Colors.grey),
              const SizedBox(height: 14),
              Text('No saved stories yet', style: theme.textTheme.titleLarge),
              const SizedBox(height: 6),
              Text(
                'Bookmark any verified briefing to read it later.',
                textAlign: TextAlign.center,
                style: theme.textTheme.bodyMedium,
              ),
              const SizedBox(height: 16),
              ElevatedButton(
                onPressed: () => setState(() => _navIndex = 0),
                child: const Text('Browse Feed'),
              ),
            ],
          ),
        ),
      );
    }

    return ListView.builder(
      padding: const EdgeInsets.symmetric(vertical: 8),
      itemCount: _savedStories.length,
      itemBuilder: (context, index) {
        final card = _savedStories[index];
        return NewsCard(
          card: card,
          isBookmarked: true,
          onToggleBookmark: () => _toggleBookmark(card),
          showOriginal: _showOriginal,
          activeLanguageCode: _selectedLanguage,
          storyIndex: index + 1,
          storyTotal: _savedStories.length,
          onTap: () => _openStoryDetail(card),
        );
      },
    );
  }

  Widget _buildSearchView(ThemeData theme, bool isDark) {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(14, 12, 14, 8),
          child: TextField(
            controller: _searchController,
            autofocus: false,
            decoration: InputDecoration(
              hintText: AppStrings.tr('search_hint', lang: _selectedLanguage),
              prefixIcon: const Icon(Icons.search),
              suffixIcon: IconButton(
                icon: const Icon(Icons.clear),
                tooltip: 'Clear search',
                onPressed: () {
                  _searchController.clear();
                  setState(() => _searchQuery = '');
                  _fetchFeed(refresh: true);
                },
              ),
              filled: true,
              fillColor: theme.cardColor,
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(12),
                borderSide: BorderSide(color: theme.colorScheme.outline),
              ),
            ),
            onSubmitted: (val) {
              setState(() => _searchQuery = val);
              _fetchFeed(refresh: true);
            },
          ),
        ),
        Expanded(child: _buildFeedBody(theme)),
      ],
    );
  }

  Widget _buildFeedBody(ThemeData theme) {
    if (_isLoading) {
      return const Center(child: CircularProgressIndicator());
    }

    if (_hasError && _stories.isEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24.0),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              const Icon(Icons.cloud_off, size: 56, color: Colors.grey),
              const SizedBox(height: 16),
              Text('Network Error', style: theme.textTheme.titleLarge),
              const SizedBox(height: 8),
              Text(
                _errorMessage,
                textAlign: TextAlign.center,
                style: theme.textTheme.bodyMedium,
              ),
              const SizedBox(height: 20),
              ElevatedButton(
                onPressed: () => _fetchFeed(refresh: true),
                child: const Text('Retry'),
              ),
            ],
          ),
        ),
      );
    }

    if (_stories.isEmpty) {
      return RefreshIndicator(
        onRefresh: () => _fetchFeed(refresh: true),
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          children: [
            if (_navIndex == 0)
              _buildInContentFilterBar(theme, theme.brightness == Brightness.dark),
            const SizedBox(height: 80),
            const Icon(Icons.inbox_outlined, size: 56, color: Colors.grey),
            const SizedBox(height: 16),
            Text(
              AppStrings.tr('no_stories', lang: _selectedLanguage),
              textAlign: TextAlign.center,
              style: theme.textTheme.titleLarge,
            ),
            const SizedBox(height: 8),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 32),
              child: Text(
                AppStrings.tr('try_different', lang: _selectedLanguage),
                textAlign: TextAlign.center,
                style: theme.textTheme.bodyMedium,
              ),
            ),
          ],
        ),
      );
    }

    return RefreshIndicator(
      onRefresh: () => _fetchFeed(refresh: true),
      child: ListView.builder(
        controller: _scrollController,
        padding: const EdgeInsets.symmetric(vertical: 6),
        itemCount: (_navIndex == 0 ? 1 : 0) + _stories.length + (_hasMore ? 1 : 0),
        itemBuilder: (context, index) {
          if (_navIndex == 0 && index == 0) {
            return _buildInContentFilterBar(theme, theme.brightness == Brightness.dark);
          }
          final cardIndex = _navIndex == 0 ? index - 1 : index;
          if (cardIndex == _stories.length) {
            if (_hasError) {
              return Padding(
                padding: const EdgeInsets.all(16.0),
                child: Center(
                  child: ElevatedButton(
                    onPressed: () => _fetchFeed(refresh: false),
                    child: Text(AppStrings.tr('refresh', lang: _selectedLanguage)),
                  ),
                ),
              );
            }
            return const Padding(
              padding: EdgeInsets.all(16.0),
              child: Center(child: CircularProgressIndicator()),
            );
          }

          final card = _stories[cardIndex];
          return NewsCard(
            card: card,
            isBookmarked: _bookmarkedIds.contains(card.id),
            onToggleBookmark: () => _toggleBookmark(card),
            showOriginal: _showOriginal,
            activeLanguageCode: _selectedLanguage,
            storyIndex: cardIndex + 1,
            storyTotal: _stories.length,
            onTap: () => _openStoryDetail(card),
          );
        },
      ),
    );
  }
}
