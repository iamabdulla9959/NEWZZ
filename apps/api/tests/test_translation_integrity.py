from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.models import Article, Card, CardSource, CardTranslation, Source, StoryCluster, new_id
from app.translation import (
    LANGUAGE_BY_CODE,
    RTL_LANGUAGES,
    SUPPORTED_LANGUAGES,
    validate_target_script,
    validate_translation,
)
from app.translation_service import translate_card_record

client = TestClient(app)


# ---------------------------------------------------------------------------
# 1. Core factual integrity tests (existing + Odia ₹->$ regression)
# ---------------------------------------------------------------------------


def test_catches_rupee_to_dollar_conversion():
    ok, reasons = validate_translation(
        "The project received \u20b91,200 crore on 12 March 2026.",
        "The project received $1,200 crore on 12 March 2026.",
    )
    assert not ok
    assert "currency_or_monetary_value_changed" in reasons


def test_reproduces_odia_rupee_to_dollar_failure_and_rejects_it():
    """Reproduces the historical Odia ₹-to-$ currency corruption and proves the validator rejects it."""
    source = "The Centre approved a \u20b91,200 crore flood relief grant on 12 March 2026."
    corrupted_odia = "କେନ୍ଦ୍ର 12 ମାର୍ଚ୍ଚ 2026 ରେ $1,200 କୋଟିର ବନ୍ୟା ସହାୟତା ଅନୁଦାନ ମଞ୍ଜୁର କରିଛି।"
    ok, reasons = validate_translation(source, corrupted_odia, target_lang="or")
    assert not ok
    assert "currency_or_monetary_value_changed" in reasons

    valid_odia = "କେନ୍ଦ୍ର 12 ମାର୍ଚ୍ଚ 2026 ରେ \u20b91,200 କୋଟିର ବନ୍ୟା ସହାୟତା ଅନୁଦାନ ମଞ୍ଜୁର କରିଛି।"
    ok_valid, reasons_valid = validate_translation(source, valid_odia, target_lang="or")
    assert ok_valid, reasons_valid


def test_preserves_numbers_dates_percentages_and_units():
    ok, reasons = validate_translation(
        "12 people were injured on 2026-03-12; rainfall was 25% at 60 km/h.",
        "12 people were injured on 2026-03-12; rainfall was 25% at 60 km/h.",
    )
    assert ok, reasons


def test_rejects_changed_names_locations_quotes_and_negative_claims():
    ok, reasons = validate_translation(
        'Asha Rao in Delhi said, "We did not approve it."',
        'Asha Rao in Mumbai said, "We approved it."',
        protected_entities=("Asha Rao", "Delhi"),
    )
    assert not ok
    assert "negation_changed" in reasons
    assert "quoted_statement_changed" in reasons
    assert "protected_entity_changed:Delhi" in reasons


def test_requires_original_text_on_empty_translation():
    ok, reasons = validate_translation("\u20b91,200", "")
    assert not ok
    assert reasons == ["empty_translation"]


# ---------------------------------------------------------------------------
# 2. All 23-language registry, RTL, script & bleed validation tests
# ---------------------------------------------------------------------------


def test_all_23_languages_registered_with_exact_rtl_support():
    expected_codes = {
        "en", "hi", "te", "ta", "kn", "ml", "mr", "bn", "gu", "pa",
        "or", "as", "ur", "sa", "ne", "ks", "kok", "sd", "mni",
        "brx", "doi", "sat", "mai",
    }
    assert len(SUPPORTED_LANGUAGES) == 23
    assert set(LANGUAGE_BY_CODE.keys()) == expected_codes
    assert RTL_LANGUAGES == frozenset({"ur", "sd"})


def test_rejects_untranslated_english_and_meta_leakage_for_indic_targets():
    ok_en, reasons_en = validate_translation(
        "ISRO launched a satellite on 12 March 2026.",
        "ISRO launched a satellite on 12 March 2026.",
        target_lang="te",
    )
    assert not ok_en
    assert "wrong_script_or_untranslated:te" in reasons_en

    ok_meta, reasons_meta = validate_translation(
        "RBI kept rates at 6.5%.",
        "Wait, let's check: आरबीआई ने दरें 6.5% रखीं।",
        target_lang="hi",
    )
    assert not ok_meta
    assert "llm_meta_leakage" in reasons_meta


