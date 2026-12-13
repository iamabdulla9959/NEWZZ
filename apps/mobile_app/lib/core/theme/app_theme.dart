import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

final ValueNotifier<ThemeMode> appThemeNotifier = ValueNotifier<ThemeMode>(ThemeMode.light);

class AppTheme {
  static const Color brandRedLight = Color(0xFFD9232D);
  static const Color brandRedDark = Color(0xFFFF4D5E);
  static const Color ctaRed = Color(0xFFD9232D);

  // Subtle neutral & status tokens matching the clean red-and-white editorial system
  static const Color lightCanvas = Color(0xFFF7F8FA);
  static const Color darkCanvas = Color(0xFF0E1015);

  static const Color lightCard = Color(0xFFFFFFFF);
  static const Color darkCard = Color(0xFF171920);

  static const Color lightBorder = Color(0xFFE5E7EB);
  static const Color darkBorder = Color(0xFF2B2F3A);

  static const Color textPrimaryLight = Color(0xFF111827);
  static const Color textSecondaryLight = Color(0xFF4B5563);
  static const Color textMutedLight = Color(0xFF4B5563);

  static const Color textPrimaryDark = Color(0xFFF9FAFB);
  static const Color textSecondaryDark = Color(0xFFD1D5DB);
  static const Color textMutedDark = Color(0xFF9CA3AF);

  static Future<void> initTheme() async {
    final prefs = await SharedPreferences.getInstance();
    final savedMode = prefs.getString('app_theme_mode');
    if (savedMode == 'dark') {
      appThemeNotifier.value = ThemeMode.dark;
    } else {
      appThemeNotifier.value = ThemeMode.light;
    }
  }

  static Future<void> toggleTheme() async {
    final newMode = appThemeNotifier.value == ThemeMode.dark ? ThemeMode.light : ThemeMode.dark;
    appThemeNotifier.value = newMode;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('app_theme_mode', newMode == ThemeMode.dark ? 'dark' : 'light');
  }

  static const List<String> indicFontFallbacks = [
    'Noto Sans',
    'Noto Sans Telugu',
    'Noto Sans Devanagari',
    'Noto Sans Tamil',
    'Noto Sans Kannada',
    'Noto Sans Malayalam',
    'Noto Sans Bengali',
    'Noto Sans Gujarati',
    'Noto Sans Gurmukhi',
    'Noto Sans Oriya',
    'Noto Nastaliq Urdu',
    'Noto Naskh Arabic',
    'Noto Sans Meetei Mayek',
    'Noto Sans Ol Chiki',
    'sans-serif',
  ];

  static const TextTheme _lightTextTheme = TextTheme(
    headlineSmall: TextStyle(
      color: textPrimaryLight,
      fontSize: 21,
      fontWeight: FontWeight.w700,
      letterSpacing: -0.25,
      height: 1.28,
      fontFamilyFallback: indicFontFallbacks,
    ),
    titleLarge: TextStyle(
      color: textPrimaryLight,
      fontSize: 19,
      fontWeight: FontWeight.w600,
      height: 1.32,
      fontFamilyFallback: indicFontFallbacks,
    ),
    titleMedium: TextStyle(
      color: textPrimaryLight,
      fontSize: 17,
      fontWeight: FontWeight.w600,
      height: 1.32,
      fontFamilyFallback: indicFontFallbacks,
    ),
    bodyLarge: TextStyle(
      color: Color(0xFF1F2937),
      fontSize: 15.5,
      fontWeight: FontWeight.w400,
      height: 1.52,
      fontFamilyFallback: indicFontFallbacks,
    ),
    bodyMedium: TextStyle(
      color: textSecondaryLight,
      fontSize: 14.5,
      fontWeight: FontWeight.w400,
      height: 1.46,
      fontFamilyFallback: indicFontFallbacks,
    ),
    bodySmall: TextStyle(
      color: textMutedLight,
      fontSize: 12.5,
      fontWeight: FontWeight.w400,
      height: 1.35,
      fontFamilyFallback: indicFontFallbacks,
    ),
  );

