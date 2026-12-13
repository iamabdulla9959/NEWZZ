from collections import deque
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
import sqlalchemy as sa
from sqlalchemy.orm import Session, selectinload

_FEED_CACHE_VERSION: int = 1


def get_feed_cache_version() -> int:
    return _FEED_CACHE_VERSION


def invalidate_feed_cache() -> int:
    global _FEED_CACHE_VERSION
    _FEED_CACHE_VERSION += 1
    return _FEED_CACHE_VERSION

# Ensure repo root is available
_repo_root = Path(__file__).resolve().parents[4]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
_worker_root = _repo_root / "apps" / "worker"
if str(_worker_root) not in sys.path:
    sys.path.insert(0, str(_worker_root))

from app.db import get_db
from app.models import Card, CardTranslation, EditorialHistory, ReviewQueueItem, UserPreferences, new_id
from app.translation import LANGUAGE_BY_CODE, RTL_LANGUAGES, resolve_language_and_script
from app.translation_service import _content_hash
from app.schemas import (
    CardOut,
    CardReportIn,
    CardReportOut,
    CardSourceOut,
    FeedOut,
    UserPreferencesIn,
    UserPreferencesOut,
)
from worker.source_permissions import get_official_institution_metadata, is_action_permitted, is_official_institution_url
from worker.verify import SourceRef, count_independent_sources, is_publish_eligible, determine_verification_type

router = APIRouter()

_REPORT_WINDOW_SECONDS = 300
_REPORT_MAX_PER_WINDOW = 10
_REPORT_BUCKETS: dict[str, deque[float]] = {}


@router.get("/card/{card_id}/history")
def get_editorial_history(card_id: str, db: Session = Depends(get_db)) -> dict:
    card = db.query(Card).filter(Card.id == card_id, Card.verified_status == "published").one_or_none()
    if card is None:
        raise HTTPException(status_code=404, detail="card not found")
    events = (
        db.query(EditorialHistory).filter(EditorialHistory.card_id == card_id)
        .order_by(EditorialHistory.occurred_at.asc(), EditorialHistory.id.asc()).all()
    )
    return {"card_id": card_id, "events": [
        {"article_id": event.article_id, "event_type": event.event_type,
         "previous_value": event.previous_value, "new_value": event.new_value,
         "occurred_at": event.occurred_at.isoformat(), "actor": event.actor,
         "reason": event.reason, "supporting_evidence": event.supporting_evidence}
        for event in events
    ]}


