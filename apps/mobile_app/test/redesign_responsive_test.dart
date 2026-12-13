import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/api/news_service.dart';
import 'package:mobile_app/core/l10n/app_strings.dart';
import 'package:mobile_app/core/theme/app_theme.dart';
import 'package:mobile_app/models/card.dart';
import 'package:mobile_app/models/card_source.dart';
import 'package:mobile_app/models/feed.dart';
import 'package:mobile_app/models/user_preferences.dart';
import 'package:mobile_app/screens/news_feed_screen.dart';
import 'package:mobile_app/screens/story_detail_screen.dart';
import 'package:mobile_app/widgets/news_card.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _RedesignFakeNewsService extends NewsService {
  _RedesignFakeNewsService(this.cards) : super.withDio(Dio());
  final List<CardOut> cards;

  @override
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
    return FeedOut(items: cards, offset: offset, limit: limit, total: cards.length);
  }

  @override
  Future<UserPreferencesOut> getUserPreferences(String deviceId) async {
    return UserPreferencesOut(deviceId: deviceId, categoryOrder: const ['Technology'], preferredLanguage: 'en');
  }
}

CardOut _sampleOfficialCard() => CardOut(
      id: 'noaa-1',
      headline: 'NOAA showcases ProTechnology innovation across atmospheric monitoring programs',
      summary:
          'What happened? NOAA hosted a ProTechnology Innovation Showcase featuring presentations about displaying complex scientific data.\n\n'
          'Who was involved? Over 200 attendees and six ProTech Prime vendors.\n\n'
          'When and where? Nov 18, 2026 in Silver Spring, Maryland.\n\n'
          'Why did it happen? To accelerate scientific data communication.',
      category: 'technology',
      verifiedStatus: 'published',
      verificationType: 'official_source',
      corroborationCount: 1,
      isSingleSource: true,
      publishedAt: DateTime(2026, 11, 23, 10, 0),
      newzzPublishedAt: DateTime(2026, 11, 23, 11, 0),
      objectiveScore: 72,
      priorityScore: 7,
      importanceScore: 72,
      urgencyScore: 45,
      freshnessScore: 88,
      verificationScore: 95,
      personalRelevanceScore: 50,
      finalFeedScore: 76,
      priorityReason: 'Demonstrates new public climate and weather visualization workflows.',
      issuingAuthority: 'National Oceanic and Atmospheric Administration (NOAA)',
      translationLanguage: 'hi',
      translationStatus: 'unavailable',
      sources: [
        CardSourceOut(
          sourceId: 'src-noaa',
          name: 'NOAA Climate & Environment Long Publisher Division Name',
          url: 'https://www.noaa.gov/news/protech-showcase-2026',
          trustTier: '1',
          urlType: 'direct',
          provenanceStatus: 'verified_identity',
        ),
      ],
    );

