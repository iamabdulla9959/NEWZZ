import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'api/news_service.dart';
import 'screens/news_feed_screen.dart';
import 'screens/landing_onboarding_screen.dart';
import 'core/l10n/locale_controller.dart';
import 'core/theme/app_theme.dart';

void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await AppTheme.initTheme();
  await LocaleController.init();
  final prefs = await SharedPreferences.getInstance();
  final hasCompletedOnboarding = prefs.getBool('has_completed_onboarding') ?? false;
  runApp(MyApp(hasCompletedOnboarding: hasCompletedOnboarding));
}

class MyApp extends StatelessWidget {
  final bool hasCompletedOnboarding;
  final NewsService? newsService;
  const MyApp({super.key, this.hasCompletedOnboarding = false, this.newsService});

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<ThemeMode>(
      valueListenable: appThemeNotifier,
      builder: (context, currentMode, _) {
        return ValueListenableBuilder<AppLocaleState>(
          valueListenable: appLocaleNotifier,
          builder: (context, localeState, _) {
            return MaterialApp(
              title: 'NEWZZ',
              debugShowCheckedModeBanner: false,
              theme: AppTheme.lightTheme,
              darkTheme: AppTheme.darkTheme,
              themeMode: currentMode,
              builder: (context, child) {
                return Directionality(
                  textDirection: localeState.isRtl ? TextDirection.rtl : TextDirection.ltr,
                  child: child ?? const SizedBox.shrink(),
                );
              },
              home: hasCompletedOnboarding
                  ? NewsFeedScreen(newsService: newsService)
                  : LandingOnboardingScreen(newsService: newsService),
            );
          },
        );
      },
    );
  }
}
