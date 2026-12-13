import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/api/news_service.dart';
import 'package:mobile_app/core/constants/supported_languages.dart';
import 'package:mobile_app/core/l10n/app_strings.dart';
import 'package:mobile_app/core/l10n/locale_controller.dart';
import 'package:mobile_app/main.dart';
import 'package:mobile_app/models/feed.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _EmptyFeedFakeService extends NewsService {
  _EmptyFeedFakeService() : super.withDio(Dio());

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
    return FeedOut(items: const [], offset: offset, limit: limit, total: 0);
  }
}

void main() {
  tearDown(() async {
    SharedPreferences.setMockInitialValues({});
    await LocaleController.setLanguage('en');
  });

  test('All 23 languages have complete non-English UI translations', () {
    expect(SupportedLanguages.all.length, 23);
    final enMap = AppStrings.rawMapFor('en')!;

    for (final lang in SupportedLanguages.all) {
      final map = AppStrings.rawMapFor(lang.code);
      expect(map, isNotNull, reason: 'Missing AppStrings map for ${lang.code}');
      for (final key in AppStrings.allKeys) {
        final val = map![key];
        expect(val, isNotNull, reason: 'Missing key "$key" for ${lang.code}');
        expect(val!.trim().isNotEmpty, isTrue,
            reason: 'Empty key "$key" for ${lang.code}');
        if (lang.code != 'en') {
          expect(val, isNot(equals(enMap[key])),
              reason: 'Key "$key" in ${lang.code} fell back to English');
        }
      }
    }
  });

  test('Explicit script variants and RTL rules work for ks, sd, mni, sat', () {
    expect(SupportedLanguages.isRtl('ur'), isTrue);
    expect(SupportedLanguages.isRtl('ks', script: 'ks-Arab'), isTrue);
    expect(SupportedLanguages.isRtl('ks', script: 'ks-Deva'), isFalse);
    expect(SupportedLanguages.isRtl('sd', script: 'sd-Arab'), isTrue);
    expect(SupportedLanguages.isRtl('sd', script: 'sd-Deva'), isFalse);
    expect(SupportedLanguages.isRtl('mni', script: 'mni-Mtei'), isFalse);
    expect(SupportedLanguages.isRtl('mni', script: 'mni-Beng'), isFalse);
    expect(SupportedLanguages.isRtl('sat', script: 'sat-Olck'), isFalse);
  });

  testWidgets('No persistent AppBar/TabBar/Quick Reels; Telugu locale updates UI',
      (WidgetTester tester) async {
    SharedPreferences.setMockInitialValues({'has_completed_onboarding': true});
    await LocaleController.setLanguage('en');

    await tester.pumpWidget(MyApp(
      hasCompletedOnboarding: true,
      newsService: _EmptyFeedFakeService(),
    ));
    await tester.pumpAndSettle();

    expect(find.byType(AppBar), findsNothing);
    expect(find.byType(TabBar), findsNothing);
    expect(find.text('Quick Reels View'), findsNothing);
    expect(find.text('Home'), findsOneWidget);
    expect(find.text('Saved'), findsOneWidget);
    expect(find.text('Search'), findsOneWidget);
    expect(find.text('Settings'), findsOneWidget);

    await LocaleController.setLanguage('te');
    await tester.pumpAndSettle();

    expect(find.text('హోమ్'), findsOneWidget);
    expect(find.text('సేవ్ చేసినవి'), findsOneWidget);
    expect(find.text('వెతకండి'), findsOneWidget);
    expect(find.text('సెట్టింగ్స్'), findsOneWidget);
  });
}
