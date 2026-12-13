"""Conservative factual-integrity and script checks for backend news translations.

Translation is rejected when protected factual tokens drift, when output uses the
wrong script, or when LLM reasoning/language-bleed leaks into the translation.
Callers must show the original source text on rejection; this module never
substitutes a guessed value.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any


@dataclass(frozen=True)
class LanguageSpec:
    code: str
    name: str
    native: str
    script: str
    rtl: bool
    unicode_ranges: tuple[tuple[int, int], ...]
    bhashini_code: str
    indictrans2_code: str


SUPPORTED_LANGUAGES: tuple[LanguageSpec, ...] = (
    LanguageSpec("en", "English", "English", "Latin", False, ((0x0041, 0x007A),), "en", "eng_Latn"),
    LanguageSpec("hi", "Hindi", "हिन्दी", "Devanagari", False, ((0x0900, 0x097F),), "hi", "hin_Deva"),
    LanguageSpec("te", "Telugu", "తెలుగు", "Telugu", False, ((0x0C00, 0x0C7F),), "te", "tel_Telu"),
    LanguageSpec("ta", "Tamil", "தமிழ்", "Tamil", False, ((0x0B80, 0x0BFF),), "ta", "tam_Taml"),
    LanguageSpec("kn", "Kannada", "ಕನ್ನಡ", "Kannada", False, ((0x0C80, 0x0CFF),), "kn", "kan_Knda"),
    LanguageSpec("ml", "Malayalam", "മലയാളം", "Malayalam", False, ((0x0D00, 0x0D7F),), "ml", "mal_Mlym"),
    LanguageSpec("mr", "Marathi", "मराठी", "Devanagari", False, ((0x0900, 0x097F),), "mr", "mar_Deva"),
    LanguageSpec("bn", "Bengali", "বাংলা", "Bengali", False, ((0x0980, 0x09FF),), "bn", "ben_Beng"),
    LanguageSpec("gu", "Gujarati", "ગુજરાતી", "Gujarati", False, ((0x0A80, 0x0AFF),), "gu", "guj_Gujr"),
    LanguageSpec("pa", "Punjabi", "ਪੰਜਾਬੀ", "Gurmukhi", False, ((0x0A00, 0x0A7F),), "pa", "pan_Guru"),
    LanguageSpec("or", "Odia", "ଓଡ଼ିଆ", "Odia", False, ((0x0B00, 0x0B7F),), "or", "ory_Orya"),
    LanguageSpec("as", "Assamese", "অসমীয়া", "Bengali/Assamese", False, ((0x0980, 0x09FF),), "as", "asm_Beng"),
    LanguageSpec("ur", "Urdu", "اردو", "Perso-Arabic", True, ((0x0600, 0x06FF), (0x0750, 0x077F)), "ur", "urd_Arab"),
    LanguageSpec("sa", "Sanskrit", "संस्कृतम्", "Devanagari", False, ((0x0900, 0x097F),), "sa", "san_Deva"),
    LanguageSpec("ne", "Nepali", "नेपाली", "Devanagari", False, ((0x0900, 0x097F),), "ne", "npi_Deva"),
    LanguageSpec("ks", "Kashmiri", "कॉशुर / کٲشُر", "Perso-Arabic / Devanagari", False, ((0x0600, 0x06FF), (0x0900, 0x097F)), "ks", "kas_Arab"),
    LanguageSpec("kok", "Konkani", "कोंकणी", "Devanagari", False, ((0x0900, 0x097F),), "gom", "gom_Deva"),
    LanguageSpec("sd", "Sindhi", "سنڌي", "Perso-Arabic", True, ((0x0600, 0x06FF), (0x0750, 0x077F)), "sd", "snd_Arab"),
    LanguageSpec("mni", "Manipuri", "ꯃꯩꯇꯩꯂꯣꯟ / মৈতৈলোন্", "Meetei Mayek / Bengali", False, ((0xABC0, 0xABFF), (0xAAE0, 0xAAFF), (0x0980, 0x09FF)), "mni", "mni_Mtei"),
    LanguageSpec("brx", "Bodo", "बड़ो", "Devanagari", False, ((0x0900, 0x097F),), "brx", "brx_Deva"),
    LanguageSpec("doi", "Dogri", "डोगरी", "Devanagari", False, ((0x0900, 0x097F),), "doi", "doi_Deva"),
    LanguageSpec("sat", "Santali", "ᱥᱟᱱᱛᱟᱲᱤ", "Ol Chiki", False, ((0x1C50, 0x1C7F),), "sat", "sat_Olck"),
    LanguageSpec("mai", "Maithili", "मैथिली", "Devanagari", False, ((0x0900, 0x097F),), "mai", "mai_Deva"),
)

LANGUAGE_BY_CODE: dict[str, LanguageSpec] = {lang.code: lang for lang in SUPPORTED_LANGUAGES}
RTL_LANGUAGES: frozenset[str] = frozenset(lang.code for lang in SUPPORTED_LANGUAGES if lang.rtl)

# Explicit locale + script variants for multi-script languages (Kashmiri, Sindhi, Manipuri) and Santali
SCRIPT_VARIANTS: dict[str, tuple[dict[str, Any], ...]] = {
    "ks": (
        {"script_code": "Arab", "locale_tag": "ks-Arab", "name": "Perso-Arabic", "rtl": True, "unicode_ranges": ((0x0600, 0x06FF), (0x0750, 0x077F))},
        {"script_code": "Deva", "locale_tag": "ks-Deva", "name": "Devanagari", "rtl": False, "unicode_ranges": ((0x0900, 0x097F),)},
    ),
    "sd": (
        {"script_code": "Arab", "locale_tag": "sd-Arab", "name": "Perso-Arabic", "rtl": True, "unicode_ranges": ((0x0600, 0x06FF), (0x0750, 0x077F))},
        {"script_code": "Deva", "locale_tag": "sd-Deva", "name": "Devanagari", "rtl": False, "unicode_ranges": ((0x0900, 0x097F),)},
    ),
    "mni": (
        {"script_code": "Mtei", "locale_tag": "mni-Mtei", "name": "Meetei Mayek", "rtl": False, "unicode_ranges": ((0xABC0, 0xABFF), (0xAAE0, 0xAAFF))},
        {"script_code": "Beng", "locale_tag": "mni-Beng", "name": "Bengali", "rtl": False, "unicode_ranges": ((0x0980, 0x09FF),)},
    ),
    "sat": (
        {"script_code": "Olck", "locale_tag": "sat-Olck", "name": "Ol Chiki", "rtl": False, "unicode_ranges": ((0x1C50, 0x1C7F),)},
    ),
}


def resolve_language_and_script(lang_input: str, script_input: str | None = None) -> tuple[str, str | None, bool, tuple[tuple[int, int], ...]]:
    """Parses base language code and optional script variant (e.g. 'ks-Deva', 'sd-Arab', 'mni-Mtei')."""
    raw = (lang_input or "en").strip()
    parts = re.split(r"[-_]", raw)
    base = parts[0].lower()
    explicit_script = (script_input or (parts[1] if len(parts) > 1 else "")).strip().capitalize() or None
    spec = LANGUAGE_BY_CODE.get(base)
    if spec is None:
        return base, explicit_script, False, ()
    variants = SCRIPT_VARIANTS.get(base)
    if variants:
        if explicit_script:
            for v in variants:
                if v["script_code"].lower() == explicit_script.lower():
                    return base, v["script_code"], bool(v["rtl"]), tuple(v["unicode_ranges"])
        # Default to primary variant when no explicit script override supplied
        first = variants[0]
        if base == "ks" and not explicit_script:
            # Kashmiri accepts both Arab and Deva unless explicitly requested
            return base, None, spec.rtl, spec.unicode_ranges
        return base, first["script_code"] if explicit_script else None, bool(first["rtl"]) if base == "sd" else spec.rtl, spec.unicode_ranges
    return base, explicit_script, spec.rtl, spec.unicode_ranges

# Unicode digit blocks mapped to ASCII 0-9 for cross-script numeric integrity checks
_DIGIT_TRANSLATION: dict[int, str] = {}
for _base in (
    0x0660,  # Arabic-Indic
    0x06F0,  # Extended Arabic-Indic (Urdu/Sindhi)
    0x0966,  # Devanagari
    0x09E6,  # Bengali / Assamese
    0x0A66,  # Gurmukhi
    0x0AE6,  # Gujarati
    0x0B66,  # Odia
    0x0BE6,  # Tamil
    0x0C66,  # Telugu
    0x0CE6,  # Kannada
    0x0D66,  # Malayalam
    0x1C50,  # Ol Chiki
):
    for _offset in range(10):
        _DIGIT_TRANSLATION[_base + _offset] = str(_offset)

_CURRENCY_AMOUNT = re.compile(
    r"(?P<currency>\u20b9|\u20ac|\u00a3|\u00a5|\bINR\b|\bRs\.?|\bUSD\b|US\$|\$)\s*(?P<amount>[\d,]+(?:\.\d+)?)",
    re.IGNORECASE,
)
_CURRENCY_SYMBOLS = re.compile(r"(\u20b9|\u20ac|\u00a3|\u00a5|\bINR\b|\bUSD\b|US\$|\$)")
_NUMBER = re.compile(r"(?<![0-9A-Za-z_])[+-]?\d[\d,]*(?:\.\d+)?(?![0-9A-Za-z_])")
_UNIT = re.compile(
    r"(?<!\w)(?:%|percent(?:age)?|km/h|km|kilomet(?:er|re)s?|kg|kilograms?|g|grams?|\u00b0[CF]|crore|lakh|million|billion)(?!\w)",
    re.IGNORECASE,
)
_DATE = re.compile(
    r"\b(?:\d{1,4}[-/]\d{1,2}[-/]\d{1,4}|\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{2,4})\b",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"\b(?:not|no|never|denied|deny|without|failed to|didn't|doesn't|won't|cannot|can't)\b",
    re.IGNORECASE,
)
_INDIC_NEGATION = re.compile(
    r"(?:(?:^|[\s\"'\u201c\u201d,;:(])(?:नहीं|नहि|नाही|नाहीत|नको|नये|कधीच नाही|कदापि नहीं|मना|बिना|शिवाय|"
    r"కాదు|లేదు|లేరు|వద్దు|లేదని|లేకుండా|"
    r"இல்லை|அல்ல|வேண்டாம்|கூடாது|இல்லாமல்|"
    r"ಇಲ್ಲ|ಅಲ್ಲ|ಬೇಡ|ಕೂಡದು|ಇಲ್ಲದೆ|"
    r"ഇല്ല|അല്ല|വേണ്ട|കൂടാതെ|"
    r"না|নয়|নি|নাই|নহয়|ছাড়াই|ছাড়া|"
    r"નહીં|નથી|ના પાડી|વિના|"
    r"ਨਹੀਂ|ਨਾ|ਬਿਨਾਂ|"
    r"ନାହିଁ|ନୁହେଁ|ବିନା|"
    r"نہیں|نہ|نه|نہيں|ناهي|ڪونه|بغیر|"
    r"ᱵᱟᱝ|ᱟᱞᱚ|"
    r"गैया|नङा|कोनी|"
    r"नि|नइ|नाहि|नाहीं|"
    r"not|no|never|denied|without|cannot|can't|didn't|doesn't|won't)(?=$|[\s\"'\u201c\u201d।,.;:!?)\-])"
    r"|(?:शिवाय|विना|रहित|छাড়াই|ନାହିଁ|లేదు|కాదు|இல்லை|வில்லை|ಇಲ್ಲ|ಲಿಲ್ಲ|ില്ല|ല്ല)(?=$|[\s\"'\u201c\u201d।,.;:!?)\-]))",
    re.UNICODE,
)
_QUOTED = re.compile(r"[\"\u201c\u00ab](.*?)[\"\u201d\u00bb]")

_MULTILINGUAL_UNIT_EQUIV: dict[str, tuple[str, ...]] = {
    "%": ("%", "٪", "percent", "percentage", "प्रतिशत", "फीसदी", "फीसद", "शतांश", "जौखोन्दो", "ಶೇಕಡಾ", "శాతం", "சதவீதம்", "শতাংশ", "ટકા", "ਫ਼ੀਸਦੀ", "ଶତକଡ଼ା", "فیصد", "فیصدی", "سیکڙو", "ᱥᱟᱭᱠᱚᱲᱟ", "ꯆꯥꯗ"),
    "crore": ("crore", "crores", "करोड़", "करोड", "कोटी", "कोटि", "कौरड़", "कौटि", "కోట్ల", "కోటి", "கோடி", "ಕೋಟಿ", "കോടി", "কোটি", "કરોડ", "ਕਰੋੜ", "କୋଟି", "کروڑ", "کرور", "ڪروڙ", "कौरड", "ᱠᱚᱨᱚᱲ", "ꯀꯣꯇꯤ"),
    "lakh": ("lakh", "lakhs", "लाख", "लक्ष", "लख", "लख", "లక్షల", "లక్ష", "லட்சம்", "ಲಕ್ಷ", "ലക്ഷം", "লক্ষ", "লাখ", "લાખ", "ਲੱਖ", "ଲକ୍ଷ", "لاکھ", "لکھ", "لک", "ᱞᱟᱠᱷ"),
    "km/h": ("km/h", "kmph", "किमी/घंटा", "కి.మీ/గం", "கி.மீ/மணி", "କିମି/ଘଣ୍ଟା", "किमी/तास", "কিমি/ঘণ্টা", "کلومیٹر فی گھنٹہ"),
    "km": ("km", "kilometre", "kilometres", "kilometer", "kilometers", "किमी", "किलोमीटर", "కి.మీ", "கி.மீ", "ಕಿ.ಮೀ", "കി.മീ", "কিমি", "કિમી", "ਕਿਲੋਮੀਟਰ", "କିମି", "کلومیٹر"),
    "kg": ("kg", "kilogram", "kilograms", "किलो", "किलोग्राम", "కిలో", "கிலோ", "ಕೆಜಿ", "കിലോ", "কেজি", "કિલો", "ਕਿਲੋ", "କିଲୋ", "کلوگرام"),
}

_META_LEAKAGE = re.compile(
    r"(?:\bWait,|\bLet's write\b|\bOutput ONLY\b|\bHere is the translation\b|\bAs an AI\b|\bI cannot translate\b|\bTranslation:\s|```)",
    re.IGNORECASE,
)

# Common Hindi-only grammatical markers used to detect when an LLM silently falls back to Hindi
# for distinct languages like Sanskrit, Bodo, Dogri, or Santali.
_HINDI_BLEED_MARKERS = re.compile(r"(?:^|\s)(?:ने|को|की|के|में|है|हैं|था|थी|थे|किया|गया|हुई|दिया|रहा|रही)(?=\s|[।,.!?]|$)")
_DOGRI_MARKERS = re.compile(r"(?:^|\s)(?:दा|गी|थमां|दित्ता|दित्ती|दित्ते|होआ|होई|नेईं|आखेआ|करदा|करदी|करदे|सक्दा|तुस|एह्|ऐ)(?=\s|[।,.!?]|$)")


def normalize_digits(text: str) -> str:
    """Converts localized Indic/Perso-Arabic numerals to ASCII digits."""
    return (text or "").translate(_DIGIT_TRANSLATION)


def _in_unicode_ranges(ch: str, ranges: tuple[tuple[int, int], ...]) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in ranges)


def validate_target_script(translated: str, target_lang: str) -> tuple[bool, list[str]]:
    """Checks that translated text uses the expected script and has no meta/draft leakage."""
    spec = LANGUAGE_BY_CODE.get(target_lang)
    if spec is None:
        return False, [f"unsupported_language:{target_lang}"]
    if not translated or not translated.strip():
        return False, ["empty_translation"]
    if "\ufffd" in translated:
        return False, ["corrupted_unicode_replacement_char"]
    if _META_LEAKAGE.search(translated):
        return False, ["llm_meta_leakage"]

    if target_lang == "en":
        return True, []

    letters = [ch for ch in translated if ch.isalpha()]
    if not letters:
        return False, ["no_alphabetic_content"]

    target_script_chars = sum(1 for ch in letters if _in_unicode_ranges(ch, spec.unicode_ranges))
    ratio = target_script_chars / max(len(letters), 1)
    # Allow Latin acronyms (RBI, ISRO, COVID, AI, GDP, etc.) and short mixed-entity headlines,
    # while rejecting responses that stayed in English or switched to an unrelated script.
    if target_script_chars == 0 or ratio < 0.30:
        return False, [f"wrong_script_or_untranslated:{target_lang}"]

    # Detect Hindi fallback bleed on languages where LLMs frequently output plain Hindi
    if target_lang in ("sa", "brx", "doi", "sat", "kok"):
        hindi_hits = len(_HINDI_BLEED_MARKERS.findall(translated))
        if target_lang == "sat":
            # Santali must use Ol Chiki rather than Devanagari Hindi
            ol_chiki_chars = sum(1 for ch in letters if 0x1C50 <= ord(ch) <= 0x1C7F)
            if ol_chiki_chars == 0:
                return False, ["wrong_script_or_language_bleed:sat"]
        elif target_lang == "doi":
            dogri_hits = len(_DOGRI_MARKERS.findall(translated))
            if hindi_hits >= 5 or (hindi_hits >= 3 and dogri_hits == 0):
                return False, ["language_bleed_hindi:doi"]
        elif hindi_hits >= 2:
            return False, [f"language_bleed_hindi:{target_lang}"]

    return True, []


def _extract_currency_tokens(text: str) -> list[tuple[str, str]]:
    norm = normalize_digits(text)
    tokens: list[tuple[str, str]] = []
    for m in _CURRENCY_AMOUNT.finditer(norm):
        cur = m.group("currency").lower().replace(" ", "").rstrip(".")
        amt = m.group("amount").replace(",", "")
        tokens.append((cur, amt))
    return tokens


def validate_translation(
    original: str,
    translated: str,
    *,
    protected_entities: tuple[str, ...] = (),
    target_lang: str = "en",
) -> tuple[bool, list[str]]:
    """Return whether key facts survived, with machine-readable rejection reasons."""
    if not original or not translated:
        return False, ["empty_translation"]

    reasons: list[str] = []

    if target_lang != "en":
        script_ok, script_reasons = validate_target_script(translated, target_lang)
        if not script_ok:
            reasons.extend(script_reasons)

    orig_norm = normalize_digits(original)
    trans_norm = normalize_digits(translated)

    # 1. Currency symbols & monetary amounts
    source_currency = _extract_currency_tokens(orig_norm)
    target_currency = _extract_currency_tokens(trans_norm)
    if source_currency != target_currency:
        reasons.append("currency_or_monetary_value_changed")
    else:
        src_syms = [s.lower() for s in _CURRENCY_SYMBOLS.findall(orig_norm)]
        dst_syms = [s.lower() for s in _CURRENCY_SYMBOLS.findall(trans_norm)]
        if src_syms != dst_syms:
            reasons.append("currency_or_monetary_value_changed")

    # 2. All numeric values (with cross-script digit normalization)
    src_nums = sorted(n.replace(",", "") for n in _NUMBER.findall(orig_norm))
    dst_nums = sorted(n.replace(",", "") for n in _NUMBER.findall(trans_norm))
    if src_nums != dst_nums:
        reasons.append("numeric_value_changed")

    # 3. Dates & times
    if target_lang == "en":
        if sorted(x.lower() for x in _DATE.findall(orig_norm)) != sorted(x.lower() for x in _DATE.findall(trans_norm)):
            reasons.append("date_changed")
    else:
        # Verify all numeric components of dates (day/year) survived in translated text
        for d_match in _DATE.findall(orig_norm):
            for num in _NUMBER.findall(d_match):
                if num.replace(",", "") not in dst_nums:
                    reasons.append("date_changed")
                    break

    # 4. Units & percentages
    if target_lang == "en":
        if sorted(x.lower() for x in _UNIT.findall(orig_norm)) != sorted(x.lower() for x in _UNIT.findall(trans_norm)):
            reasons.append("unit_or_percentage_changed")
    else:
        for unit in _UNIT.findall(orig_norm):
            u_low = unit.lower()
            canon = "%" if u_low in ("%", "percent", "percentage") else (
                "crore" if u_low.startswith("crore") else (
                    "lakh" if u_low.startswith("lakh") else (
                        "km/h" if u_low == "km/h" else (
                            "km" if u_low.startswith("km") or u_low.startswith("kilomet") else (
                                "kg" if u_low in ("kg", "kilogram", "kilograms") else u_low
                            )
                        )
                    )
                )
            )
            equivalents = _MULTILINGUAL_UNIT_EQUIV.get(canon, (canon,))
            trans_low = trans_norm.lower()
            has_km_per_hour_idiom = (
                canon == "km/h"
                and any(d in trans_low for d in ("km", "किमी", "ಕಿ.ಮೀ", "కి.మీ", "கி.மீ", "କିମି", "কিমি"))
                and any(t in trans_low for t in ("ಗಂಟೆ", "hour", "/h", "घंट", "तास", "ঘণ্ট", "ମିନିଟ", "ଘଣ୍ଟା", "گھنٹ"))
            )
            if not has_km_per_hour_idiom and not any(eq in trans_low for eq in equivalents):
                reasons.append("unit_or_percentage_changed")
                break

    # 5. Negation polarity preservation
    if target_lang == "en":
        if len(_NEGATION.findall(original)) != len(_NEGATION.findall(translated)):
            reasons.append("negation_changed")
    else:
        src_neg_count = len(_NEGATION.findall(original))
        neg_matches = list(_INDIC_NEGATION.findall(translated))
        # In Bodo (brx), standalone 'नि' is the possessive marker ("of"), not negation
        if target_lang == "brx":
            neg_matches = [m for m in neg_matches if m.strip() != "नि"]
        dst_neg_count = len(neg_matches)
        if src_neg_count > 0 and dst_neg_count == 0:
            reasons.append("negation_changed")
        elif src_neg_count == 0 and dst_neg_count > 0:
            reasons.append("negation_changed")

    # 6. Quotations
    src_quotes = _QUOTED.findall(original)
    dst_quotes = _QUOTED.findall(translated)
    if src_quotes:
        if target_lang == "en":
            if src_quotes != dst_quotes:
                reasons.append("quoted_statement_changed")
        else:
            if len(dst_quotes) < len(src_quotes):
                reasons.append("quoted_statement_changed")
            else:
                # Verify numbers inside quotes stayed inside quotes
                for sq, dq in zip(src_quotes, dst_quotes):
                    sq_nums = sorted(n.replace(",", "") for n in _NUMBER.findall(normalize_digits(sq)))
                    dq_nums = sorted(n.replace(",", "") for n in _NUMBER.findall(normalize_digits(dq)))
                    if sq_nums != dq_nums:
                        reasons.append("quoted_statement_changed")
                        break

    # 7. Protected entities (acronyms / explicit names)
    for entity in protected_entities:
        if entity and entity.casefold() in original.casefold() and entity.casefold() not in translated.casefold():
            reasons.append(f"protected_entity_changed:{entity}")

    # Deduplicate reasons deterministically
    deduped = list(dict.fromkeys(reasons))
    return not deduped, deduped
