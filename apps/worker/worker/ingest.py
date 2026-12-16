from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
import os
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

TRACKING_QUERY_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "gclid",
    "fbclid",
    "ref",
    "ocid",
    "ncid",
    "igshid",
    "msclkid",
}

CANONICAL_ARTICLE_CATEGORIES = {
    "tech": "tech",
    "technology": "tech",
    "world": "international",
    "world news": "international",
    "international": "international",
    "intl": "international",
    "global": "international",
    "national": "national",
    "india": "national",
    "politics": "politics",
    "political": "politics",
    "business": "business",
    "economy": "business",
    "finance": "business",
    "science": "science",
    "health": "health",
    "medical": "health",
    "sports": "sports",
    "sport": "sports",
    "entertainment": "entertainment",
    "environment": "environment",
    "climate": "environment",
    "state": "state",
    "regional": "state",
    "education": "education",
    "district": "district",
    "local": "local",
}

TIER_1_SCRAPER_DOMAINS = {
    "bbc.co.uk", "bbc.com", "nytimes.com", "thehindu.com", "timesofindia.indiatimes.com",
    "indiatimes.com", "indianexpress.com", "ndtv.com", "reuters.com", "reutersagency.com",
    "apnews.com", "bloomberg.com", "newsonair.gov.in", "pib.gov.in", "aljazeera.com",
}

TIER_2_SCRAPER_DOMAINS = {
    "wionews.com", "hindustantimes.com", "livemint.com", "economictimes.indiatimes.com",
    "deccanherald.com", "deccanchronicle.com", "theguardian.com", "techcrunch.com",
    "theverge.com", "nature.com", "sciencedaily.com", "telanganatoday.com", "oneindia.com",
}


def canonicalize_article_category(raw: str | None, default: str = "national") -> str:
    """Normalizes category variants across RSS, APIs, and web scraping into one canonical lowercase key."""
    if not raw or not str(raw).strip():
        return default
    lowered = str(raw).strip().lower()
    return CANONICAL_ARTICLE_CATEGORIES.get(lowered, lowered)


def validate_source_url(url: str | None) -> tuple[bool, str]:
    """Validates that an article source URL uses http/https and includes a valid host, returning normalized URL."""
    if not url or not str(url).strip():
        return False, ""
    raw = str(url).strip()
    try:
        parsed = urlparse(raw)
        if parsed.scheme.lower() not in ("http", "https"):
            return False, ""
        host = (parsed.hostname or "").strip().lower()
        if not host or ("." not in host and host not in ("localhost",)):
            return False, ""
        return True, normalize_article_url(raw)
    except Exception:
        return False, ""


def normalize_article_url(url: str) -> str:
    """Conservatively normalizes article URLs for deduplication.

    Rules:
    - Trims whitespace.
    - Lowercases scheme and netloc (domain).
    - Removes fragments (#...).
    - Removes common analytics/marketing tracking parameters while preserving
      content/pagination identifiers (id, article_id, story, p, etc.).
    - Sorts query parameters deterministically.
    - Strips trailing slash on non-root paths.
    """
    if not url:
        return ""
    try:
        parts = urlparse(url.strip())
        if not parts.scheme or not parts.netloc:
            return url.strip()

        scheme = parts.scheme.lower()
        netloc = parts.netloc.lower()

        path = parts.path
        if len(path) > 1 and path.endswith("/"):
            path = path.rstrip("/")

        query_pairs = parse_qsl(parts.query, keep_blank_values=True)
        filtered_pairs = [
            (k, v) for k, v in query_pairs
            if k.lower() not in TRACKING_QUERY_PARAMS
        ]
        filtered_pairs.sort(key=lambda item: item[0])
        clean_query = urlencode(filtered_pairs)

        return urlunparse((scheme, netloc, path, parts.params, clean_query, ""))
    except Exception:
        return url.strip()

import feedparser
import httpx
from langdetect import detect_langs
from sqlalchemy.orm import Session

from worker import paths  # noqa: F401 — puts apps/api on sys.path

from app.models import Article, Source, new_id
from worker.llm import LLMClient, TRANSLATION_SYSTEM_PROMPT_TEMPLATE

