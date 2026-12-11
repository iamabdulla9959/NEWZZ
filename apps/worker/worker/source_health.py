from __future__ import annotations

from datetime import datetime, timedelta, timezone
from time import perf_counter
from urllib.parse import urlparse

import feedparser
import httpx
from sqlalchemy.orm import Session

from app.models import Source, SourceHealth


def classify_source_health(*, active: bool, has_feed: bool, failures: int, valid_entries: int, current_entries: int) -> str:
    if not active:
        return "disabled"
    if not has_feed:
        return "unverified"
    if failures >= 3:
        return "temporarily_unavailable"
    if current_entries > 0:
        return "healthy"
    if valid_entries > 0 or failures > 0:
        return "degraded"
    return "unverified"


def poll_source_health(db: Session, *, client: httpx.Client | None = None) -> dict[str, int]:
    """Poll RSS metadata without article extraction or LLM work; record current valid feed evidence."""
    now = datetime.now(timezone.utc)
    threshold = now - timedelta(days=7)
    owned_client = client is None
    http = client or httpx.Client(timeout=12, follow_redirects=True, headers={"User-Agent": "NEWZZ-SourceHealth/1.0"})
    summary = {"checked": 0, "healthy": 0, "degraded": 0, "temporarily_unavailable": 0, "unverified": 0, "disabled": 0}
    try:
        sources = db.query(Source).all()
        for source in sources:
            summary["checked"] += 1
            prior = db.get(SourceHealth, source.id)
            old_failures = prior.consecutive_failures if prior else 0
            old_average = prior.average_duration_ms if prior else None
            start = perf_counter()
            status = None
            parse_error = None
            valid = current = 0
            latest_entry = None
            if source.is_active and source.rss_url:
                try:
                    parsed_url = urlparse(source.rss_url)
                    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                        raise ValueError("invalid_feed_url")
                    response = http.get(source.rss_url)
                    status = response.status_code
                    response.raise_for_status()
                    parsed = feedparser.parse(response.content)
                    if parsed.bozo:
                        parse_error = "feed_parse_error"
                    for entry in parsed.entries:
                        if str(entry.get("title") or "").strip() and str(entry.get("link") or "").strip():
                            valid += 1
                            stamp = entry.get("published_parsed") or entry.get("updated_parsed")
                            if stamp:
                                from calendar import timegm
                                dt = datetime.fromtimestamp(timegm(stamp), tz=timezone.utc)
                                latest_entry = max(latest_entry, dt) if latest_entry else dt
                                if dt >= threshold:
                                    current += 1
                except Exception as exc:
                    parse_error = "feed_request_failed" if not isinstance(exc, ValueError) else str(exc)
            failed = bool(parse_error or (source.is_active and source.rss_url and status is None))
            consecutive = old_failures + 1 if failed else 0
            classification = classify_source_health(
                active=source.is_active, has_feed=bool(source.rss_url), failures=consecutive,
                valid_entries=valid, current_entries=current if not failed else 0,
            )
            duration = (perf_counter() - start) * 1000
            avg = duration if old_average is None else old_average * 0.8 + duration * 0.2
            health = prior or SourceHealth(source_id=source.id)
            health.last_attempt_at = now
            if status is not None and status < 400 and parse_error is None:
                health.last_success_at = now
            if current:
                health.last_article_received_at = now
            health.http_status = status
            health.parse_error = parse_error
            health.consecutive_failures = consecutive
            health.average_duration_ms = round(avg, 2)
            health.valid_entries = valid
            health.current_entries = current
            health.classification = classification
            health.checked_at = now
            db.add(health)
            summary[classification] += 1
            db.commit()
    finally:
        if owned_client:
            http.close()
    return summary