def test_rejects_hindi_bleed_for_santali_and_sanskrit():
    source = "RBI approved \u20b9500 crore in Delhi on 12 March 2026."
    hindi_text = "आरबीआई ने 12 मार्च 2026 को दिल्ली में \u20b9500 करोड़ को मंजूरी दी।"

    ok_sat, reasons_sat = validate_translation(source, hindi_text, target_lang="sat")
    assert not ok_sat
    assert any("sat" in r for r in reasons_sat)

    ok_sa, reasons_sa = validate_translation(source, hindi_text, target_lang="sa")
    assert not ok_sa
    assert "language_bleed_hindi:sa" in reasons_sa


def test_bodo_possessive_ni_and_authentic_dogri_and_kashmiri_units_pass():
    # Bodo 'नि' means 'of' (possessive), NOT negation
    ok_brx, r_brx = validate_translation(
        "RBI Reports December 2026 Financial Data of ₹100 crore and 16.8%",
        "RBI नि दिसम्बर 2026 नि ₹100 कौटि आरो 16.8% रां खौरां फोसावबाय।",
        target_lang="brx",
    )
    assert ok_brx, r_brx

    # Authentic Dogri sharing isolated 'ने'/'के' alongside Dogri morphology passes, while pure Hindi fails
    ok_doi, r_doi = validate_translation(
        "RBI approved ₹500 crore in Delhi on 12 March 2026.",
        "RBI ने 12 मार्च 2026 गी दिल्ली च ₹500 करोड़ दे पैकेज गी मंजूरी दित्ती ऐ।",
        target_lang="doi",
    )
    assert ok_doi, r_doi

    bad_doi, reasons_bad_doi = validate_translation(
        "RBI approved ₹500 crore in Delhi on 12 March 2026.",
        "आरबीआई ने 12 मार्च 2026 को दिल्ली में ₹500 करोड़ की मंजूरी दी है।",
        target_lang="doi",
    )
    assert not bad_doi
    assert "language_bleed_hindi:doi" in reasons_bad_doi


# ---------------------------------------------------------------------------
# 3. Six-domain news quality & factual constraint tests across target languages
# ---------------------------------------------------------------------------

DOMAIN_SAMPLES = {
    "political": {
        "en": 'Parliament passed the bill with 245 votes on 14 March 2026; the minister said "Taxes will not rise."',
        "hi": 'संसद ने 14 मार्च 2026 को 245 मतों से विधेयक पारित किया; मंत्री ने कहा "कर नहीं बढ़ेंगे।"',
        "ur": 'پارلیمنٹ نے 14 مارچ 2026 کو 245 ووٹوں سے بل منظور کیا؛ وزیر نے کہا "ٹیکس نہیں بڑھیں گے۔"',
        "entities": (),
    },
    "financial": {
        "en": "RBI allocated \u20b91,200 crore on 12 March 2026 as inflation held at 5%.",
        "te": "RBI 12 మార్చి 2026న \u20b91,200 కోట్లు కేటాయించింది, ద్రవ్యోల్బణం 5% వద్ద కొనసాగింది.",
        "ta": "RBI 12 மார்ச் 2026 அன்று \u20b91,200 கோடி ஒதுக்கியது; பணவீக்கம் 5% ஆக இருந்தது.",
        "entities": ("RBI",),
    },
    "scientific": {
        "en": "ISRO tested the 420 km orbit cryogenic stage at 14:30 UTC without anomaly.",
        "bn": "ISRO কোনো ত্রুটি ছাড়াই 14:30 UTC-তে 420 কিমি কক্ষপথের ক্রায়োজেনিক পর্যায় পরীক্ষা করেছে।",
        "mr": "ISRO ने कोणत्याही त्रुटीशिवाय 14:30 UTC वाजता 420 किमी कक्षेतील क्रायोजेनिक टप्प्याची चाचणी केली।",
        "entities": ("ISRO", "UTC"),
    },
    "public_safety": {
        "en": "IMD warned winds reached 95 km/h in Odisha on 09 December 2026; schools did not open.",
        "or": "IMD ସତର୍କ କରିଛି ଯେ 09 ଡିସେମ୍ବର 2026 ରେ ଓଡ଼ିଶାରେ ପବନ 95 କିମି/ଘଣ୍ଟା ବେଗରେ ବହିଥିଲା; ବିଦ୍ୟାଳୟ ଖୋଲିନାହିଁ।",
        "kn": "09 ಡಿಸೆಂಬರ್ 2026 ರಂದು ಒಡಿಶಾದಲ್ಲಿ ಗಾಳಿಯ ವೇಗ ಗಂಟೆಗೆ 95 km ತಲುಪಿದೆ ಎಂದು IMD ಎಚ್ಚರಿಸಿದೆ; ಶಾಲೆಗಳು ತೆರೆಯಲಿಲ್ಲ.",
        "entities": ("IMD",),
    },
    "government": {
        "en": "The Ministry released \u20b9850 crore for 18 districts on 10 January 2026.",
        "gu": "મંત્રાલયે 10 જાન્યુઆરી 2026ના રોજ 18 જિલ્લાઓ માટે \u20b9850 કરોડ જાહેર કર્યા.",
        "pa": "ਮੰਤਰਾਲੇ ਨੇ 10 ਜਨਵਰੀ 2026 ਨੂੰ 18 ਜ਼ਿਲ੍ਹਿਆਂ ਲਈ \u20b9850 ਕਰੋੜ ਜਾਰੀ ਕੀਤੇ।",
        "entities": (),
    },
    "general": {
        "en": "Metro rail ridership rose 18% to 32 lakh passengers in Hyderabad on 05 November 2026.",
        "ml": "05 നവംബർ 2026-ന് ഹൈദരാബാദിൽ മെട്രോ യാത്രക്കാരുടെ എണ്ണം 18% വർദ്ധിച്ച് 32 ലക്ഷം ആയി.",
        "sd": "05 نومبر 2026 تي حيدرآباد ۾ ميٽرو مسافرن جو انگ 18% وڌي 32 لک ٿي ويو.",
        "entities": (),
    },
}


