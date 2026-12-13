class ScriptVariant {
  final String code;
  final String label;
  final bool rtl;

  const ScriptVariant({
    required this.code,
    required this.label,
    required this.rtl,
  });
}

class LanguageOption {
  final String code;
  final String name;
  final String nativeName;
  final String script;
  final String defaultScriptCode;
  final bool rtl;

  const LanguageOption({
    required this.code,
    required this.name,
    required this.nativeName,
    required this.script,
    this.defaultScriptCode = '',
    required this.rtl,
  });

  String get displayLabel {
    if (code == 'en') return 'English (Original)';
    final rtlSuffix = rtl ? ' · RTL' : '';
    return '$nativeName · $name$rtlSuffix';
  }
}

class SupportedLanguages {
  static const List<LanguageOption> all = [
    LanguageOption(code: 'en', name: 'English', nativeName: 'English', script: 'Latin', rtl: false),
    LanguageOption(code: 'hi', name: 'Hindi', nativeName: 'हिन्दी', script: 'Devanagari', rtl: false),
    LanguageOption(code: 'te', name: 'Telugu', nativeName: 'తెలుగు', script: 'Telugu', rtl: false),
    LanguageOption(code: 'ta', name: 'Tamil', nativeName: 'தமிழ்', script: 'Tamil', rtl: false),
    LanguageOption(code: 'kn', name: 'Kannada', nativeName: 'ಕನ್ನಡ', script: 'Kannada', rtl: false),
    LanguageOption(code: 'ml', name: 'Malayalam', nativeName: 'മലയാളം', script: 'Malayalam', rtl: false),
    LanguageOption(code: 'mr', name: 'Marathi', nativeName: 'मराठी', script: 'Devanagari', rtl: false),
    LanguageOption(code: 'bn', name: 'Bengali', nativeName: 'বাংলা', script: 'Bengali', rtl: false),
    LanguageOption(code: 'gu', name: 'Gujarati', nativeName: 'ગુજરાતી', script: 'Gujarati', rtl: false),
    LanguageOption(code: 'pa', name: 'Punjabi', nativeName: 'ਪੰਜਾਬੀ', script: 'Gurmukhi', rtl: false),
    LanguageOption(code: 'or', name: 'Odia', nativeName: 'ଓଡ଼ିଆ', script: 'Odia', rtl: false),
    LanguageOption(code: 'as', name: 'Assamese', nativeName: 'অসমীয়া', script: 'Bengali/Assamese', rtl: false),
    LanguageOption(code: 'ur', name: 'Urdu', nativeName: 'اردو', script: 'Perso-Arabic', rtl: true),
    LanguageOption(code: 'sa', name: 'Sanskrit', nativeName: 'संस्कृतम्', script: 'Devanagari', rtl: false),
    LanguageOption(code: 'ne', name: 'Nepali', nativeName: 'नेपाली', script: 'Devanagari', rtl: false),
    LanguageOption(code: 'ks', name: 'Kashmiri', nativeName: 'कॉशुर / کٲشُر', script: 'Perso-Arabic / Devanagari', rtl: false),
    LanguageOption(code: 'kok', name: 'Konkani', nativeName: 'कोंकणी', script: 'Devanagari', rtl: false),
    LanguageOption(code: 'sd', name: 'Sindhi', nativeName: 'سنڌي', script: 'Perso-Arabic', rtl: true),
    LanguageOption(code: 'mni', name: 'Manipuri', nativeName: 'ꯃꯩꯇꯩꯂꯣꯟ / মৈতৈলোন্', script: 'Meetei Mayek / Bengali', rtl: false),
    LanguageOption(code: 'brx', name: 'Bodo', nativeName: 'बड़ो', script: 'Devanagari', rtl: false),
    LanguageOption(code: 'doi', name: 'Dogri', nativeName: 'डोगरी', script: 'Devanagari', rtl: false),
    LanguageOption(code: 'sat', name: 'Santali', nativeName: 'ᱥᱟᱱᱛᱟᱲᱤ', script: 'Ol Chiki', rtl: false),
    LanguageOption(code: 'mai', name: 'Maithili', nativeName: 'मैथिली', script: 'Devanagari', rtl: false),
  ];

  static LanguageOption? byCode(String? code) {
    if (code == null) return null;
    final normalized = code.trim().toLowerCase();
    for (final lang in all) {
      if (lang.code == normalized) return lang;
    }
    return null;
  }

  static String normalize(String? code) {
    return byCode(code)?.code ?? 'en';
  }

  static const Map<String, List<ScriptVariant>> scriptVariants = {
    'ks': [
      ScriptVariant(code: 'ks-Arab', label: 'Perso-Arabic (کٲشُر)', rtl: true),
      ScriptVariant(code: 'ks-Deva', label: 'Devanagari (कॉशुर)', rtl: false),
    ],
    'sd': [
      ScriptVariant(code: 'sd-Arab', label: 'Perso-Arabic (سنڌي)', rtl: true),
      ScriptVariant(code: 'sd-Deva', label: 'Devanagari (सिन्धी)', rtl: false),
    ],
    'mni': [
      ScriptVariant(code: 'mni-Mtei', label: 'Meetei Mayek (ꯃꯩꯇꯩꯂꯣꯟ)', rtl: false),
      ScriptVariant(code: 'mni-Beng', label: 'Bengali Script (মৈতৈলোন্)', rtl: false),
    ],
    'sat': [
      ScriptVariant(code: 'sat-Olck', label: 'Ol Chiki (ᱥᱟᱱᱛᱟᱲᱤ)', rtl: false),
    ],
  };

  static String defaultScriptFor(String? code) {
    final norm = normalize(code);
    final variants = scriptVariants[norm];
    if (variants != null && variants.isNotEmpty) {
      return variants.first.code;
    }
    return '';
  }

  static bool isRtl(String? code, {String? script}) {
    final norm = normalize(code);
    if (script != null && script.isNotEmpty) {
      final variants = scriptVariants[norm];
      if (variants != null) {
        for (final v in variants) {
          if (v.code.toLowerCase() == script.trim().toLowerCase()) {
            return v.rtl;
          }
        }
      }
    }
    return byCode(norm)?.rtl ?? false;
  }
}
