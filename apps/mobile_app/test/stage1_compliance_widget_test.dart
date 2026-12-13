import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/api/news_service.dart';
import 'package:mobile_app/core/storage/bookmarks_store.dart';
import 'package:mobile_app/models/card.dart';
import 'package:mobile_app/models/card_source.dart';
import 'package:mobile_app/models/feed.dart';
import 'package:mobile_app/models/user_preferences.dart';
import 'package:mobile_app/screens/landing_onboarding_screen.dart';
import 'package:mobile_app/screens/legal_info_screen.dart';
import 'package:mobile_app/screens/news_feed_screen.dart';
import 'package:mobile_app/screens/preferences_screen.dart';
import 'package:mobile_app/screens/story_detail_screen.dart';
import 'package:mobile_app/widgets/news_card.dart';
import 'package:mobile_app/core/constants/supported_languages.dart';
import 'package:mobile_app/core/utils/text_sanitizer.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _CompliantFakeNewsService extends NewsService {
  _CompliantFakeNewsService() : super.withDio(Dio());

  final List<Map<String, dynamic>> submittedReports = [];
  String? lastLang;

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
    lastLang = lang;
    return FeedOut(items: const [], offset: offset, limit: limit, total: 0);
  }

  @override
  Future<UserPreferencesOut> getUserPreferences(String deviceId) async {
    return UserPreferencesOut(deviceId: deviceId, categoryOrder: ['National'], preferredLanguage: 'en');
  }

  @override
  Future<UserPreferencesOut> updateUserPreferences(
    String deviceId,
    List<String> categoryOrder, {
    String? preferredLanguage,
    String? preferredState,
  }) async {
    return UserPreferencesOut(
      deviceId: deviceId,
      categoryOrder: categoryOrder,
      preferredLanguage: preferredLanguage ?? 'en',
      preferredState: preferredState,
    );
  }

  @override
  Future<Map<String, dynamic>> submitCardReport({
    required String cardId,
    required String reason,
    String details = '',
    String? deviceId,
  }) async {
    submittedReports.add({'cardId': cardId, 'reason': reason, 'details': details});
    return {'status': 'queued_for_review', 'card_id': cardId, 'reason': reason};
  }

  @override
  Future<List<Map<String, dynamic>>> translateBatch(
    List<String> cardIds, {
    required String targetLang,
    String? targetScript,
    bool includeContent = false,
  }) async {
    return cardIds
        .map((id) => {
              'card_id': id,
              'target_language': targetLang,
              'status': 'translated',
              'rtl': targetLang == 'ur' || targetLang == 'sd',
              'translated_headline': 'ترجمہ شدہ سرخی',
              'translated_summary': 'اردو خلاصہ',
              'translated_why': 'اہمیت',
              'provider': 'bhashini',
            })
        .toList();
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    SharedPreferences.setMockInitialValues({});
  });

  test('CardOut parses official source, illustrative attribution, and translation fields', () {
    final card = CardOut.fromJson({
      'id': 'c-1',
      'headline': 'IMD Issues Coastal Monsoon Advisory',
      'summary': 'Official forecast update for coastal Andhra Pradesh.',
      'category': 'national',
      'verified_status': 'published',
      'verification_type': 'official_source',
      'corroboration_count': 1,
      'is_single_source': true,
      'objective_score': 80,
      'priority_score': 8,
      'importance_score': 75,
      'urgency_score': 70,
      'freshness_score': 90,
      'verification_score': 95,
      'personal_relevance_score': 50,
      'final_feed_score': 82,
      'priority_reason': 'Official weather advisory',
      'image_url': 'https://images.unsplash.com/photo-1',
      'image_author': 'Meera Nair',
      'image_author_url': 'https://unsplash.com/@meera?utm_source=newzz&utm_medium=referral',
      'image_is_illustrative': true,
      'image_caption': 'Illustrative image',
      'image_source_name': 'Unsplash',
      'image_source_url': 'https://unsplash.com/?utm_source=newzz&utm_medium=referral',
      'issuing_authority': 'India Meteorological Department (IMD)',
      'applicable_period': 'Dec 9-11, 2026',
      'translation_language': 'hi',
      'translation_status': 'translated',
      'translated_headline': 'आईएमडी ने तटीय मानसून सलाह जारी की',
      'translated_summary': 'तटीय आंध्र प्रदेश के लिए आधिकारिक मौसम पूर्वानुमान।',
      'rtl': false,
      'sources': [
        {
          'source_id': 'src-imd',
          'name': 'IMD',
          'url': 'https://mausam.imd.gov.in/bulletin',
          'trust_tier': '1',
          'url_type': 'direct',
          'provenance_status': 'verified_identity',
        }
      ],
    });

    expect(card.issuingAuthority, 'India Meteorological Department (IMD)');
    expect(card.applicablePeriod, 'Dec 9-11, 2026');
    expect(card.hasTranslation, isTrue);
    expect(card.effectiveHeadline(), 'आईएमडी ने तटीय मानसून सलाह जारी की');
    expect(card.effectiveHeadline(forceOriginal: true), 'IMD Issues Coastal Monsoon Advisory');
  });

  testWidgets('StoryDetailScreen shows Official Source disclosure, attribution, toggle, and report action', (tester) async {
    final svc = _CompliantFakeNewsService();
    final card = CardOut(
      id: 'official-card-1',
      headline: 'RBI Publishes Digital Payment Guidelines',
      summary: 'Direct regulatory circular summary.',
      category: 'national',
      verifiedStatus: 'published',
      verificationType: 'official_source',
      corroborationCount: 1,
      isSingleSource: true,
      publishedAt: DateTime(2026, 12, 9, 8, 0),
      objectiveScore: 70,
      priorityScore: 7,
      importanceScore: 70,
      urgencyScore: 60,
      freshnessScore: 80,
      verificationScore: 95,
      personalRelevanceScore: 50,
      finalFeedScore: 76,
      priorityReason: 'Affects digital payment users.',
      issuingAuthority: 'Reserve Bank of India (RBI)',
      imageUrl: 'https://images.unsplash.com/photo-demo',
      imageAuthor: 'Rohan Das',
      imageAuthorUrl: 'https://unsplash.com/@rohan?utm_source=newzz&utm_medium=referral',
      imageIsIllustrative: true,
      imageCaption: 'Illustrative image',
      imageSourceName: 'Unsplash',
      imageSourceUrl: 'https://unsplash.com/?utm_source=newzz&utm_medium=referral',
      translationLanguage: 'te',
      translationStatus: 'unavailable',
      sources: [
        CardSourceOut(
          sourceId: 'src-rbi',
          name: 'RBI',
          url: 'https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=10',
          trustTier: '1',
          urlType: 'direct',
          provenanceStatus: 'verified_identity',
        ),
      ],
    );

    await tester.pumpWidget(
      MaterialApp(
        home: StoryDetailScreen(card: card, newsService: svc),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.textContaining('Official Source: Reserve Bank of India (RBI)'), findsOneWidget);
    expect(find.text('Illustrative image'), findsOneWidget);
    expect(find.text('Photo by Rohan Das'), findsOneWidget);
    expect(find.text('on Unsplash'), findsOneWidget);
    expect(find.textContaining('Translation unavailable'), findsOneWidget);

    await tester.tap(find.byTooltip('Saved'));
    await tester.pumpAndSettle();
    expect(await BookmarksStore.isBookmarked('official-card-1'), isTrue);

    await tester.ensureVisible(find.byTooltip('Report Issue'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Report Issue'));
    await tester.pumpAndSettle();
    expect(find.text('Report Story Issue'), findsOneWidget);
    await tester.tap(find.text('Submit Report'));
    await tester.pumpAndSettle();
    expect(svc.submittedReports.length, 1);
    expect(svc.submittedReports.first['cardId'], 'official-card-1');
  });

  testWidgets('PreferencesScreen navigates cleanly to LegalInfoScreen', (tester) async {
    final svc = _CompliantFakeNewsService();
    await tester.pumpWidget(MaterialApp(home: PreferencesScreen(newsService: svc)));
    await tester.pumpAndSettle();

    expect(find.text('Reading Language'), findsWidgets);
    final legalBtn = find.text('NEWZZ · About & Privacy');
    await tester.scrollUntilVisible(legalBtn, 250.0, scrollable: find.byType(Scrollable).first);
    await tester.tap(legalBtn);
    await tester.pumpAndSettle();
    expect(find.byType(LegalInfoScreen), findsOneWidget);
    expect(find.text('Verification & Media Disclosures'), findsOneWidget);
  });

  testWidgets('LandingOnboarding has 23-language picker & 36 regions', (tester) async {
    final svc = _CompliantFakeNewsService();
    await tester.pumpWidget(MaterialApp(home: LandingOnboardingScreen(newsService: svc)));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    expect(find.text('Reading Language (23 Indian Languages)'), findsOneWidget);
    expect(SupportedLanguages.all.length, 23);
    expect(SupportedLanguages.isRtl('ur'), isTrue);
    expect(SupportedLanguages.isRtl('sd'), isTrue);
    expect(SupportedLanguages.isRtl('hi'), isFalse);
  });

  testWidgets('NewsCard renders Illustative attribution and NewsFeedScreen renders search & bookmarks controls', (tester) async {
    final svc = _CompliantFakeNewsService();
    final card = CardOut(
      id: 'card-nc-1',
      headline: 'National Grid Upgrade',
      summary: 'Substation capacity expanded across districts.',
      category: 'national',
      verifiedStatus: 'published',
      verificationType: 'cross_verified',
      corroborationCount: 2,
      isSingleSource: false,
      objectiveScore: 65,
      priorityScore: 6,
      importanceScore: 65,
      urgencyScore: 50,
      freshnessScore: 80,
      verificationScore: 90,
      personalRelevanceScore: 50,
      finalFeedScore: 70,
      priorityReason: 'Grid modernization.',
      imageUrl: 'https://images.unsplash.com/photo-grid',
      imageAuthor: 'Ananya Sen',
      imageAuthorUrl: 'https://unsplash.com/@ananya?utm_source=newzz&utm_medium=referral',
      imageIsIllustrative: true,
      imageCaption: 'Illustrative image',
      imageSourceName: 'Unsplash',
      imageSourceUrl: 'https://unsplash.com/?utm_source=newzz&utm_medium=referral',
      sources: [
        CardSourceOut(
          sourceId: 's1',
          name: 'Publisher A',
          url: 'https://example.org/a',
          trustTier: '1',
          urlType: 'direct',
          provenanceStatus: 'verified_identity',
        ),
      ],
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: NewsCard(card: card, onTap: () {}),
        ),
      ),
    );
    expect(find.text('Illustrative image'), findsOneWidget);
    expect(find.text('Photo by Ananya Sen'), findsOneWidget);

    await tester.pumpWidget(MaterialApp(home: NewsFeedScreen(newsService: svc)));
    await tester.pumpAndSettle();
    expect(find.text('Search'), findsOneWidget);
    expect(find.text('Saved'), findsOneWidget);
    expect(find.text('Filters'), findsOneWidget);
    expect(find.text('Settings'), findsOneWidget);
  });

  test('TextSanitizer.parseEditorialSummary extracts natural prose and key details without Q&A prefixes', () {
    const raw = 'What happened? NOAA hosted a ProTechnology Innovation Showcase.\n\n'
        'Who was involved? Over 200 attendees and six vendors.\n\n'
        'When and where? Nov 18, 2026 in Washington.\n\n'
        'Why did it happen? To demonstrate scientific data tools.\n\n'
        'What is still unknown? Unknown';
    final parsed = TextSanitizer.parseEditorialSummary('NOAA showcases ProTechnology innovation', raw);
    expect(parsed.narrative.contains('What happened?'), isFalse);
    expect(parsed.narrative.contains('Why did it happen?'), isFalse);
    expect(parsed.narrative, contains('NOAA hosted a ProTechnology Innovation Showcase.'));
    expect(parsed.keyDetails.any((d) => d.label == 'When & Where' && d.value == 'Nov 18, 2026 in Washington.'), isTrue);
    expect(parsed.keyDetails.any((d) => d.label == 'Involved'), isTrue);
    expect(parsed.keyDetails.any((d) => d.label == 'Open Questions'), isFalse);
  });

  testWidgets('CardOut.applyTranslationPayload applies Urdu RTL translation safely', (tester) async {
    final baseCard = CardOut(
      id: 'ur-1',
      headline: 'Cabinet Approves ₹500 Crore Metro Rail Project',
      summary: 'Expansion approved for 24 km corridor.',
      category: 'national',
      verifiedStatus: 'published',
      verificationType: 'official_source',
      corroborationCount: 1,
      isSingleSource: true,
      objectiveScore: 80,
      priorityScore: 8,
      importanceScore: 80,
      urgencyScore: 60,
      freshnessScore: 90,
      verificationScore: 95,
      personalRelevanceScore: 50,
      finalFeedScore: 80,
      priorityReason: 'Transit infrastructure expansion.',
      sources: [
        CardSourceOut(
          sourceId: 's1',
          name: 'PIB India',
          url: 'https://pib.gov.in/release/1',
          trustTier: '1',
          urlType: 'direct',
          provenanceStatus: 'verified_identity',
        ),
      ],
    );

    final translated = baseCard.applyTranslationPayload({
      'card_id': 'ur-1',
      'target_language': 'ur',
      'status': 'translated',
      'rtl': true,
      'translated_headline': 'کابینہ نے ₹500 کروڑ کے میٹرو ریل منصوبے کی منظوری دی',
      'translated_summary': '24 کلومیٹر کوریڈور کی توسیع کی منظوری۔',
      'translated_why': 'شہری ٹرانسپورٹ میں بہتری۔',
      'provider': 'indictrans2',
    });

    expect(translated.hasTranslation, isTrue);
    expect(translated.rtl, isTrue);
    expect(translated.effectiveHeadline(), contains('₹500'));

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: NewsCard(card: translated, onTap: () {}),
        ),
      ),
    );
    expect(find.textContaining('₹500'), findsOneWidget);
    final dirWidget = tester.widget<Directionality>(
      find.ancestor(
        of: find.textContaining('₹500'),
        matching: find.byType(Directionality),
      ).first,
    );
    expect(dirWidget.textDirection, TextDirection.rtl);
  });
}