def test_six_news_domains_pass_factual_and_script_validation():
    for domain, sample in DOMAIN_SAMPLES.items():
        en_text = sample["en"]
        entities = sample["entities"]
        for lang_code, trans_text in sample.items():
            if lang_code in ("en", "entities"):
                continue
            ok, reasons = validate_translation(
                en_text,
                trans_text,
                protected_entities=entities,
                target_lang=lang_code,
            )
            assert ok, f"Domain={domain} lang={lang_code} failed: {reasons}"


def test_public_safety_negation_drop_and_stat_mutation_rejected():
    src = DOMAIN_SAMPLES["public_safety"]["en"]
    # Polarity flipped ("schools opened") + wind speed altered (95 -> 59)
    bad = "IMD ସତର୍କ କରିଛି ଯେ 09 ଡିସେମ୍ବର 2026 ରେ ଓଡ଼ିଶାରେ ପବନ 59 କିମି/ଘଣ୍ଟା ବେଗରେ ବହିଥିଲା; ବିଦ୍ୟାଳୟ ଖୋଲିଛି।"
    ok, reasons = validate_translation(src, bad, protected_entities=("IMD",), target_lang="or")
    assert not ok
    assert "numeric_value_changed" in reasons
    assert "negation_changed" in reasons


def test_all_23_scripts_validated_with_representative_samples():
    """Verifies script recognition across all 22 non-English target languages."""
    samples = {
        "hi": "आरबीआई ने \u20b9100 करोड़ दिए।",
        "te": "ఆర్బీఐ \u20b9100 కోట్లు ఇచ్చింది.",
        "ta": "ஆர்பிஐ \u20b9100 கோடி வழங்கியது.",
        "kn": "ಆರ್‌ಬಿಐ \u20b9100 ಕೋಟಿ ನೀಡಿದೆ.",
        "ml": "ആർബിഐ \u20b9100 കോടി നൽകി.",
        "mr": "आरबीआयने \u20b9100 कोटी दिले.",
        "bn": "আরবিআই \u20b9100 কোটি দিয়েছে।",
        "gu": "આરબીઆઈએ \u20b9100 કરોડ આપ્યા.",
        "pa": "ਆਰਬੀਆਈ ਨੇ \u20b9100 ਕਰੋੜ ਦਿੱਤੇ।",
        "or": "ଆରବିଆଇ \u20b9100 କୋଟି ଦେଇଛି।",
        "as": "আৰবিআইয়ে \u20b9100 কোটি দিছে।",
        "ur": "آر بی آئی نے \u20b9100 کروڑ دیے۔",
        "sa": "आरबीआई \u20b9100 कोटिं दत्तवत्।",
        "ne": "आरबीआईले \u20b9100 करोड दियो।",
        "ks": "آر بی آئی یَن دِتؠ \u20b9100 کروڑ۔",
        "kok": "आरबीआयन \u20b9100 कोटी दिले।",
        "sd": "آر بي آءِ \u20b9100 ڪروڙ ڏنا.",
        "mni": "আৰ বি আই না \u20b9100 কোটি পীখি।",
        "brx": "आरबिआइआ \u20b9100 कौटि होबाय।",
        "doi": "आरबीआई नै \u20b9100 करोड़ दित्ते।",
        "sat": "ᱟᱨᱵᱤᱟᱭ ᱫᱚ \u20b9100 ᱠᱚᱨᱚᱲ ᱮᱢ ᱠᱮᱫᱟ᱾",
        "mai": "आरबीआई \u20b9100 करोड़ देलक।",
    }
    assert set(samples.keys()) == {l.code for l in SUPPORTED_LANGUAGES if l.code != "en"}
    for code, text in samples.items():
        ok, reasons = validate_target_script(text, code)
        assert ok, f"Script validation failed for {code}: {reasons}"