CardOut _sampleCorroboratedCard() => CardOut(
      id: 'ind-2',
      headline: "India's economy shows strong Q2 expansion across core industrial sectors",
      summary: 'GDP growth rises to 7.6% in July-September according to official quarterly statistics.',
      category: 'national',
      verifiedStatus: 'published',
      verificationType: 'cross_verified',
      corroborationCount: 2,
      isSingleSource: false,
      publishedAt: DateTime(2026, 11, 23, 8, 0),
      objectiveScore: 84,
      priorityScore: 8,
      importanceScore: 84,
      urgencyScore: 60,
      freshnessScore: 90,
      verificationScore: 96,
      personalRelevanceScore: 60,
      finalFeedScore: 84,
      priorityReason: 'Quarterly macroeconomic indicator affecting national policy.',
      sources: [
        CardSourceOut(
          sourceId: 's1',
          name: 'The Hindu',
          url: 'https://www.thehindu.com/business/q2',
          trustTier: '1',
          urlType: 'direct',
          provenanceStatus: 'verified_identity',
        ),
        CardSourceOut(
          sourceId: 's2',
          name: 'Reuters',
          url: 'https://www.reuters.com/world/india/q2',
          trustTier: '1',
          urlType: 'direct',
          provenanceStatus: 'verified_identity',
        ),
      ],
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    SharedPreferences.setMockInitialValues({'preferred_language': 'hi'});
    appThemeNotifier.value = ThemeMode.light;
  });

  for (final width in [320.0, 360.0, 390.0, 430.0]) {
    for (final textScale in [1.0, 1.3, 1.5]) {
      testWidgets('NewsCard & NewsFeedScreen have zero overflow at ${width}dp and ${textScale}x text scale', (tester) async {
        tester.view.physicalSize = Size(width, 844);
        tester.view.devicePixelRatio = 1.0;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);

        final svc = _RedesignFakeNewsService([_sampleOfficialCard(), _sampleCorroboratedCard()]);
        await tester.pumpWidget(
          MaterialApp(
            theme: AppTheme.lightTheme,
            builder: (ctx, child) => MediaQuery(
              data: MediaQuery.of(ctx).copyWith(textScaler: TextScaler.linear(textScale)),
              child: child!,
            ),
            home: NewsFeedScreen(newsService: svc),
          ),
        );
        await tester.pumpAndSettle();

        expect(tester.takeException(), isNull);
        expect(find.text('Official Source: National Oceanic and Atmospheric Administration (NOAA)'), findsOneWidget);
        expect(find.text(AppStrings.tr('read_full_story', lang: 'hi')), findsWidgets);
        expect(find.text(AppStrings.tr('home', lang: 'hi')), findsOneWidget);
        expect(find.text(AppStrings.tr('saved', lang: 'hi')), findsOneWidget);
        expect(find.text(AppStrings.tr('search', lang: 'hi')), findsOneWidget);
        expect(find.text(AppStrings.tr('settings', lang: 'hi')), findsOneWidget);
        await tester.scrollUntilVisible(
          find.text('Corroborated by 2+ Sources'),
          250,
          scrollable: find.descendant(
            of: find.byType(RefreshIndicator),
            matching: find.byType(Scrollable),
          ).first,
        );
        expect(tester.takeException(), isNull);
        expect(find.text('Corroborated by 2+ Sources'), findsOneWidget);
      });
    }
  }

  testWidgets('StoryDetailScreen renders natural Summary, Key Details, Official Source notice, and dark mode without errors', (tester) async {
    tester.view.physicalSize = const Size(360, 844);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final card = _sampleOfficialCard();
    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.darkTheme,
        builder: (ctx, child) => MediaQuery(
          data: MediaQuery.of(ctx).copyWith(textScaler: const TextScaler.linear(1.3)),
          child: child!,
        ),
        home: StoryDetailScreen(
          card: card,
          newsService: _RedesignFakeNewsService([card]),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text('Summary'), findsOneWidget);
    expect(find.text('Key Details'), findsOneWidget);
    expect(find.text('Why It Matters'), findsOneWidget);
    expect(find.text(AppStrings.tr('report_issue', lang: 'hi')), findsOneWidget);
    expect(find.text('Open Original Article'), findsOneWidget);
    expect(find.text(AppStrings.tr('sources_citations', lang: 'hi')), findsOneWidget);
    expect(find.textContaining('What happened?'), findsNothing);
    expect(find.textContaining('Translation unavailable. You are reading the original English content.'), findsOneWidget);
  });

  testWidgets('NewsCard handles missing summary, missing image, and single-source Developing badge cleanly', (tester) async {
    final minimalCard = CardOut(
      id: 'min-1',
      headline: 'Short headline without summary',
      summary: '',
      category: 'science',
      verifiedStatus: 'published',
      verificationType: 'single_source',
      corroborationCount: 1,
      isSingleSource: true,
      objectiveScore: 50,
      priorityScore: 5,
      importanceScore: 50,
      urgencyScore: 40,
      freshnessScore: 50,
      verificationScore: 50,
      personalRelevanceScore: 50,
      finalFeedScore: 50,
      priorityReason: '',
      sources: const [],
    );

    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(body: NewsCard(card: minimalCard, onTap: () {})),
      ),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('Developing · Single Source'), findsOneWidget);
    expect(find.text('Date unavailable'), findsOneWidget);
    expect(find.text('Unknown source'), findsOneWidget);
  });
}
