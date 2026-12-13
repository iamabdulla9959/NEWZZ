import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../constants/supported_languages.dart';

class AppLocaleState {
  final String languageCode;
  final String scriptCode;

  const AppLocaleState({
    required this.languageCode,
    this.scriptCode = '',
  });

  bool get isRtl => SupportedLanguages.isRtl(languageCode, script: scriptCode);

  @override
  bool operator ==(Object other) =>
      other is AppLocaleState &&
      other.languageCode == languageCode &&
      other.scriptCode == scriptCode;

  @override
  int get hashCode => Object.hash(languageCode, scriptCode);
}

final ValueNotifier<AppLocaleState> appLocaleNotifier =
    ValueNotifier<AppLocaleState>(const AppLocaleState(languageCode: 'en'));

class LocaleController {
  static const String _langKey = 'preferred_language';
  static const String _scriptKey = 'preferred_script';

  static Future<AppLocaleState> init() async {
    final prefs = await SharedPreferences.getInstance();
    final lang = SupportedLanguages.normalize(prefs.getString(_langKey));
    final savedScript = prefs.getString(_scriptKey) ?? '';
    final script = _resolveScript(lang, savedScript);
    final state = AppLocaleState(languageCode: lang, scriptCode: script);
    appLocaleNotifier.value = state;
    return state;
  }

  static Future<void> setLanguage(String languageCode, {String? scriptCode}) async {
    final normLang = SupportedLanguages.normalize(languageCode);
    final resolvedScript = _resolveScript(normLang, scriptCode ?? '');
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_langKey, normLang);
    if (resolvedScript.isNotEmpty) {
      await prefs.setString(_scriptKey, resolvedScript);
    } else {
      await prefs.remove(_scriptKey);
    }
    appLocaleNotifier.value = AppLocaleState(
      languageCode: normLang,
      scriptCode: resolvedScript,
    );
  }

  static String _resolveScript(String lang, String candidate) {
    final variants = SupportedLanguages.scriptVariants[lang];
    if (variants == null || variants.isEmpty) return '';
    for (final v in variants) {
      if (v.code.toLowerCase() == candidate.trim().toLowerCase()) {
        return v.code;
      }
    }
    return variants.first.code;
  }
}