# ---------------------------------------------------------------------------
# 4. Server-side translation, caching, fail-closed fallback, preferences & API
# ---------------------------------------------------------------------------


class _FakeTranslator:
    def __init__(self, responses_by_lang: dict[str, dict[str, str]] | None = None, fail: bool = False):
        self.responses_by_lang = responses_by_lang or {}
        self.fail = fail
        self.calls: list[str] = []

    def translate_fields(self, fields: dict[str, str], target_lang: str) -> tuple[dict[str, str], str]:
        self.calls.append(target_lang)
        if self.fail:
            raise RuntimeError("upstream_timeout")
        return self.responses_by_lang[target_lang], "mock_llm:test"


def _seed_published_card(db) -> Card:
    sc = StoryCluster(id=new_id(), title_hint="RBI Policy", eligible=True)
    s1 = Source(id=new_id(), name="The Hindu", category="business", trust_tier="1")
    s2 = Source(id=new_id(), name="Reuters", category="business", trust_tier="1")
    art = Article(
        id=new_id(),
        source_id=s1.id,
        url="https://www.thehindu.com/business/rbi-grant",
        title="RBI clears \u20b91,200 crore package",
        raw_text="RBI approved a \u20b91,200 crore package on 12 March 2026 in Delhi.",
        original_language="en",
        original_text="RBI approved a \u20b91,200 crore package on 12 March 2026 in Delhi.",
        published_at=datetime(2026, 3, 12, 10, 0, tzinfo=timezone.utc),
        cluster_id=sc.id,
    )
    card = Card(
        id=new_id(),
        cluster_id=sc.id,
        headline="RBI approves \u20b91,200 crore relief package",
        summary="RBI approved \u20b91,200 crore on 12 March 2026; inflation did not exceed 5%.",
        priority_reason="Financial relief package of \u20b91,200 crore.",
        category="Business",
        verified_status="published",
        verification_type="cross_verified",
        created_by="live_pipeline",
        content_type="NEWS",
        published_at=datetime(2026, 3, 12, 10, 0, tzinfo=timezone.utc),
    )
    db.add_all([sc, s1, s2, art, card])
    db.flush()
    db.add_all([
        CardSource(id=new_id(), card_id=card.id, source_id=s1.id, name="The Hindu", url="https://www.thehindu.com/business/rbi-grant", trust_tier="1"),
        CardSource(id=new_id(), card_id=card.id, source_id=s2.id, name="Reuters", url="https://www.reuters.com/business/rbi-grant", trust_tier="1"),
    ])
    db.commit()
    return card


