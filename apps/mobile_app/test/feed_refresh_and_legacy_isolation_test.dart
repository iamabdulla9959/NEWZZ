import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mockito/mockito.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:mobile_app/api/news_service.dart';
import 'package:mobile_app/core/theme/app_theme.dart';
import 'package:mobile_app/screens/news_feed_screen.dart';
import 'api_health_service_test.mocks.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late MockDio mockDio;
  late NewsService service;

  setUp(() {
    SharedPreferences.setMockInitialValues({'selected_state': 'Goa'});
    mockDio = MockDio();
    service = NewsService.withDio(mockDio);
  });

  test('getFeed returns honest empty FeedOut on empty FastAPI response (no bundled feed.json fallback)', () async {
    when(mockDio.get('/feed', queryParameters: anyNamed('queryParameters'))).thenAnswer(
      (_) async => Response(
        requestOptions: RequestOptions(path: '/feed'),
        statusCode: 200,
        data: {
          'items': [],
          'offset': 0,
          'limit': 20,
          'total': 0,
          'fallback_used': false,
          'fallback_level': null,
          'empty_reason': 'no_eligible_stories',
        },
      ),
    );

    final result = await service.getFeed(category: 'state', state: 'Goa');
    expect(result.items, isEmpty);
    expect(result.total, 0);
    expect(result.emptyReason, 'no_eligible_stories');
  });

  test('triggerAdminIngestionRefresh sends authenticated POST /feed/refresh and rejects missing token', () async {
    expect(
      () => service.triggerAdminIngestionRefresh(adminToken: ''),
      throwsArgumentError,
    );

    when(mockDio.post('/feed/refresh', options: anyNamed('options'))).thenAnswer(
      (_) async => Response(
        requestOptions: RequestOptions(path: '/feed/refresh'),
        statusCode: 200,
        data: {'status': 'pending', 'request_id': 'req-123'},
      ),
    );

    final out = await service.triggerAdminIngestionRefresh(adminToken: 'secret-admin-key');
    expect(out['status'], 'pending');
    expect(out['request_id'], 'req-123');
    verify(mockDio.post('/feed/refresh', options: anyNamed('options'))).called(1);
  });

  testWidgets('Reader refresh fetches GET /feed only and never triggers /feed/refresh', (WidgetTester tester) async {
    when(mockDio.get('/feed', queryParameters: anyNamed('queryParameters'))).thenAnswer(
      (_) async => Response(
        requestOptions: RequestOptions(path: '/feed'),
        statusCode: 200,
        data: {'items': [], 'offset': 0, 'limit': 20, 'total': 0},
      ),
    );

    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.lightTheme,
        home: NewsFeedScreen(newsService: service),
      ),
    );
    await tester.pumpAndSettle();

    // Open More options menu and tap Refresh feed
    await tester.tap(find.byTooltip('More options'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Refresh feed'));
    await tester.pumpAndSettle();

    verify(mockDio.get('/feed', queryParameters: anyNamed('queryParameters'))).called(2);
    verifyNever(mockDio.get('/feed/refresh', queryParameters: anyNamed('queryParameters')));
    verifyNever(mockDio.post('/feed/refresh', options: anyNamed('options')));
  });
}