@router.get("/feed", response_model=FeedOut)
def get_feed(
    response: Response,
    db: Session = Depends(get_db),
    categories: str | None = Query(default=None),
    category: str | None = Query(default=None),
    district: str | None = Query(default=None),
    state: str | None = Query(default=None),
    device_id: str | None = Query(default=None),
    lang: str | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
) -> FeedOut:
    if not categories and category:
        categories = category

    # Canonical category and synonyms mapping to guarantee matching across all DB conventions
    _CAT_SYNONYMS = {
        "tech": ["tech", "technology"],
        "technology": ["tech", "technology"],
        "international": ["international", "world", "global"],
        "world": ["world", "international", "global"],
        "global": ["world", "international", "global"],
        "national": ["national", "india", "politics", "political"],
        "politics": ["politics", "political", "national", "governance", "policy", "india"],
        "business": ["business", "economy", "finance"],
        "science": ["science", "space"],
        "health": ["health", "medical"],
        "sports": ["sports", "sport"],
        "entertainment": ["entertainment", "cinema", "movies", "culture"],
        "environment": ["environment", "climate", "nature"],
        "state": ["state", "regional"],
        "education": ["education"],
    }

    def _canonicalize(cat: str) -> str:
        """Returns canonical category for any case-variant."""
        syns = _CAT_SYNONYMS.get(cat.strip().lower())
        if syns:
            return syns[0].capitalize()
        return cat.strip().capitalize()

    def _build_query(wanted_cats: list[str]):
        # Established authentic provenance categories for public news feed:
        # Excludes: synthetic seed data ('seed', 'seed_demo'), development tests ('dev_testing', 'development_test'),
        # and unresolved legacy records (NULL or 'legacy_unresolved').
        authentic_creators = ["live_pipeline", "authentic_ingested", "website_scraping_bot", "editorially_created"]
        excluded_creators = ["seed", "seed_demo", "dev_testing", "development_test", "legacy_unresolved"]

        q = (
            db.query(Card)
            .options(selectinload(Card.sources))
            .filter(
                Card.verified_status == "published",
                Card.created_by.is_not(None),
                Card.created_by.in_(authentic_creators),
                Card.created_by.notin_(excluded_creators),
                Card.content_type == "NEWS",
                ~Card.summary.like("%In a significant development, primary news reports%"),
                ~Card.summary.like("%Technical committees and administrative task forces%"),
                ~Card.summary.like("%supervisory delegations will continue reviewing%"),
            )
        )
        if wanted_cats:
            # Robust case-insensitive match: expand every category with all synonyms
            lower_wanted = set()
            for c in wanted_cats:
                c_low = c.strip().lower()
                lower_wanted.add(c_low)
                for syn in _CAT_SYNONYMS.get(c_low, []):
                    lower_wanted.add(syn.lower())
            q = q.filter(sa.func.lower(Card.category).in_(list(lower_wanted)))

        # Location Filtering:
        # If user selects 'state' category tab, show news for their state (or state-neutral).
        is_strictly_state_cat = len(wanted_cats) == 1 and wanted_cats[0].lower() == "state"
        if state and is_strictly_state_cat:
            q = q.filter(
                sa.or_(
                    sa.func.lower(Card.state) == state.strip().lower(),
                    Card.state.is_(None)
                )
            )
        return q

    wanted = []
    if categories:
        raw_cats = [c.strip() for c in categories.split(",") if c.strip() and c.strip().lower() not in ("all",)]
        # Canonicalize each wanted category so filtering works against stored canonical values
        wanted = [_canonicalize(c) for c in raw_cats]
    
    is_strictly_state_cat = len(wanted) == 1 and wanted[0].lower() == "state"
    query = _build_query(wanted)
    fallback_used = False
    fallback_level = None

    # A selected category is an explicit user filter. Do not silently replace
    # an empty district feed with state or national stories; that makes the
    # category controls appear broken and mislabels the news being shown.

    # Retrieve user category preferences if device_id provided
    category_order: list[str] = []
    if device_id:
        pref = db.query(UserPreferences).filter(UserPreferences.device_id == device_id).first()
        if pref and pref.category_order:
            category_order = [str(c) for c in pref.category_order if c]

    # Fetch candidate cards matching baseline category and location constraints
    candidates = query.all()

    now = datetime.now(timezone.utc)
    from packages.ranking_engine.feed_ranking_engine import (
        FeedRankingEngine,
        is_disaster_demoted_to_bottom,
        is_minor_foreign_earthquake,
    )
    from packages.ranking_engine.freshness_engine import FreshnessEngine
    from packages.ranking_engine.importance_engine import ImportanceEngine
    from packages.ranking_engine.relevance_engine import RelevanceEngine
    from packages.ranking_engine.urgency_engine import UrgencyEngine
    from packages.ranking_engine.verification_engine import VerificationEngine
    from packages.ranking_engine.importance_levels import classify_importance

    scored_cards: list[Card] = []
    seen_cluster_keys: dict[tuple[str, str], Card] = {}

    _DUP_STOPWORDS = {
        "the", "for", "and", "with", "from", "over", "into", "that", "this",
        "after", "says", "news", "live", "event", "ceremony", "cultural",
        "prime", "minister", "ministers", "un", "new",
    }
    _DUP_SYNONYMS = {
        "awards": "award",
        "prizes": "award",
        "prize": "award",
        "addresses": "address",
        "named": "name",
        "names": "name",
        "opens": "address",
        "attends": "attend",
        "welcomed": "attend",
    }
    _DISTINCT_PLACE_RE = re.compile(
        r"\b(mumbai|delhi|chennai|kolkata|hyderabad|bengaluru|ahmedabad|pune|"
        r"jaipur|lucknow|igi|prague|toronto|indonesia|peru|alaska|russia|"
        r"mauritius|vanuatu|timor|yelizovo|tual)\b",
        re.IGNORECASE,
    )

    def _headline_signature(text: str) -> tuple[str, set[str], set[str], set[str]]:
        lower = (text or "").lower()
        cleaned = re.sub(r"[^a-z0-9\s]", " ", lower)
        norm_tokens: list[str] = []
        for w in cleaned.split():
            if len(w) < 3 or w in _DUP_STOPWORDS:
                continue
            norm_tokens.append(_DUP_SYNONYMS.get(w, w))
        nums = set(re.findall(r"\d+(?:\.\d+)?", lower))
        places = set(_DISTINCT_PLACE_RE.findall(lower))
        return " ".join(norm_tokens[:12]), set(norm_tokens), nums, places

    def _is_near_duplicate(
        sig_a: tuple[str, str, set[str], set[str], set[str]],
        sig_b: tuple[str, str, set[str], set[str], set[str]],
    ) -> bool:
        cat_a, exact_a, toks_a, nums_a, places_a = sig_a
        cat_b, exact_b, toks_b, nums_b, places_b = sig_b
        ca, cb = cat_a.lower(), cat_b.lower()
        if exact_a and exact_a == exact_b:
            return True
        if ca != cb and not ({ca, cb} <= {"national", "politics", "state"}):
            return False
        if not toks_a or not toks_b:
            return False
        if nums_a and nums_b and nums_a != nums_b:
            return False
        if places_a and places_b and places_a.isdisjoint(places_b):
            return False
        shared = len(toks_a & toks_b)
        min_len = min(len(toks_a), len(toks_b))
        return shared >= 3 and (shared / min_len) >= 0.65

    for card in candidates:
        sources_list = card.sources or []
        verification = _verification_metadata(sources_list, scope=card.category or "")
        # Never serialize a published badge when the stored source links cannot
        # establish two independent, direct publishers.
        if not verification["eligible"] or card.verification_type == "flagged_conflict":
            continue
        if is_minor_foreign_earthquake(
            card.headline,
            card.summary or "",
            sources=sources_list,
            state=card.state,
        ):
            continue
        # 1. Importance (0..100) - Dynamic contextual multi-dimensional evaluation
        dims, imp = ImportanceEngine.analyze_event_text(card.headline, card.summary, card.category)

        combined_text = f"{card.headline} {card.summary}".lower()
        # Lifestyle / culture / celebrity stories must never receive disaster-level importance
        if re.search(r"\b(museum|painting|exhibition|art gallery|celebrity|actor spotted|fashion show|red carpet)\b", combined_text):
            imp = min(imp, 30.0)

        # 2. Urgency (0..100) - Contextual real-world urgency
        urg, urg_reason = UrgencyEngine.calculate_urgency(card.headline, card.summary)
        
        # 3. Freshness (0..100) - Dynamic decay relative to request time
        pub_dt = card.published_at
        frsh = FreshnessEngine.calculate_freshness(published_at=pub_dt, current_time=now)
        
        # 4. Verification (0..100)
        ver = float(getattr(card, "verification_score", 0.0) or 0.0)
        tier1_count = 0
        if ver <= 0.0:
            src_dicts = []
            for s in sources_list:
                is_t1 = s.trust_tier in ("1", "Tier 1")
                if is_t1:
                    tier1_count += 1
                src_dicts.append({"name": s.name, "tier": s.trust_tier})
            ver, _ = VerificationEngine.calculate_verification(src_dicts)
        else:
            tier1_count = sum(1 for s in sources_list if s.trust_tier in ("1", "Tier 1"))

        # 5. Personal Relevance (0..100) - Tailored to requesting user
        rel = RelevanceEngine.calculate_relevance(
            story_category=card.category,
            story_district=card.district,
            story_state=card.state,
            user_district=district,
            user_state=state,
            user_category_order=category_order,
        )

        # 6. Final Deterministic Multi-Dimensional Feed Score (0..100)
        scoring_out = FeedRankingEngine.compute_final_score(
            objective_importance=imp,
            urgency=urg,
            freshness=frsh,
            personal_relevance=rel,
            verification_confidence=ver,
            dimensions=dims,
            urgency_reason=urg_reason,
            source_count=len(sources_list),
            tier1_count=tier1_count,
        )

        # Attach computed dynamic attributes for serialization
        card.importance_score = scoring_out.objective_importance
        card.impact_evidence = dims.model_dump()
        card.importance_level, card.importance_explanation = classify_importance(
            scoring_out.objective_importance, scoring_out.urgency, card.impact_evidence
        )
        card.urgency_score = scoring_out.urgency
        card.freshness_score = scoring_out.freshness
        card.verification_score = scoring_out.verification_confidence
        card.personal_relevance_score = scoring_out.personal_relevance
        card.final_feed_score = scoring_out.final_feed_score
        card.priority_reason = scoring_out.priority_reason

        # Deduplicate per cluster AND normalized headline, keeping highest scoring representation
        cluster_key = card.cluster_id or card.id
        if cluster_key in seen_cluster_keys:
            if card.final_feed_score > seen_cluster_keys[cluster_key].final_feed_score:
                seen_cluster_keys[cluster_key] = card
        else:
            seen_cluster_keys[cluster_key] = card

    # Authoritative Final Ranking Order:
    # 1) Non-disaster news & severe active Indian emergencies first (routine/foreign disasters at the bottom)
    # 2) User-state priority (when viewing strictly state category)
    # 3) final_feed_score DESC, published_at DESC, created_at DESC
    def _state_priority(c: Card) -> int:
        if state and c.state and c.state.strip().lower() == state.strip().lower():
            return 2  # exact state match
        if state and state.strip().lower() in ((c.headline or "") + " " + (c.district or "")).lower():
            return 1  # mentioned in headline or district
        return 0

    def _is_demoted_disaster(c: Card) -> bool:
        return is_disaster_demoted_to_bottom(
            c.headline,
            c.summary or "",
            sources=c.sources or [],
            state=c.state,
            urgency_score=float(getattr(c, "urgency_score", 0.0) or 0.0),
        )

    ranked_rows = sorted(
        seen_cluster_keys.values(),
        key=lambda c: (
            0 if _is_demoted_disaster(c) else 1,
            _state_priority(c) if is_strictly_state_cat else 0,
            c.final_feed_score,
            c.published_at.timestamp() if c.published_at else 0.0,
            c.created_at.timestamp() if c.created_at else 0.0,
        ),
        reverse=True,
    )
    unique_rows: list[Card] = []
    seen_signatures: list[tuple[str, str, set[str], set[str], set[str]]] = []
    for c in ranked_rows:
        sig = (_canonicalize(c.category or ""), *_headline_signature(c.headline))
        if any(_is_near_duplicate(sig, prev_sig) for prev_sig in seen_signatures):
            continue
        seen_signatures.append(sig)
        unique_rows.append(c)

    total = len(unique_rows)
    rows = unique_rows[offset : offset + limit]
    empty_reason = "no_eligible_stories" if not rows and total == 0 else None

    target_lang_base, resolved_script, effective_rtl, _ = resolve_language_and_script(lang or "en")
    target_lang = target_lang_base if (lang and lang.strip()) else ""
    cache_lang_key = f"{target_lang}-{resolved_script}" if (target_lang and resolved_script) else target_lang
    cached_translations: dict[str, CardTranslation] = {}
    if target_lang and target_lang != "en" and target_lang in LANGUAGE_BY_CODE and rows:
        row_ids = [c.id for c in rows]
        tx_rows = (
            db.query(CardTranslation)
            .filter(
                CardTranslation.card_id.in_(row_ids),
                CardTranslation.target_language == cache_lang_key,
                CardTranslation.validation_passed.is_(True),
            )
            .all()
        )
        by_card_id = {c.id: c for c in rows}
        for tx in tx_rows:
            card_obj = by_card_id.get(tx.card_id)
            if card_obj is None:
                continue
            expected_hash = _content_hash(card_obj.headline, card_obj.summary)
            if tx.source_hash == expected_hash:
                cached_translations[tx.card_id] = tx

    response.headers["Cache-Control"] = "no-cache, must-revalidate"
    response.headers["X-Feed-Version"] = str(get_feed_cache_version())

    return FeedOut(
        items=[
            _to_out(
                c,
                target_lang=target_lang or None,
                cached_tx=cached_translations.get(c.id),
                target_rtl=effective_rtl,
            )
            for c in rows
        ],
        offset=offset,
        limit=limit,
        total=total,
        fallback_used=fallback_used,
        fallback_level=fallback_level,
        empty_reason=empty_reason,
    )