def test_server_translation_caches_valid_result_and_invalidates_on_edit(db):
    card = _seed_published_card(db)
    fake = _FakeTranslator({
        "hi": {
            "headline": "RBI ने \u20b91,200 करोड़ के राहत पैकेज को मंजूरी दी",
            "summary": "RBI ने 12 मार्च 2026 को \u20b91,200 करोड़ मंजूर किए; महंगाई 5% से अधिक नहीं हुई।",
            "why": "\u20b91,200 करोड़ का वित्तीय राहत पैकेज।",
            "content": "RBI ने 12 मार्च 2026 को दिल्ली में \u20b91,200 करोड़ के पैकेज को मंजूरी दी।",
        }
    })
    res1 = translate_card_record(db, card, "hi", translator=fake)
    assert res1["status"] == "translated"
    assert res1["cached"] is False
    assert res1["rtl"] is False
    assert res1["original_headline"] == card.headline
    assert "1,200" in res1["translated_headline"]
    assert res1["translated_content"] is not None
    assert len(fake.calls) == 1

    # Second call hits DB cache with zero extra provider calls
    res2 = translate_card_record(db, card, "hi", translator=fake)
    assert res2["status"] == "translated"
    assert res2["cached"] is True
    assert len(fake.calls) == 1

    # Feed endpoint with ?lang=hi surfaces cached translation while preserving original headline
    feed_res = client.get("/feed?lang=hi")
    assert feed_res.status_code == 200
    item = next(i for i in feed_res.json()["items"] if i["id"] == card.id)
    assert item["headline"] == card.headline
    assert item["translation_status"] == "translated"
    assert item["translated_headline"] == res1["translated_headline"]


def test_server_translation_fails_closed_on_corrupted_output_or_provider_error(db):
    card = _seed_published_card(db)
    # Corrupted Odia output replacing ₹ with $
    bad_translator = _FakeTranslator({
        "or": {
            "headline": "RBI $1,200 କୋଟିର ସହାୟତା ପ୍ୟାକେଜ୍ ଅନୁମୋଦନ କଲା",
            "summary": "RBI 12 ମାର୍ଚ୍ଚ 2026 ରେ $1,200 କୋଟି ଅନୁମୋଦନ କଲା; ମୁଦ୍ରାସ୍ଫୀତି 5% ଅତିକ୍ରମ କରିନାହିଁ।",
            "why": "$1,200 କୋଟିର ଆର୍ଥିକ ସହାୟତା।",
            "content": "RBI 12 ମାର୍ଚ୍ଚ 2026 ରେ ଦିଲ୍ଲୀରେ $1,200 କୋଟି ଅନୁମୋଦନ କଲା।",
        }
    })
    res_bad = translate_card_record(db, card, "or", translator=bad_translator)
    assert res_bad["status"] == "unavailable"
    assert res_bad["translation_available"] is False
    assert res_bad["fallback_to_original"] is True
    assert res_bad["translated_headline"] is None
    assert res_bad["original_headline"] == card.headline
    assert any("currency_or_monetary_value_changed" in r for r in res_bad["validation_reasons"])

    # Provider outage also fails closed to original
    failing_translator = _FakeTranslator(fail=True)
    res_err = translate_card_record(db, card, "ur", translator=failing_translator)
    assert res_err["status"] == "unavailable"
    assert res_err["rtl"] is True
    assert res_err["fallback_to_original"] is True
    assert res_err["original_summary"] == card.summary


def test_languages_endpoint_and_preference_persistence(db):
    res = client.get("/translate/languages")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 23
    rtl_codes = {l["code"] for l in body["languages"] if l["rtl"]}
    assert rtl_codes == {"ur", "sd"}
    hindi = next(lang for lang in body["languages"] if lang["code"] == "hi")
    assert hindi["selectable"] is True
    assert hindi["translation_operational"] is False
    assert hindi["translation_quality_validated"] is False
    assert hindi["native_reviewer_status"] == "not_reviewed"
    assert body["provider_diagnostics"]["health_check_status"] == "not_checked"

    put_res = client.put(
        "/user/test-device-ml/preferences",
        json={
            "category_order": ["Business", "Technology"],
            "preferred_language": "ur",
            "preferred_state": "Telangana",
        },
    )
    assert put_res.status_code == 200
    assert put_res.json()["preferred_language"] == "ur"
    assert put_res.json()["preferred_state"] == "Telangana"

    get_res = client.get("/user/test-device-ml/preferences")
    assert get_res.status_code == 200
    assert get_res.json()["preferred_language"] == "ur"
    assert get_res.json()["preferred_state"] == "Telangana"


def test_no_api_keys_exposed_in_frontend_html():
    repo_root = Path(__file__).resolve().parents[3]
    html = (repo_root / "NEWZZ_App.html").read_text(encoding="utf-8")
    for forbidden in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "BHASHINI_API_KEY", "gsk_", "AIzaSy"):
        assert forbidden not in html
