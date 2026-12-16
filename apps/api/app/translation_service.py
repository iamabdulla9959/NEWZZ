"""Server-side multilingual news translation service with caching and fail-closed validation.

Evaluated providers:
1. Bhashini (MeitY ULCA Dhruva API): Covers all 22 Eighth Schedule Indian languages + English.
   Requires BHASHINI_USER_ID and BHASHINI_API_KEY in backend environment.
2. AI4Bharat IndicTrans2: Covers all 22 scheduled Indian languages + English locally.
   Requires torch + transformers + IndicTransToolkit + model weights (~2-4 GB).
3. Server-Side LLM Provider (Gemini / Groq / OpenRouter via backend keys):
   Uses strict JSON structured translation + validate_translation() factual/script checks.
   Any language or request that fails provider availability or validation fails closed
   and returns the preserved original text with translation_status='unavailable'.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

_worker_root = Path(__file__).resolve().parents[3] / "apps" / "worker"
if _worker_root.exists() and str(_worker_root) not in sys.path:
    sys.path.insert(0, str(_worker_root))

import httpx
from sqlalchemy.orm import Session

from app.models import Article, Card, CardTranslation, new_id
from app.translation import LANGUAGE_BY_CODE, SUPPORTED_LANGUAGES, validate_translation

logger = logging.getLogger("newzz.translation")

# Fail-closed validate_translation() gates every provider response (script, bleed, currency, numbers, negation).
_GROQ_VERIFIED_FALLBACK_LANGS: frozenset[str] = frozenset(code for code in LANGUAGE_BY_CODE if code != "en")
_GEMINI_COOLDOWN_UNTIL: float = 0.0


def _extract_protected_acronyms(text: str) -> tuple[str, ...]:
    """Protects uppercase institutional acronyms (e.g. ISRO, RBI, BCCI, NASA, SEBI, UN)."""
    found = re.findall(r"\b[A-Z]{2,8}\b", text or "")
    # Exclude common sentence-start or Roman numeral noise
    ignore = {"IN", "ON", "AT", "TO", "OF", "BY", "AS", "IS", "IT", "OR", "AN", "THE", "FOR", "AND", "PM", "AM", "II", "III", "IV", "US", "UK"}
    unique: list[str] = []
    for tok in found:
        if tok not in ignore and tok not in unique:
            unique.append(tok)
    return tuple(unique[:8])


def _content_hash(*parts: str | None) -> str:
    joined = "\n---\n".join((p or "").strip() for p in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def _sanitize_article_body(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"ONLY\s+AVAILABLE\s+IN\s+PAID\s+PLANS.*", "", text, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"Subscribe\s+now\s+to\s+read.*", "", cleaned, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"You\s+don['’]t\s+have\s+any\s+Active\s+Subscription.*", "", cleaned, flags=re.IGNORECASE | re.DOTALL)
    return cleaned.strip()[:3500]


def get_provider_diagnostics() -> dict[str, Any]:
    """Report configuration without implying a live health or language-quality check."""
    bhashini_configured = bool(os.getenv("BHASHINI_USER_ID", "").strip() and os.getenv("BHASHINI_API_KEY", "").strip())
    model_path = Path(os.getenv("INDICTRANS2_MODEL_PATH", "")).expanduser()
    try:
        import importlib.util
        indictrans2_installed = bool(
            model_path.is_dir()
            and importlib.util.find_spec("torch")
            and importlib.util.find_spec("transformers")
            and importlib.util.find_spec("IndicTransToolkit")
        )
    except (ImportError, ModuleNotFoundError, ValueError):
        indictrans2_installed = False

    gemini_configured = bool((os.getenv("GEMINI_API_KEY") or os.getenv("LLM_API_KEY") or "").strip())
    groq_configured = bool(os.getenv("GROQ_API_KEY", "").strip())
    openrouter_configured = bool(os.getenv("OPENROUTER_API_KEY", "").strip())

    active_provider = (
        "bhashini" if bhashini_configured
        else "indictrans2" if indictrans2_installed
        else "gemini_llm" if gemini_configured
        else "groq_llm" if groq_configured
        else "openrouter_llm" if openrouter_configured
        else "none"
    )
    return {
        "active_provider": active_provider,
        "health_check_status": "not_checked",
        "quality_validation_status": "not_measured",
        "providers": {
            "bhashini": {
                "configured": bhashini_configured,
                "language_coverage": "not_validated_per_language",
                "requirement": "BHASHINI_USER_ID and BHASHINI_API_KEY",
            },
            "indictrans2": {
                "configured": indictrans2_installed,
                "language_coverage": "not_validated_per_language",
                "requirement": "torch, transformers, IndicTransToolkit, and INDICTRANS2_MODEL_PATH with model weights",
            },
            "server_llm": {
                "configured": gemini_configured or groq_configured or openrouter_configured,
                "gemini_configured": gemini_configured,
                "groq_configured": groq_configured,
                "openrouter_configured": openrouter_configured,
                "gemini_model": os.getenv("GEMINI_MODEL", os.getenv("LLM_MODEL", "gemini-3-flash-preview")),
                "groq_model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
            },
        },
    }


class BhashiniTranslationClient:
    """MeitY Bhashini ULCA pipeline client (active only when ULCA credentials are configured)."""

    CONFIG_URL = "https://meity-auth.ulcacontroll.gov.in/ulca/apis/v0/model/getModelsPipeline"

    def __init__(self) -> None:
        self.user_id = os.getenv("BHASHINI_USER_ID", "").strip()
        self.api_key = os.getenv("BHASHINI_API_KEY", "").strip()
        self.pipeline_id = os.getenv("BHASHINI_PIPELINE_ID", "64392f96daac500b55c543cd").strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.user_id and self.api_key)

    def translate_texts(self, texts: list[str], source_lang: str, target_lang: str) -> list[str]:
        if not self.is_configured:
            raise RuntimeError("Bhashini ULCA credentials not configured")
        src_spec = LANGUAGE_BY_CODE[source_lang]
        tgt_spec = LANGUAGE_BY_CODE[target_lang]
        payload = {
            "pipelineTasks": [
                {
                    "taskType": "translation",
                    "config": {
                        "language": {
                            "sourceLanguage": src_spec.bhashini_code,
                            "targetLanguage": tgt_spec.bhashini_code,
                        }
                    },
                }
            ],
            "pipelineRequestConfig": {"pipelineId": self.pipeline_id},
        }
        headers = {"userID": self.user_id, "ulcaApiKey": self.api_key, "Content-Type": "application/json"}
        with httpx.Client(timeout=20.0) as client:
            cfg_res = client.post(self.CONFIG_URL, json=payload, headers=headers)
            cfg_res.raise_for_status()
            cfg_data = cfg_res.json()
            endpoint = cfg_data["pipelineInferenceAPIEndPoint"]["callbackUrl"]
            inf_key_name = cfg_data["pipelineInferenceAPIEndPoint"]["inferenceApiKey"]["name"]
            inf_key_val = cfg_data["pipelineInferenceAPIEndPoint"]["inferenceApiKey"]["value"]
            service_id = cfg_data["pipelineResponseConfig"][0]["config"][0]["serviceId"]

            inf_payload = {
                "pipelineTasks": [
                    {
                        "taskType": "translation",
                        "config": {
                            "language": {
                                "sourceLanguage": src_spec.bhashini_code,
                                "targetLanguage": tgt_spec.bhashini_code,
                            },
                            "serviceId": service_id,
                        },
                    }
                ],
                "inputData": {"input": [{"source": t} for t in texts]},
            }
            inf_headers = {inf_key_name: inf_key_val, "Content-Type": "application/json"}
            inf_res = client.post(endpoint, json=inf_payload, headers=inf_headers)
            inf_res.raise_for_status()
            outputs = inf_res.json()["pipelineResponse"][0]["output"]
            return [str(item.get("target") or "").strip() for item in outputs]


class LLMBackendTranslator:
    """Server-side LLM translator using backend API keys only (never exposed to browser JS)."""

    def _build_clients(self, target_lang: str) -> list[tuple[str, Any, str]]:
        from openai import OpenAI

        clients: list[tuple[str, Any, str]] = []
        gemini_key = (os.getenv("GEMINI_API_KEY") or os.getenv("LLM_API_KEY") or "").strip()
        groq_key = os.getenv("GROQ_API_KEY", "").strip()
        openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()

        if gemini_key and time.time() >= _GEMINI_COOLDOWN_UNTIL:
            clients.append((
                "gemini",
                OpenAI(
                    api_key=gemini_key,
                    base_url=os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
                    timeout=18.0,
                ),
                os.getenv("GEMINI_MODEL", os.getenv("LLM_MODEL", "gemini-3-flash-preview")),
            ))
        if groq_key and target_lang in _GROQ_VERIFIED_FALLBACK_LANGS:
            clients.append((
                "groq",
                OpenAI(
                    api_key=groq_key,
                    base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
                    timeout=15.0,
                ),
                os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
            ))
        if openrouter_key:
            clients.append((
                "openrouter",
                OpenAI(
                    api_key=openrouter_key,
                    base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
                    default_headers={"HTTP-Referer": "https://github.com/news-reels", "X-Title": "NEWZZ"},
                    timeout=15.0,
                ),
                os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3.5-lightning:free"),
            ))
        return clients

    def translate_fields(
        self,
        fields: dict[str, str],
        target_lang: str,
        target_script: str | None = None,
    ) -> tuple[dict[str, str], str]:
        spec = LANGUAGE_BY_CODE[target_lang]
        clients = self._build_clients(target_lang)
        if not clients:
            raise RuntimeError("No server-side translation provider configured")

        non_empty = {k: v for k, v in fields.items() if v and v.strip()}
        if target_script:
            from app.translation import SCRIPT_VARIANTS
            matched_v = next((v for v in SCRIPT_VARIANTS.get(target_lang, ()) if v["script_code"].lower() == target_script.lower()), None)
            script_hint = f"{matched_v['name']} ({target_script})" if matched_v else target_script
        else:
            script_hint = (
                "Ol Chiki (ᱥᱟᱱᱛᱟᱲᱤ, Unicode U+1C50..U+1C7F)" if target_lang == "sat"
                else "Meetei Mayek or Bengali" if target_lang == "mni"
                else spec.script
            )
        system_prompt = (
            f"You are a factual news translator for NEWZZ. Translate ONLY the JSON string values "
            f"from English into {spec.name} ({spec.native}) using {script_hint} script.\n"
            f"Strict accuracy rules:\n"
            f"1. Preserve ALL currency symbols (₹, $, €, £, ¥) and exact monetary figures verbatim (keep ₹ as ₹, never convert ₹ to $ or रुपये).\n"
            f"2. Preserve ALL numbers, percentages literally using '%', dates, times, and units accurately.\n"
            f"3. Preserve negation polarity (never drop 'not', 'no', 'never', 'denied', 'without').\n"
            f"4. Preserve quotation marks and quoted meanings accurately.\n"
            f"5. Keep uppercase institutional acronyms (e.g., RBI, ISRO, BCCI, UN, GDP) exact.\n"
            f"6. Write natural, simple, everyday grammatical {spec.name} in {script_hint} script — never substitute Hindi or another language.\n"
            f"7. Output ONLY a valid JSON object with the exact same keys as the input JSON, no markdown or commentary."
        )
        user_prompt = json.dumps(non_empty, ensure_ascii=False)

        last_err: Exception | None = None
        for provider_name, client, model in clients:
            try:
                effective_max_tokens = (500 if "content" not in non_empty else 620) if provider_name == "groq" else 3000
                effective_payload = non_empty
                if provider_name == "groq" and "content" in non_empty and len(non_empty["content"]) > 900:
                    effective_payload = {**non_empty, "content": non_empty["content"][:900]}
                kwargs: dict[str, Any] = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": json.dumps(effective_payload, ensure_ascii=False)},
                    ],
                    "temperature": 0,
                    "max_tokens": effective_max_tokens,
                }
                if provider_name in ("gemini", "groq"):
                    kwargs["response_format"] = {"type": "json_object"}
                resp = client.chat.completions.create(**kwargs)
                raw = (resp.choices[0].message.content or "").strip()
                raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
                if raw.startswith("```"):
                    raw = re.sub(r"^```[a-zA-Z]*", "", raw).rstrip("`").strip()
                s_idx, e_idx = raw.find("{"), raw.rfind("}")
                if s_idx == -1 or e_idx == -1:
                    raise ValueError(f"Non-JSON response from {provider_name}")
                parsed = json.loads(raw[s_idx : e_idx + 1])
                result: dict[str, str] = {}
                for k in non_empty:
                    val = str(parsed.get(k) or "").strip()
                    result[k] = val
                return result, f"{provider_name}:{model}"
            except Exception as exc:
                last_err = exc
                if provider_name == "gemini" and (
                    "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc) or "404" in str(exc) or "timed out" in str(exc).lower()
                ):
                    global _GEMINI_COOLDOWN_UNTIL
                    _GEMINI_COOLDOWN_UNTIL = time.time() + 60.0
                logger.warning("Translation provider %s failed for lang=%s: %s", provider_name, target_lang, exc)
                continue
        raise RuntimeError(f"All translation providers failed for '{target_lang}': {last_err}") from last_err


def _get_card_original_content(db: Session, card: Card) -> str:
    """Retrieves accessible, sanitized original article content associated with a card."""
    articles = (
        db.query(Article)
        .filter(Article.cluster_id == card.cluster_id)
        .order_by(Article.published_at.asc())
        .all()
    )
    snippets: list[str] = []
    for art in articles[:2]:
        body = _sanitize_article_body(art.raw_text or art.original_text or "")
        if body and body not in snippets:
            snippets.append(body)
    return "\n\n".join(snippets)[:3500]


def _validate_translated_bundle(
    original_fields: dict[str, str],
    translated_fields: dict[str, str],
    target_lang: str,
    target_script: str | None = None,
) -> tuple[bool, list[str]]:
    all_reasons: list[str] = []
    for key, orig_val in original_fields.items():
        if not orig_val or not orig_val.strip():
            continue
        trans_val = (translated_fields.get(key) or "").strip()
        ok, reasons = validate_translation(
            orig_val,
            trans_val,
            target_lang=target_lang,
        )
        if ok and target_script:
            from app.translation import SCRIPT_VARIANTS
            variants = SCRIPT_VARIANTS.get(target_lang, ())
            matched_v = next((v for v in variants if v["script_code"].lower() == target_script.lower()), None)
            if matched_v:
                letters = [ch for ch in trans_val if ch.isalpha()]
                v_chars = sum(1 for ch in letters if any(lo <= ord(ch) <= hi for lo, hi in matched_v["unicode_ranges"]))
                if letters and v_chars == 0:
                    ok = False
                    reasons = [f"wrong_script_variant:{target_lang}-{target_script}"]
        if not ok:
            for r in reasons:
                all_reasons.append(f"{key}:{r}")
    return not all_reasons, all_reasons


def translate_card_record(
    db: Session,
    card: Card,
    target_lang: str,
    *,
    script: str | None = None,
    include_content: bool = True,
    translator: LLMBackendTranslator | None = None,
    bhashini: BhashiniTranslationClient | None = None,
) -> dict[str, Any]:
    """Translates a Card's headline, summary, why, and accessible content with DB caching & fail-closed validation."""
    from app.translation import resolve_language_and_script

    lang_code, resolved_script, effective_rtl, _ = resolve_language_and_script(target_lang, script)
    cache_lang_key = f"{lang_code}-{resolved_script}" if resolved_script else lang_code
    spec = LANGUAGE_BY_CODE.get(lang_code)
    orig_headline = card.headline or ""
    orig_summary = card.summary or ""
    orig_why = getattr(card, "priority_reason", "") or ""
    orig_content = _get_card_original_content(db, card) if include_content else ""

    if spec is None:
        return {
            "card_id": card.id,
            "target_language": lang_code,
            "language_name": lang_code,
            "rtl": False,
            "status": "unavailable",
            "translation_available": False,
            "fallback_to_original": True,
            "provider": None,
            "cached": False,
            "validation_reasons": [f"unsupported_language:{lang_code}"],
            "original_headline": orig_headline,
            "original_summary": orig_summary,
            "original_why": orig_why,
            "original_content": orig_content or None,
            "translated_headline": None,
            "translated_summary": None,
            "translated_why": None,
            "translated_content": None,
        }

    if lang_code == "en":
        return {
            "card_id": card.id,
            "target_language": "en",
            "language_name": "English",
            "rtl": False,
            "status": "original",
            "translation_available": True,
            "fallback_to_original": False,
            "provider": "original",
            "cached": True,
            "validation_reasons": [],
            "original_headline": orig_headline,
            "original_summary": orig_summary,
            "original_why": orig_why,
            "original_content": orig_content or None,
            "translated_headline": orig_headline,
            "translated_summary": orig_summary,
            "translated_why": orig_why,
            "translated_content": orig_content or None,
        }

    # Respect explicit publisher translation restrictions (e.g., TechCrunch) while allowing
    # headline+summary translation for permitted official and corroborated newsroom cards.
    from worker.source_permissions import is_action_permitted

    card_sources = list(getattr(card, "sources", None) or [])
    for csrc in card_sources:
        if not is_action_permitted(
            "translate",
            source_id=getattr(csrc, "source_id", None),
            source_name=getattr(csrc, "name", None),
            url=getattr(csrc, "url", None),
        ):
            return {
                "card_id": card.id,
                "target_language": lang_code,
                "target_script": resolved_script or spec.script,
                "language_name": spec.name,
                "rtl": effective_rtl,
                "status": "unavailable",
                "translation_available": False,
                "fallback_to_original": True,
                "provider": "original_preserved",
                "cached": False,
                "validation_reasons": ["translation_not_permitted_for_source_license"],
                "original_headline": orig_headline,
                "original_summary": orig_summary,
                "original_why": orig_why,
                "original_content": orig_content or None,
                "translated_headline": None,
                "translated_summary": None,
                "translated_why": None,
                "translated_content": None,
            }

    src_hash = _content_hash(orig_headline, orig_summary)
    cached_row = (
        db.query(CardTranslation)
        .filter(CardTranslation.card_id == card.id, CardTranslation.target_language == cache_lang_key)
        .one_or_none()
    )
    if cached_row is not None and cached_row.source_hash == src_hash and cached_row.validation_passed:
        return {
            "card_id": card.id,
            "target_language": lang_code,
            "target_script": resolved_script or spec.script,
            "language_name": spec.name,
            "rtl": effective_rtl,
            "status": "translated",
            "translation_available": True,
            "fallback_to_original": False,
            "provider": cached_row.provider,
            "cached": True,
            "validation_reasons": [],
            "original_headline": orig_headline,
            "original_summary": orig_summary,
            "original_why": orig_why,
            "original_content": cached_row.original_content or (orig_content or None),
            "translated_headline": cached_row.translated_headline,
            "translated_summary": cached_row.translated_summary,
            "translated_why": cached_row.translated_why,
            "translated_content": cached_row.translated_content,
        }

    fields_to_translate = {
        "headline": orig_headline,
        "summary": orig_summary,
    }
    if orig_why.strip():
        fields_to_translate["why"] = orig_why
    if orig_content.strip():
        fields_to_translate["content"] = orig_content

    bhashini_client = bhashini or BhashiniTranslationClient()
    llm_translator = translator or LLMBackendTranslator()

    translated_fields: dict[str, str] = {}
    used_provider = "none"
    provider_error: str | None = None

    if bhashini_client.is_configured:
        try:
            keys = list(fields_to_translate.keys())
            outputs = bhashini_client.translate_texts([fields_to_translate[k] for k in keys], "en", lang_code)
            translated_fields = dict(zip(keys, outputs))
            used_provider = "bhashini"
        except Exception as exc:
            logger.warning("Bhashini translation failed for card=%s lang=%s: %s", card.id, lang_code, exc)
            provider_error = str(exc)

    if not translated_fields:
        try:
            try:
                translated_fields, used_provider = llm_translator.translate_fields(
                    fields_to_translate, lang_code, target_script=resolved_script
                )
            except TypeError:
                translated_fields, used_provider = llm_translator.translate_fields(
                    fields_to_translate, lang_code
                )
        except Exception as exc:
            provider_error = str(exc)

    if not translated_fields:
        reasons = [f"provider_unavailable:{provider_error or 'no_output'}"]
        _upsert_translation_cache(
            db,
            card_id=card.id,
            target_lang=lang_code,
            provider=used_provider,
            source_hash=src_hash,
            translated_fields={},
            original_content=orig_content or None,
            status="unavailable",
            validation_passed=False,
            validation_reasons=reasons,
        )
        return {
            "card_id": card.id,
            "target_language": lang_code,
            "language_name": spec.name,
            "rtl": spec.rtl,
            "status": "unavailable",
            "translation_available": False,
            "fallback_to_original": True,
            "provider": used_provider,
            "cached": False,
            "validation_reasons": reasons,
            "original_headline": orig_headline,
            "original_summary": orig_summary,
            "original_why": orig_why,
            "original_content": orig_content or None,
            "translated_headline": None,
            "translated_summary": None,
            "translated_why": None,
            "translated_content": None,
        }

    # Validate core fields separately from optional content so optional article body issues
    # don't needlessly discard a verified headline+summary, OR reject corrupted content.
    core_orig = {k: v for k, v in fields_to_translate.items() if k in ("headline", "summary", "why")}
    core_trans = {k: translated_fields.get(k, "") for k in core_orig}
    core_ok, core_reasons = _validate_translated_bundle(core_orig, core_trans, lang_code, target_script=resolved_script)

    content_ok = True
    content_reasons: list[str] = []
    if "content" in fields_to_translate:
        content_ok, content_reasons = _validate_translated_bundle(
            {"content": fields_to_translate["content"]},
            {"content": translated_fields.get("content", "")},
            lang_code,
            target_script=resolved_script,
        )

    if not core_ok:
        _upsert_translation_cache(
            db,
            card_id=card.id,
            target_lang=cache_lang_key,
            provider=used_provider,
            source_hash=src_hash,
            translated_fields={},
            original_content=orig_content or None,
            status="unavailable",
            validation_passed=False,
            validation_reasons=core_reasons,
        )
        return {
            "card_id": card.id,
            "target_language": lang_code,
            "target_script": resolved_script or spec.script,
            "language_name": spec.name,
            "rtl": effective_rtl,
            "status": "unavailable",
            "translation_available": False,
            "fallback_to_original": True,
            "provider": used_provider,
            "cached": False,
            "validation_reasons": core_reasons,
            "original_headline": orig_headline,
            "original_summary": orig_summary,
            "original_why": orig_why,
            "original_content": orig_content or None,
            "translated_headline": None,
            "translated_summary": None,
            "translated_why": None,
            "translated_content": None,
        }

    safe_content = translated_fields.get("content") if content_ok else None
    all_notes = content_reasons if not content_ok else []
    _upsert_translation_cache(
        db,
        card_id=card.id,
        target_lang=cache_lang_key,
        provider=used_provider,
        source_hash=src_hash,
        translated_fields={**core_trans, "content": safe_content},
        original_content=orig_content or None,
        status="translated",
        validation_passed=True,
        validation_reasons=all_notes,
    )
    return {
        "card_id": card.id,
        "target_language": lang_code,
        "target_script": resolved_script or spec.script,
        "language_name": spec.name,
        "rtl": effective_rtl,
        "status": "translated",
        "translation_available": True,
        "fallback_to_original": False,
        "provider": used_provider,
        "cached": False,
        "validation_reasons": all_notes,
        "original_headline": orig_headline,
        "original_summary": orig_summary,
        "original_why": orig_why,
        "original_content": orig_content or None,
        "translated_headline": core_trans.get("headline"),
        "translated_summary": core_trans.get("summary"),
        "translated_why": core_trans.get("why"),
        "translated_content": safe_content,
    }


