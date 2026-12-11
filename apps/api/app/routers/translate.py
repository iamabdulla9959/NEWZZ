from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Card, CardTranslation
from app.translation import LANGUAGE_BY_CODE, SUPPORTED_LANGUAGES
from app.translation_service import get_provider_diagnostics, translate_card_record, _content_hash
from app.translation_limits import consume_translation_budget

router = APIRouter(prefix="/translate", tags=["translation"])


class BatchTranslateIn(BaseModel):
    card_ids: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(default_factory=list, max_length=10)
    target_lang: str = Field(default="en", min_length=2, max_length=16)
    include_content: bool = False


@router.get("/languages")
def list_languages() -> dict:
    """Return selectable languages plus evidence-backed operational/review states."""
    diag = get_provider_diagnostics()
    provider_configured = diag["active_provider"] != "none"
    return {
        "total": len(SUPPORTED_LANGUAGES),
        "provider_diagnostics": diag,
        "languages": [
            {
                "code": lang.code,
                "name": lang.name,
                "native": lang.native,
                "script": lang.script,
                "rtl": lang.rtl,
                "bhashini_code": lang.bhashini_code,
                "indictrans2_code": lang.indictrans2_code,
                "selectable": True,
                "provider_credentials_configured": provider_configured,
                "translation_operational": False if lang.code != "en" else True,
                "translation_quality_validated": False if lang.code != "en" else None,
                "native_reviewer_status": "not_applicable" if lang.code == "en" else "not_reviewed",
                "availability_status": (
                    "source_language" if lang.code == "en"
                    else "experimental_unvalidated" if provider_configured
                    else "source_language_fallback_only"
                ),
            }
            for lang in SUPPORTED_LANGUAGES
        ],
    }


@router.get("/card/{card_id}")
def translate_card(
    card_id: str,
    request: Request,
    lang: str = Query(default="en"),
    include_content: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict:
    """Translates a published card headline/summary server-side (never exposes full scraped article body publicly)."""
    card = (
        db.query(Card)
        .filter(Card.id == card_id, Card.verified_status == "published")
        .one_or_none()
    )
    if card is None:
        raise HTTPException(status_code=404, detail="card not found")
    lang_code = (lang or "en").strip().lower()
    if lang_code != "en" and lang_code in LANGUAGE_BY_CODE:
        src_hash = _content_hash(card.headline, card.summary, card.priority_reason, "")
        cached = (
            db.query(CardTranslation)
            .filter(
                CardTranslation.card_id == card.id,
                CardTranslation.target_language == lang_code,
                CardTranslation.source_hash == src_hash,
                CardTranslation.validation_passed.is_(True),
            )
            .one_or_none()
        )
        if cached is not None:
            return _strip_public_full_body(translate_card_record(db, card, lang, include_content=False))
    identity = _client_identity(request)
    consume_translation_budget(identity, 1)
    result = translate_card_record(db, card, lang, include_content=False)
    return _strip_public_full_body(result)


@router.post("/batch")
def translate_cards_batch(
    payload: BatchTranslateIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    """Batch-translates up to 25 published cards server-side, serving cached translations immediately."""
    lang = (payload.target_lang or "en").strip().lower()
    if lang not in LANGUAGE_BY_CODE:
        return {
            "target_language": lang,
            "rtl": False,
            "items": [],
            "error": f"unsupported_language:{lang}",
        }

    card_ids = list(dict.fromkeys(str(cid).strip() for cid in payload.card_ids if str(cid).strip()))
    if not card_ids:
        return {"target_language": lang, "rtl": LANGUAGE_BY_CODE[lang].rtl, "items": []}

    cards = (
        db.query(Card)
        .filter(Card.id.in_(card_ids), Card.verified_status == "published")
        .all()
    )
    by_id = {c.id: c for c in cards}

    uncached_count = 0
    if lang != "en" and cards:
        cached_map = {
            row.card_id: row
            for row in db.query(CardTranslation)
            .filter(
                CardTranslation.card_id.in_(list(by_id.keys())),
                CardTranslation.target_language == lang,
                CardTranslation.validation_passed.is_(True),
            )
            .all()
        }
        for cid in card_ids:
            card = by_id.get(cid)
            if card is None:
                continue
            src_hash = _content_hash(card.headline, card.summary, card.priority_reason, "")
            hit = cached_map.get(cid)
            if hit is None or hit.source_hash != src_hash:
                uncached_count += 1

    if uncached_count > 0:
        consume_translation_budget(_client_identity(request), uncached_count)
    results = []
    for cid in card_ids:
        card = by_id.get(cid)
        if card is None:
            continue
        res = translate_card_record(
            db,
            card,
            lang,
            include_content=False,
        )
        results.append(_strip_public_full_body(res))
    return {
        "target_language": lang,
        "rtl": LANGUAGE_BY_CODE[lang].rtl,
        "items": results,
    }


def _strip_public_full_body(record: dict) -> dict:
    """Copyright safeguard: public HTTP translation endpoints never redistribute full article bodies."""
    cleaned = dict(record)
    cleaned["original_content"] = None
    cleaned["translated_content"] = None
    return cleaned


def _client_identity(request: Request) -> str:
    """Use the network peer as the quota anchor so rotating device IDs cannot bypass limits."""
    return request.client.host if request.client else "unknown"