logger = logging.getLogger("newsreels.ingest")

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"

NEWSDATA_URL = "https://newsdata.io/api/1/latest"

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    # Normalize common Indian / feed timezone abbreviations for RFC 2822 / strptime parsing
    tz_map = {"IST": "+0530", "UTC": "+0000", "GMT": "+0000"}
    parts = raw.split()
    if parts and parts[-1].upper() in tz_map:
        raw = " ".join([*parts[:-1], tz_map[parts[-1].upper()]])
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        normalized = raw.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        dt = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        pass
    for fmt in ("%d %b %Y %H:%M:%S %z", "%d %b %Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(raw, fmt)
            return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def sanitize_article_text(text: str) -> str:
    cleaned = re.sub(r"ONLY\s+AVAILABLE\s+IN\s+PAID\s+PLANS.*", "", text, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"Subscribe\s+now\s+to\s+read.*", "", cleaned, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"You\s+don['’]t\s+have\s+any\s+Active\s+Subscription.*", "", cleaned, flags=re.IGNORECASE | re.DOTALL)
    return cleaned.strip()


def process_and_translate_text(
    title: str,
    raw_text: str,
    llm: LLMClient | None = None,
) -> tuple[str, str, str | None, float | None]:
    raw_text = sanitize_article_text(raw_text)
    """Detects language of scraped text.
    If not English, translates to English using the exact prompt:
    'Translate the following news article text from {source_language} to English. Preserve every fact, number, name, date, and quote exactly. Do not summarize, do not omit anything, do not add interpretation. If a term has no exact English equivalent, translate literally and add a short bracketed clarification. Output only the translated text, nothing else.'

    Returns:
    (raw_text_for_clustering, original_text, original_language, translation_confidence)
    """
    combined = f"{title}\n{raw_text}".strip()
    detected_lang = "en"
    confidence = 1.0

    try:
        if combined:
            predictions = detect_langs(combined)
            if predictions:
                detected_lang = predictions[0].lang
                confidence = float(predictions[0].prob)
    except Exception as exc:
        logger.debug("Language detection fallback to 'en': %s", exc)
        detected_lang = "en"
        confidence = 1.0

    original_text = raw_text

    if detected_lang == "en" or not raw_text.strip():
        return raw_text, original_text, "en", confidence

    # Non-English: translate via LLM
    if llm is not None:
        system_prompt = TRANSLATION_SYSTEM_PROMPT_TEMPLATE.format(source_language=detected_lang)
        user_prompt = f"TITLE: {title}\n\nTEXT:\n{raw_text}"
        try:
            translated = llm.complete_text(system_prompt, user_prompt)
            if translated.strip():
                return translated.strip(), original_text, detected_lang, confidence
        except Exception as exc:
            logger.warning("Translation failed for lang '%s', falling back to original: %s", detected_lang, exc)

    return raw_text, original_text, detected_lang, confidence


def _perm_check(action: str, source: Source, url: str | None = None) -> bool:
    from worker.source_permissions import is_action_permitted

    return is_action_permitted(
        action,
        source_id=source.id,
        source_name=source.name,
        url=url,
        rss_url=getattr(source, "rss_url", None),
        source_type=getattr(source, "source_type", None),
    )


def is_action_permitted_for_rss(source: Source, rss_url: str | None) -> bool:
    from worker.source_permissions import get_source_permission, is_strict_permissions_enabled

    rec = get_source_permission(
        source_id=source.id,
        source_name=source.name,
        rss_url=rss_url,
        source_type=getattr(source, "source_type", None),
    )
    if rec.publisher_key == "google_news":
        return False
    if rec.preserve_verbatim_rss or rec.fetch == "rss_only" or rec.fetch == "official_only":
        return True
    if not is_strict_permissions_enabled():
        return True
    return bool(rec.fetch and rec.fetch != "review_required")


def ingest_rss_source(
    db: Session,
    source: Source,
    client: httpx.Client | None = None,
    llm: LLMClient | None = None,
    expected_lease_holder: str | None = None,
    expected_lease_generation: int | None = None,
    lease_name: str = "canonical_ingestion",
) -> int:
    if not source.rss_url:
        return 0
    http = client or httpx.Client(
        timeout=httpx.Timeout(12.0, connect=5.0),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )
    close = client is None
    created = 0
    max_entries = max(1, int(os.getenv("MAX_RSS_ENTRIES_PER_SOURCE", "15")))
    try:
        if not is_action_permitted_for_rss(source, source.rss_url):
            return 0
        response = http.get(source.rss_url)
        response.raise_for_status()
        parsed = feedparser.parse(response.content)
        for entry in parsed.entries[:max_entries]:
            raw_url = str(entry.get("link") or "").strip()
            url = normalize_article_url(raw_url)
            title = str(entry.get("title") or "").strip()
            if not url or not title:
                continue
            if db.query(Article).filter(Article.url == url).one_or_none():
                continue
            summary = entry.get("summary") or entry.get("description") or ""
            text = _strip_html(str(summary)).strip()
            allow_rss_excerpt = _perm_check("store_rss_excerpt", source, url=url)
            allow_body = _perm_check("store_article_body", source, url=url)
            allow_translate = _perm_check("translate", source, url=url)
            if not allow_rss_excerpt:
                text = ""

            from packages.ranking_engine.feed_ranking_engine import is_minor_foreign_earthquake
            if is_minor_foreign_earthquake(title, text, sources=[source], state=source.region):
                continue

            if not text and url and allow_body:
                try:
                    art_resp = http.get(url, timeout=6.0)
                    if art_resp.status_code == 200:
                        from bs4 import BeautifulSoup
                        soup = BeautifulSoup(art_resp.content, "html.parser")
                        content_node = (
                            soup.find("div", id="PdfDiv")
                            or soup.find("div", class_="innner-page-main-about-us-content-right-part")
                            or soup.find("div", class_="ReleaseContent")
                            or soup.find("div", id="ReleaseContent")
                            or soup.find("article")
                        )
                        if content_node:
                            text = re.sub(r"\s+", " ", content_node.get_text(separator=" ", strip=True)).strip()[:2500]
                        elif soup.body:
                            text = re.sub(r"\s+", " ", soup.body.get_text(separator=" ", strip=True)).strip()[:2500]
                except Exception as exc:
                    logger.debug("Could not fetch fallback article text for %s: %s", url, exc)
            # Strict publication date extraction: NEVER replace missing publication time with update time
            raw_pub = entry.get("published") or entry.get("dc:date") or entry.get("date")
            published = parse_datetime(str(raw_pub) if raw_pub else None)
            if not published:
                parsed_pub_struct = entry.get("published_parsed")
                if parsed_pub_struct:
                    try:
                        import calendar
                        published = datetime.fromtimestamp(calendar.timegm(parsed_pub_struct), tz=timezone.utc)
                    except Exception:
                        published = None

            # Update date extraction: tracked separately and never conflated with publication time
            raw_upd = entry.get("updated")
            source_updated = parse_datetime(str(raw_upd) if raw_upd else None)
            if not source_updated:
                parsed_upd_struct = entry.get("updated_parsed")
                if parsed_upd_struct:
                    try:
                        import calendar
                        source_updated = datetime.fromtimestamp(calendar.timegm(parsed_upd_struct), tz=timezone.utc)
                    except Exception:
                        source_updated = None

            # Step 2 translation layer (only when source permissions permit translate)
            if allow_translate:
                raw_for_clustering, original_text, orig_lang, conf = process_and_translate_text(
                    title=title,
                    raw_text=text,
                    llm=llm,
                )
            else:
                raw_for_clustering, original_text, orig_lang, conf = text, text, "en", 1.0

            translated_text = raw_for_clustering if orig_lang != "en" else None

            if expected_lease_holder is not None and expected_lease_generation is not None:
                from worker.coordination import validate_lease_fencing, StaleLeaseError
                if not validate_lease_fencing(
                    db,
                    lease_name=lease_name,
                    holder_id=expected_lease_holder,
                    expected_generation=expected_lease_generation,
                ):
                    db.rollback()
                    raise StaleLeaseError(
                        f"Lease superseded for worker '{expected_lease_holder}' at gen {expected_lease_generation} before article insert"
                    )

            from worker.verify import extract_wire_attribution
            wire = extract_wire_attribution(f"{title} {text}")
            normalized_cat = canonicalize_article_category(source.category)

            try:
                with db.begin_nested():
                    db.add(
                        Article(
                            id=new_id(),
                            source_id=source.id,
                            url=url,
                            title=title[:1024],
                            raw_text=raw_for_clustering,
                            original_text=original_text if orig_lang != "en" else None,
                            translated_text=translated_text,
                            original_language=orig_lang,
                            translation_confidence=conf,
                            category=normalized_cat,
                            state=source.region,
                            district=source.district,
                            published_at=published,
                            wire_attribution=wire,
                        )
                    )
                    db.flush()
                created += 1
            except Exception as insert_exc:
                logger.debug("Duplicate or conflict during article insert for %s: %s", url, insert_exc)
                continue
        if expected_lease_holder is not None and expected_lease_generation is not None:
            from worker.coordination import validate_lease_fencing, StaleLeaseError
            if not validate_lease_fencing(
                db,
                lease_name=lease_name,
                holder_id=expected_lease_holder,
                expected_generation=expected_lease_generation,
            ):
                db.rollback()
                raise StaleLeaseError(
                    f"Lease superseded for worker '{expected_lease_holder}' at gen {expected_lease_generation} before article commit"
                )
        db.commit()
    finally:
        if close:
            http.close()
    return created


def ingest_newsdata(
    db: Session,
    api_key: str,
    source: Source,
    client: httpx.Client | None = None,
    llm: LLMClient | None = None,
) -> int:
    if not api_key:
        return 0
    http = client or httpx.Client(timeout=30.0, headers={"User-Agent": USER_AGENT})
    close = client is None
    created = 0
    try:
        params = {"apikey": api_key, "language": "en", "q": source.name}
        response = http.get(NEWSDATA_URL, params=params)
        response.raise_for_status()
        payload = response.json()
        for item in payload.get("results") or []:
            url = (item.get("link") or "").strip()
            title = (item.get("title") or "").strip()
            if not url or not title:
                continue
            if db.query(Article).filter(Article.url == url).one_or_none():
                continue
            text = str(item.get("description") or item.get("content") or "")

            raw_for_clustering, original_text, orig_lang, conf = process_and_translate_text(
                title=title,
                raw_text=text,
                llm=llm,
            )
            translated_text = raw_for_clustering if orig_lang != "en" else None

            from worker.verify import extract_wire_attribution
            wire = extract_wire_attribution(f"{title} {text}")

            db.add(
                Article(
                    id=new_id(),
                    source_id=source.id,
                    url=url,
                    title=title[:1024],
                    raw_text=raw_for_clustering,
                    original_text=original_text,
                    translated_text=translated_text,
                    original_language=orig_lang,
                    translation_confidence=conf,
                    category=source.category,
                    state=source.region,
                    district=source.district,
                    published_at=parse_datetime(item.get("pubDate")),
                    wire_attribution=wire,
                )
            )
            created += 1
        db.commit()
    finally:
        if close:
            http.close()
    return created


def ingest_gdelt(
    db: Session,
    source: Source,
    client: httpx.Client | None = None,
    llm: LLMClient | None = None,
) -> int:
    domain = ""
    if source.rss_url:
        domain = urlparse(source.rss_url).netloc.replace("feeds.", "")
    if not domain:
        return 0
    http = client or httpx.Client(timeout=30.0, headers={"User-Agent": USER_AGENT})
    close = client is None
    created = 0
    try:
        params = {
            "query": f"domain:{domain}",
            "mode": "ArtList",
            "maxrecords": "20",
            "format": "json",
        }
        response = http.get(GDELT_URL, params=params)
        if response.status_code != 200:
            return 0
        payload = response.json()
        for item in payload.get("articles") or []:
            url = (item.get("url") or "").strip()
            title = (item.get("title") or "").strip()
            if not url or not title:
                continue
            if db.query(Article).filter(Article.url == url).one_or_none():
                continue

            text = item.get("seendate") or ""
            raw_for_clustering, original_text, orig_lang, conf = process_and_translate_text(
                title=title,
                raw_text=text,
                llm=llm,
            )
            translated_text = raw_for_clustering if orig_lang != "en" else None

            from worker.verify import extract_wire_attribution
            wire = extract_wire_attribution(f"{title} {text}")

            db.add(
                Article(
                    id=new_id(),
                    source_id=source.id,
                    url=url,
                    title=title[:1024],
                    raw_text=raw_for_clustering,
                    original_text=original_text,
                    translated_text=translated_text,
                    original_language=orig_lang,
                    translation_confidence=conf,
                    category=source.category,
                    state=source.region,
                    district=source.district,
                    published_at=None,
                    wire_attribution=wire,
                )
            )
            created += 1
        db.commit()
    finally:
        if close:
            http.close()
    return created


def ingest_all_active(
    db: Session,
    newsdata_key: str = "",
    llm: LLMClient | None = None,
) -> tuple[int, int, list[str]]:
    """Ingests all active sources.
    Returns: (sources_polled, total_articles_created, list_of_errors)
    """
    total = 0
    polled = 0
    errors: list[str] = []
    # Hard guard: exclude dedicated API streams (newsdata_api) and dev-only sources (newsapi_dev_only)
    sources = (
        db.query(Source)
        .filter(
            Source.is_active.is_(True),
            Source.source_type.notin_(["newsdata_api", "newsapi_dev_only"]),
        )
        .all()
    )
    with httpx.Client(timeout=30.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        for source in sources:
            polled += 1
            try:
                total += ingest_rss_source(db, source, client=client, llm=llm)
            except Exception as exc:
                err_msg = f"Source '{source.name}' ({source.id}) ingest failed: {exc}"
                logger.error(err_msg)
                errors.append(err_msg)
    return polled, total, errors


def _resolve_scraped_publisher_and_tier(source_name: str, normalized_url: str) -> tuple[str, str]:
    """Identifies publisher name and assigns conservative trust tier without overclaiming."""
    from worker.verify import canonical_publisher_entity

    cleaned_name = (source_name or "").strip()
    try:
        host = (urlparse(normalized_url).hostname or "").lower()
    except Exception:
        host = ""
    if host.startswith("www."):
        host = host[4:]

    # Aggregator redirects cannot establish direct publisher trust
    if host == "news.google.com" or not cleaned_name or "unresolved" in cleaned_name.lower() or "unknown" in cleaned_name.lower():
        return (cleaned_name or host or "Unresolved Source"), "3"

    pub_entity = canonical_publisher_entity(cleaned_name, normalized_url)
    if pub_entity in ("unknown", "unresolved", "aggregator_unresolved"):
        return cleaned_name, "3"

    is_t1_dom = any(host == d or host.endswith("." + d) for d in TIER_1_SCRAPER_DOMAINS)
    is_t2_dom = any(host == d or host.endswith("." + d) for d in TIER_2_SCRAPER_DOMAINS)
    if is_t1_dom:
        return cleaned_name, "1"
    if is_t2_dom:
        return cleaned_name, "2"
    # Direct unrecognized publisher domain stays conservative (Tier 3) until curated in sources
    return cleaned_name, "3"


def _get_or_create_scraper_source(
    db: Session,
    *,
    publisher_name: str,
    category: str,
    state: str | None,
    trust_tier: str,
) -> Source:
    """Finds an existing scraper source for the publisher or creates a conservative source record."""
    existing = (
        db.query(Source)
        .filter(Source.name == publisher_name, Source.source_type == "scraper")
        .first()
    )
    if existing:
        return existing

    # Fallback check for curated source by name without mutating its authoritative tier/rss_url
    curated = db.query(Source).filter(Source.name == publisher_name).first()
    if curated:
        return curated

    src = Source(
        id=new_id(),
        name=publisher_name[:255],
        category=category[:32],
        region=state[:128] if state else None,
        trust_tier=trust_tier,
        source_type="scraper",
        verified_local_source=False,
        is_active=True,
    )
    db.add(src)
    db.flush()
    return src


def ingest_scraped_articles(
    db: Session,
    articles: list[dict[str, Any]],
    llm: LLMClient | None = None,
    default_category: str = "national",
) -> tuple[int, int]:
    """Canonical ingestion entry point for web-scraped articles.

    Preserves original content, source URL, publisher provenance, language detection,
    and authentic publication timestamps into raw `articles` rows (`cluster_id=None`).
    NEVER creates or publishes `Card` records directly.

    Returns: (created_count, skipped_count)
    """
    from worker.verify import extract_wire_attribution

    created = 0
    skipped = 0

    for item in articles:
        if not isinstance(item, dict):
            skipped += 1
            continue

        raw_url = item.get("canonical_url") or item.get("link") or item.get("url")
        valid_url, url = validate_source_url(str(raw_url or ""))
        title = str(item.get("title") or item.get("headline") or "").strip()
        if not valid_url or not url or not title:
            skipped += 1
            continue

        if db.query(Article).filter(Article.url == url).one_or_none():
            skipped += 1
            continue

        raw_source_name = str(item.get("source") or item.get("publisher") or item.get("source_name") or "").strip()
        publisher_name, trust_tier = _resolve_scraped_publisher_and_tier(raw_source_name, url)
        category = canonicalize_article_category(str(item.get("category") or default_category), default=default_category)
        raw_state = str(item.get("state") or "").strip() or None
        raw_district = str(item.get("district") or "").strip() or None

        source = _get_or_create_scraper_source(
            db,
            publisher_name=publisher_name,
            category=category,
            state=raw_state,
            trust_tier=trust_tier,
        )
        allow_body = _perm_check("store_article_body", source, url=url)
        allow_excerpt = _perm_check("store_rss_excerpt", source, url=url)
        allow_translate = _perm_check("translate", source, url=url)

        raw_body = str(item.get("content") or item.get("raw_text") or item.get("summary") or "").strip()
        excerpt_only = _strip_html(str(item.get("summary") or "")).strip()[:600]
        if allow_body:
            body_text = _strip_html(raw_body).strip() or excerpt_only
        elif allow_excerpt:
            body_text = excerpt_only or _strip_html(raw_body).strip()[:400]
        else:
            body_text = ""

        if allow_translate and body_text:
            raw_for_clustering, original_text, orig_lang, conf = process_and_translate_text(
                title=title,
                raw_text=body_text,
                llm=llm,
            )
        else:
            raw_for_clustering, original_text, orig_lang, conf = body_text, body_text, "en", 1.0
        translated_text = raw_for_clustering if orig_lang != "en" else None

        pub_dt = parse_datetime(str(item.get("published_date") or item.get("published_at") or "").strip() or None)
        extracted_dt = parse_datetime(str(item.get("fetched_at") or item.get("extracted_at") or "").strip() or None)
        wire = extract_wire_attribution(f"{title} {body_text}")

        try:
            with db.begin_nested():
                art_kwargs: dict[str, Any] = {
                    "id": new_id(),
                    "source_id": source.id,
                    "url": url[:2048],
                    "title": title[:1024],
                    "raw_text": raw_for_clustering,
                    "original_text": original_text,
                    "translated_text": translated_text,
                    "original_language": orig_lang,
                    "translation_confidence": conf,
                    "category": category[:32],
                    "state": raw_state[:128] if raw_state else None,
                    "district": raw_district[:128] if raw_district else None,
                    "published_at": pub_dt,
                    "wire_attribution": wire,
                    "cluster_id": None,
                }
                if extracted_dt is not None:
                    art_kwargs["ingested_at"] = extracted_dt
                db.add(Article(**art_kwargs))
                db.flush()
            created += 1
        except Exception as insert_exc:
            logger.debug("Skipped duplicate/conflicting scraped article %s: %s", url, insert_exc)
            skipped += 1

    if created > 0:
        db.commit()
    return created, skipped


def _strip_html(value: str) -> str:
    return re.sub(r"<[^>]+>", " ", value).replace("&nbsp;", " ").strip()