@router.get("/user/{device_id}/preferences", response_model=UserPreferencesOut)
def get_user_preferences(device_id: str, db: Session = Depends(get_db)) -> UserPreferencesOut:
    pref = db.query(UserPreferences).filter(UserPreferences.device_id == device_id).first()
    if pref is None:
        return UserPreferencesOut(device_id=device_id, category_order=[], preferred_language="en", preferred_state=None)
    return UserPreferencesOut(
        device_id=pref.device_id,
        category_order=pref.category_order or [],
        preferred_language=getattr(pref, "preferred_language", "en") or "en",
        preferred_state=getattr(pref, "preferred_state", None),
        created_at=pref.created_at,
        updated_at=pref.updated_at,
    )


@router.put("/user/{device_id}/preferences", response_model=UserPreferencesOut)
def update_user_preferences(
    device_id: str,
    payload: UserPreferencesIn,
    db: Session = Depends(get_db),
) -> UserPreferencesOut:
    pref_lang = (payload.preferred_language or "en").strip().lower()
    if pref_lang not in LANGUAGE_BY_CODE:
        pref_lang = "en"
    pref = db.query(UserPreferences).filter(UserPreferences.device_id == device_id).first()
    if pref is None:
        pref = UserPreferences(
            id=new_id(),
            device_id=device_id,
            category_order=payload.category_order,
            preferred_language=pref_lang,
            preferred_state=payload.preferred_state,
        )
        db.add(pref)
    else:
        pref.category_order = payload.category_order
        pref.preferred_language = pref_lang
        if payload.preferred_state is not None:
            pref.preferred_state = payload.preferred_state
    db.commit()
    db.refresh(pref)
    return UserPreferencesOut(
        device_id=pref.device_id,
        category_order=pref.category_order or [],
        preferred_language=pref.preferred_language or "en",
        preferred_state=pref.preferred_state,
        created_at=pref.created_at,
        updated_at=pref.updated_at,
    )