def _upsert_translation_cache(
    db: Session,
    *,
    card_id: str,
    target_lang: str,
    provider: str,
    source_hash: str,
    translated_fields: dict[str, Any],
    original_content: str | None,
    status: str,
    validation_passed: bool,
    validation_reasons: list[str],
) -> None:
    row = (
        db.query(CardTranslation)
        .filter(CardTranslation.card_id == card_id, CardTranslation.target_language == target_lang)
        .one_or_none()
    )
    if row is None:
        row = CardTranslation(
            id=new_id(),
            card_id=card_id,
            target_language=target_lang,
            provider=provider,
            source_hash=source_hash,
            translated_headline=translated_fields.get("headline"),
            translated_summary=translated_fields.get("summary"),
            translated_why=translated_fields.get("why"),
            translated_content=translated_fields.get("content"),
            original_content=original_content,
            status=status,
            validation_passed=validation_passed,
            validation_reasons=validation_reasons,
        )
        db.add(row)
    else:
        row.provider = provider
        row.source_hash = source_hash
        row.translated_headline = translated_fields.get("headline")
        row.translated_summary = translated_fields.get("summary")
        row.translated_why = translated_fields.get("why")
        row.translated_content = translated_fields.get("content")
        row.original_content = original_content
        row.status = status
        row.validation_passed = validation_passed
        row.validation_reasons = validation_reasons
    db.commit()