  static const TextTheme _darkTextTheme = TextTheme(
    headlineSmall: TextStyle(
      color: textPrimaryDark,
      fontSize: 21,
      fontWeight: FontWeight.w700,
      letterSpacing: -0.25,
      height: 1.28,
      fontFamilyFallback: indicFontFallbacks,
    ),
    titleLarge: TextStyle(
      color: textPrimaryDark,
      fontSize: 19,
      fontWeight: FontWeight.w600,
      height: 1.32,
      fontFamilyFallback: indicFontFallbacks,
    ),
    titleMedium: TextStyle(
      color: textPrimaryDark,
      fontSize: 17,
      fontWeight: FontWeight.w600,
      height: 1.32,
      fontFamilyFallback: indicFontFallbacks,
    ),
    bodyLarge: TextStyle(
      color: Color(0xFFE5E7EB),
      fontSize: 15.5,
      fontWeight: FontWeight.w400,
      height: 1.52,
      fontFamilyFallback: indicFontFallbacks,
    ),
    bodyMedium: TextStyle(
      color: textSecondaryDark,
      fontSize: 14.5,
      fontWeight: FontWeight.w400,
      height: 1.46,
      fontFamilyFallback: indicFontFallbacks,
    ),
    bodySmall: TextStyle(
      color: textMutedDark,
      fontSize: 12.5,
      fontWeight: FontWeight.w400,
      height: 1.35,
      fontFamilyFallback: indicFontFallbacks,
    ),
  );

  static ThemeData get lightTheme {
    return ThemeData(
      useMaterial3: true,
      brightness: Brightness.light,
      scaffoldBackgroundColor: lightCanvas,
      cardColor: lightCard,
      primaryColor: brandRedLight,
      colorScheme: const ColorScheme.light(
        primary: brandRedLight,
        onPrimary: Colors.white,
        secondary: Color(0xFFE53935),
        onSecondary: Colors.white,
        surface: lightCard,
        onSurface: textPrimaryLight,
        outline: lightBorder,
        surfaceContainerHighest: Color(0xFFF1F5F9),
      ),
      appBarTheme: const AppBarTheme(
        backgroundColor: lightCard,
        foregroundColor: textPrimaryLight,
        elevation: 0,
        scrolledUnderElevation: 0.5,
        surfaceTintColor: Colors.transparent,
      ),
      cardTheme: CardThemeData(
        color: lightCard,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(14),
          side: const BorderSide(color: lightBorder, width: 1),
        ),
      ),
      tabBarTheme: const TabBarThemeData(
        indicatorColor: brandRedLight,
        labelColor: brandRedLight,
        unselectedLabelColor: textMutedLight,
        indicatorSize: TabBarIndicatorSize.label,
      ),
      dividerTheme: const DividerThemeData(
        color: Color(0xFFE5E7EB),
        thickness: 1,
      ),
      textTheme: _lightTextTheme,
    );
  }

  static ThemeData get darkTheme {
    return ThemeData(
      useMaterial3: true,
      brightness: Brightness.dark,
      scaffoldBackgroundColor: darkCanvas,
      cardColor: darkCard,
      primaryColor: brandRedDark,
      colorScheme: const ColorScheme.dark(
        primary: brandRedDark,
        onPrimary: Colors.white,
        secondary: Color(0xFFFF5252),
        onSecondary: Colors.white,
        surface: darkCard,
        onSurface: textPrimaryDark,
        outline: darkBorder,
        surfaceContainerHighest: Color(0xFF222631),
      ),
      appBarTheme: const AppBarTheme(
        backgroundColor: Color(0xFF13151B),
        foregroundColor: textPrimaryDark,
        elevation: 0,
        scrolledUnderElevation: 0.5,
        surfaceTintColor: Colors.transparent,
      ),
      cardTheme: CardThemeData(
        color: darkCard,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(14),
          side: const BorderSide(color: darkBorder, width: 1),
        ),
      ),
      tabBarTheme: const TabBarThemeData(
        indicatorColor: brandRedDark,
        labelColor: brandRedDark,
        unselectedLabelColor: textMutedDark,
        indicatorSize: TabBarIndicatorSize.label,
      ),
      dividerTheme: const DividerThemeData(
        color: Color(0xFF252833),
        thickness: 1,
      ),
      textTheme: _darkTextTheme,
    );
  }
}