@router.get("/card/{card_id}/sources", response_model=list[CardSourceOut])
def get_card_sources(card_id: str, db: Session = Depends(get_db)) -> list[CardSourceOut]:
    card = (
        db.query(Card)
        .options(selectinload(Card.sources))
        .filter(Card.id == card_id, Card.verified_status == "published")
        .one_or_none()
    )
    if card is None:
        raise HTTPException(status_code=404, detail="card not found")
    return [_classify_card_source(s) for s in card.sources]


def _classify_card_source(source) -> CardSourceOut:
    raw_url = (getattr(source, "url", "") or "").strip()
    is_aggregator = "google" in raw_url.lower() or "news.google" in raw_url.lower()
    url_type = "aggregator" if is_aggregator else "direct"

    source_id_str = str(getattr(source, "source_id", "") or "")
    tier_str = str(getattr(source, "trust_tier", "") or "")
    name_str = getattr(source, "name", "") or ""

    if (
        source_id_str == "00000000-0000-0000-0000-000000000000"
        or tier_str in ("3", 3)
        or "unresolved" in name_str.lower()
        or "legacy unresolved provenance" in name_str.lower()
    ):
        provenance_status = "unresolved"
    elif url_type == "aggregator":
        provenance_status = "unresolved"
    elif url_type == "direct":
        url_lower = raw_url.lower()
        name_lower = name_str.lower()
        if "bbc" in name_lower and ("bbc.co.uk" in url_lower or "bbci.co.uk" in url_lower):
            provenance_status = "verified_identity"
        elif "the new york times" in name_lower and "nytimes.com" in url_lower:
            provenance_status = "verified_identity"
        elif any(dom in url_lower for dom in ["bbc.co.uk", "nytimes.com"]) and not any(t in name_lower for t in ["bbc", "new york times"]):
            provenance_status = "domain_conflict"
        else:
            provenance_status = "name_only_match"
    else:
        provenance_status = "name_only_match"

    return CardSourceOut(
        source_id=source.source_id,
        name=source.name,
        url=source.url,
        trust_tier=source.trust_tier,
        url_type=url_type,
        provenance_status=provenance_status,
    )


def _verification_metadata(sources, scope: str = "") -> dict:
    refs = []
    for source in sources:
        src_url = getattr(source, "url", "") or ""
        src_id = str(getattr(source, "source_id", "") or "")
        src_name = getattr(source, "name", "") or ""
        parent_src = getattr(source, "source", None)
        v_local = bool(getattr(source, "verified_local_source", False) or getattr(parent_src, "verified_local_source", False))
        refs.append(
            SourceRef(
                source_id=src_id,
                trust_tier=getattr(source, "trust_tier", ""),
                name=src_name,
                url=src_url,
                verified_local_source=v_local,
                official_institution=is_official_institution_url(src_url),
                permitted_for_corroboration=is_action_permitted(
                    "count_for_corroboration",
                    source_id=src_id,
                    source_name=src_name,
                    url=src_url,
                ),
            )
        )
    groups = count_independent_sources(refs)
    return {
        "independent_source_count": len(groups),
        "eligible": is_publish_eligible(refs, scope=scope),
        "verification_type": determine_verification_type(refs, scope=scope),
    }


def _ensure_unsplash_utm(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    if "utm_source=" in cleaned:
        return cleaned
    sep = "&" if "?" in cleaned else "?"
    return f"{cleaned}{sep}utm_source=newzz&utm_medium=referral"


def _clean_priority_reason(reason: str | None) -> str:
    text = (reason or "").strip()
    if not text:
        return ""
    if re.match(
        r"^(?:corroborated\s+across\s+\d+|supported\s+by\s+\d+|published\s+directly\s+by)",
        text,
        re.IGNORECASE,
    ):
        return ""
    return text


def _to_out(
    card: Card,
    *,
    target_lang: str | None = None,
    cached_tx: CardTranslation | None = None,
    target_rtl: bool | None = None,
) -> CardOut:
    sources_out = [_classify_card_source(s) for s in (card.sources or [])]
    verification = _verification_metadata(card.sources or [], scope=card.category or "")
    corroboration_count = verification["independent_source_count"]
    is_single_source = corroboration_count <= 1
    ver_type = (
        "flagged_conflict" if card.verification_type == "flagged_conflict"
        else verification["verification_type"] if verification["eligible"]
        else "single_source" if corroboration_count == 1
        else "unverified"
    )

    tx_status = "original"
    tx_headline = None
    tx_summary = None
    tx_why = None
    tx_provider = None
    is_rtl = False
    if target_lang and target_lang != "en":
        if cached_tx is not None and cached_tx.validation_passed:
            tx_status = "translated"
            tx_headline = cached_tx.translated_headline
            tx_summary = cached_tx.translated_summary
            tx_why = cached_tx.translated_why
            tx_provider = cached_tx.provider
            is_rtl = target_rtl if target_rtl is not None else (target_lang in RTL_LANGUAGES)
        else:
            tx_status = "unavailable"

    # Strict Unsplash attribution safeguard: strip image_url if photographer or profile URL is missing
    img_url = (card.image_url or "").strip() or None
    img_author = (card.image_author or "").strip() or None
    img_author_url = _ensure_unsplash_utm(card.image_author_url)
    img_is_illustrative = False
    img_caption = None
    img_src_name = None
    img_src_url = None
    if img_url and img_author and img_author_url:
        img_is_illustrative = True
        img_caption = "Illustrative image"
        img_src_name = "Unsplash"
        img_src_url = "https://unsplash.com/?utm_source=newzz&utm_medium=referral"
    else:
        img_url = None
        img_author = None
        img_author_url = None

    evidence = getattr(card, "impact_evidence", None)
    evidence_dict = evidence if isinstance(evidence, dict) else {}
    issuing_authority = evidence_dict.get("issuing_authority")
    if not issuing_authority and ver_type == "official_source":
        for src in card.sources or []:
            meta = get_official_institution_metadata(getattr(src, "url", None))
            if meta:
                issuing_authority = meta["issuing_authority"]
                break
        if not issuing_authority and sources_out:
            issuing_authority = sources_out[0].name
    applicable_period = evidence_dict.get("applicable_period")
    raw_supporting = evidence_dict.get("summary_supporting_sources")
    supporting_sources = [str(s) for s in raw_supporting] if isinstance(raw_supporting, list) else []

    return CardOut(
        id=card.id,
        headline=card.headline,
        summary=card.summary,
        category=card.category,
        verified_status=card.verified_status if verification["eligible"] else "pending_review",
        verification_type=ver_type,
        corroboration_count=corroboration_count,
        is_single_source=is_single_source,
        created_at=card.created_at,
        published_at=card.published_at,
        newzz_published_at=getattr(card, "newzz_published_at", None),
        district=card.district,
        state=card.state,
        objective_score=getattr(card, "objective_score", 0.0) or 0.0,
        priority_score=getattr(card, "priority_score", 5) or 5,
        importance_score=getattr(card, "importance_score", 0.0) or 0.0,
        importance_level=getattr(card, "importance_level", "Low") or "Low",
        importance_explanation=getattr(card, "importance_explanation", "") or "",
        urgency_score=getattr(card, "urgency_score", 0.0) or 0.0,
        freshness_score=getattr(card, "freshness_score", 0.0) or 0.0,
        verification_score=getattr(card, "verification_score", 0.0) or 0.0,
        personal_relevance_score=getattr(card, "personal_relevance_score", 0.0) or 0.0,
        final_feed_score=getattr(card, "final_feed_score", 0.0) or 0.0,
        priority_reason=_clean_priority_reason(getattr(card, "priority_reason", "") or ""),
        impact_evidence=evidence,
        image_url=img_url,
        image_author=img_author,
        image_author_url=img_author_url,
        image_is_illustrative=img_is_illustrative,
        image_caption=img_caption,
        image_source_name=img_src_name,
        image_source_url=img_src_url,
        issuing_authority=issuing_authority,
        applicable_period=applicable_period,
        summary_supporting_sources=supporting_sources,
        sources=sources_out,
        original_language="en",
        translation_language=target_lang or "en",
        translation_status=tx_status,
        translated_headline=tx_headline,
        translated_summary=tx_summary,
        translated_why=tx_why,
        translation_provider=tx_provider,
        rtl=is_rtl,
    )


@router.post("/card/{card_id}/report", response_model=CardReportOut)
def report_card_issue(
    card_id: str,
    payload: CardReportIn,
    request: Request,
    db: Session = Depends(get_db),
) -> CardReportOut:
    """Allows readers to flag factual inaccuracies, translation issues, or offensive AI content."""
    card = db.query(Card).filter(Card.id == card_id, Card.verified_status == "published").one_or_none()
    if card is None:
        raise HTTPException(status_code=404, detail="card not found")

    peer = request.client.host if request.client else "unknown"
    bucket_key = f"{peer}:{payload.device_id or 'anon'}"
    now = time.monotonic()
    q = _REPORT_BUCKETS.setdefault(bucket_key, deque())
    while q and (now - q[0]) > _REPORT_WINDOW_SECONDS:
        q.popleft()
    if len(q) >= _REPORT_MAX_PER_WINDOW:
        raise HTTPException(status_code=429, detail="report rate limit exceeded; please try again later")
    q.append(now)

    actor = (payload.device_id or peer or "reader")[:64]
    detail_clean = payload.details.strip()
    reason_text = f"{payload.reason}: {detail_clean}" if detail_clean else payload.reason
    review_id = new_id()
    db.add(
        ReviewQueueItem(
            id=review_id,
            card_id=card.id,
            reasons=[f"reader_report:{payload.reason}"],
            source_excerpts=detail_clean[:1000] if detail_clean else f"Reader reported {payload.reason}",
            status="pending",
        )
    )
    first_article_id = next(
        (str(cs.article_id) for cs in (card.sources or []) if getattr(cs, "article_id", None)),
        card.id,
    )
    db.add(
        EditorialHistory(
            id=new_id(),
            article_id=first_article_id,
            card_id=card.id,
            event_type="reader_report",
            previous_value={"verified_status": card.verified_status},
            new_value={
                "verified_status": card.verified_status,
                "review_item_id": review_id,
                "reason_code": payload.reason,
            },
            actor=actor,
            reason=reason_text[:1000],
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    return CardReportOut(
        status="queued_for_review",
        card_id=card.id,
        reason=payload.reason,
        review_item_id=review_id,
    )
