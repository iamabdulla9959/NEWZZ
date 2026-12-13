from datetime import datetime, timezone
from html import escape
from pathlib import Path
import sys

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.db import get_db
from app.models import Card, EditorialHistory, ReviewQueueItem, Source, SourceHealth, new_id
_worker_root = Path(__file__).resolve().parents[4] / "apps" / "worker"
if str(_worker_root) not in sys.path:
    sys.path.insert(0, str(_worker_root))
from worker.verify import SourceRef, is_publish_eligible
from pydantic import BaseModel, Field

router = APIRouter(prefix="/admin")


def require_admin(
    x_admin_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    key: str | None = Query(default=None),
) -> str:
    import secrets
    admin_key = (settings.admin_api_key or "").strip()
    is_prod = (settings.app_env or "").lower() == "production"
    if is_prod and (not admin_key or admin_key == "change-me-local-only"):
        raise HTTPException(status_code=403, detail="Admin access disabled: secure admin key not configured")
    if not admin_key:
        raise HTTPException(status_code=403, detail="Admin access disabled: secure admin key not configured")
    token = None
    if authorization:
        parts = authorization.split()
        token = parts[1].strip() if len(parts) == 2 and parts[0].lower() == "bearer" else authorization.strip()
    elif x_admin_key:
        token = x_admin_key.strip()
    elif key and not is_prod:
        token = key.strip()
    if not token:
        raise HTTPException(status_code=401, detail="Admin credentials required")
    if not secrets.compare_digest(token, admin_key):
        raise HTTPException(status_code=403, detail="Invalid admin credentials")
    return token


class EditorialEventIn(BaseModel):
    article_id: str = Field(min_length=1, max_length=36)
    event_type: str = Field(min_length=3, max_length=48)
    previous_value: dict | None = None
    new_value: dict | None = None
    reason: str = Field(min_length=5, max_length=2000)
    supporting_evidence: list[str] = Field(default_factory=list, max_length=10)


@router.get("/source-health")
def get_source_health(db: Session = Depends(get_db), _: str = Depends(require_admin)) -> dict:
    rows = db.query(Source, SourceHealth).outerjoin(SourceHealth, Source.id == SourceHealth.source_id).all()
    items = []
    for source, health in rows:
        host = (source.rss_url or "").lower().split("/", 3)[2] if "://" in (source.rss_url or "") else ""
        aggregator = "google" in host or "news.google" in host
        items.append({
            "source_id": source.id, "publisher": source.name, "url": source.rss_url,
            "region": source.region, "district": source.district, "country": source.country_code,
            "language": source.language_code, "category": source.category,
            "direct_or_aggregator": "aggregator" if aggregator else ("direct" if source.rss_url else "no_feed"),
            "independence_group": source.independence_group,
            "active": source.is_active,
            "classification": health.classification if health else ("disabled" if not source.is_active else "unverified"),
            "last_attempt_at": health.last_attempt_at.isoformat() if health and health.last_attempt_at else None,
            "last_success_at": health.last_success_at.isoformat() if health and health.last_success_at else None,
            "last_article_received_at": health.last_article_received_at.isoformat() if health and health.last_article_received_at else None,
            "http_status": health.http_status if health else None,
            "parse_error": health.parse_error if health else None,
            "consecutive_failures": health.consecutive_failures if health else 0,
            "average_duration_ms": health.average_duration_ms if health else None,
            "valid_entries": health.valid_entries if health else 0,
            "current_entries": health.current_entries if health else 0,
        })
    return {"total": len(items), "items": items}


@router.post("/cards/{card_id}/history", status_code=201)
def append_editorial_history(
    card_id: str,
    payload: EditorialEventIn,
    db: Session = Depends(get_db),
    _: str = Depends(require_admin),
) -> dict:
    if db.query(Card.id).filter(Card.id == card_id).first() is None:
        raise HTTPException(status_code=404, detail="card not found")
    event = EditorialHistory(
        id=new_id(), card_id=card_id, article_id=payload.article_id,
        event_type=payload.event_type, previous_value=payload.previous_value,
        new_value=payload.new_value, actor="admin_api_key", reason=payload.reason,
        supporting_evidence=payload.supporting_evidence,
    )
    db.add(event)
    db.commit()
    return {"id": event.id, "card_id": card_id, "article_id": event.article_id, "event_type": event.event_type}


def _card_has_publishable_evidence(card: Card) -> bool:
    if card.verification_type == "flagged_conflict":
        return False
    refs = [SourceRef(
        source_id=str(source.source_id or ""),
        trust_tier=source.trust_tier,
        name=source.name or "",
        url=source.url or "",
    ) for source in (card.sources or [])]
    return is_publish_eligible(refs, scope=card.category or "")


@router.get("/review", response_class=HTMLResponse)
def review_page(
    db: Session = Depends(get_db),
    admin_key: str = Depends(require_admin),
) -> str:
    items = (
        db.query(ReviewQueueItem)
        .options(selectinload(ReviewQueueItem.card).selectinload(Card.sources))
        .filter(ReviewQueueItem.status == "pending")
        .order_by(ReviewQueueItem.created_at.desc())
        .all()
    )
    rows = []
    for item in items:
        card = item.card
        reasons = escape(", ".join(str(r) for r in (item.reasons or [])))
        sources = "".join(
            f"<li><a href='{escape(s.url, quote=True)}'>{escape(s.name)}</a></li>"
            for s in card.sources
        )
        rows.append(
            f"""
            <article style="border:1px solid #333;padding:16px;margin:12px 0;background:#111;color:#eee">
              <h2>{escape(card.headline)}</h2>
              <p><strong>Reasons:</strong> {reasons}</p>
              <p>{escape(card.summary)}</p>
              <ul>{sources}</ul>
              <pre style="white-space:pre-wrap;background:#000;padding:8px">{escape(item.source_excerpts)}</pre>
              <form method="post" action="/admin/review/{escape(item.id, quote=True)}/approve?key={escape(admin_key, quote=True)}">
                <button type="submit">Approve</button>
              </form>
              <form method="post" action="/admin/review/{escape(item.id, quote=True)}/reject?key={escape(admin_key, quote=True)}">
                <button type="submit">Reject</button>
              </form>
            </article>
            """
        )
    body = "".join(rows) or "<p>Queue empty.</p>"
    return f"""<!doctype html>
    <html><head><title>News Reels review</title></head>
    <body style="font-family:sans-serif;background:#0b0f14;color:#eee;padding:24px">
      <h1>Review queue</h1>
      {body}
    </body></html>
    """


@router.post("/review/{item_id}/approve")
def approve(
    item_id: str,
    db: Session = Depends(get_db),
    _: None = Depends(require_admin),
) -> dict[str, str]:
    item = db.query(ReviewQueueItem).filter(ReviewQueueItem.id == item_id).one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="item not found")
    if not _card_has_publishable_evidence(item.card):
        raise HTTPException(
            status_code=409,
            detail="Cannot publish: two independent, resolved publisher sources are required and conflicts must be cleared.",
        )
    item.status = "approved"
    item.resolved_at = datetime.now(timezone.utc)
    item.card.verified_status = "published"
    item.card.newzz_published_at = datetime.now(timezone.utc)
    # Preserve original source published_at date; do not overwrite with now()
    db.commit()
    try:
        from app.routers.feed import invalidate_feed_cache
        invalidate_feed_cache()
    except Exception:
        pass
    return {"status": "published", "card_id": item.card_id}


@router.post("/review/{item_id}/reject")
def reject(
    item_id: str,
    db: Session = Depends(get_db),
    _: None = Depends(require_admin),
) -> dict[str, str]:
    item = db.query(ReviewQueueItem).filter(ReviewQueueItem.id == item_id).one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="item not found")
    item.status = "rejected"
    item.resolved_at = datetime.now(timezone.utc)
    item.card.verified_status = "rejected"
    item.card.published_at = None
    db.commit()
    return {"status": "rejected", "card_id": item.card_id}


@router.get("/source-permissions")
def get_source_permissions(
    _: None = Depends(require_admin),
) -> dict:
    """Returns the auditable 7-action publisher permission register and expiry states."""
    from worker.source_permissions import list_source_permission_register

    entries = list_source_permission_register()
    return {"total": len(entries), "entries": entries}


def build_freshness_report(db: Session) -> dict:
    """Compute measurable worker, source-cadence, category, and regional freshness telemetry."""
    from datetime import timedelta
    from app.models import WorkerRun
    from app.routers.feed import get_feed_cache_version

    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(hours=72)

    latest_run = db.query(WorkerRun).order_by(WorkerRun.timestamp.desc()).first()
    worker_info = {
        "last_run_timestamp": latest_run.timestamp.isoformat() if latest_run and latest_run.timestamp else None,
        "articles_ingested": latest_run.articles_ingested if latest_run else 0,
        "sources_polled": latest_run.sources_polled if latest_run else 0,
        "errors": (latest_run.errors or []) if latest_run else [],
    }

    health_counts = {"healthy": 0, "degraded": 0, "temporarily_unavailable": 0, "unverified": 0, "disabled": 0}
    for source, health in db.query(Source, SourceHealth).outerjoin(SourceHealth, Source.id == SourceHealth.source_id).all():
        cls = health.classification if health else ("disabled" if not source.is_active else "unverified")
        health_counts[cls] = health_counts.get(cls, 0) + 1

    published_cards = db.query(Card).filter(Card.verified_status == "published").all()
    categories: dict[str, dict] = {}
    regions: dict[str, dict] = {}
    total_stale = 0

    for card in published_cards:
        pub_at = card.published_at
        if pub_at and pub_at.tzinfo is None:
            pub_at = pub_at.replace(tzinfo=timezone.utc)
        is_stale = bool(pub_at and pub_at < stale_cutoff)
        if is_stale:
            total_stale += 1

        cat = (card.category or "general").strip().lower()
        c_entry = categories.setdefault(cat, {"published_count": 0, "stale_count": 0, "latest_published_at": None})
        c_entry["published_count"] += 1
        if is_stale:
            c_entry["stale_count"] += 1
        if pub_at and (c_entry["latest_published_at"] is None or pub_at > c_entry["latest_published_at"]):
            c_entry["latest_published_at"] = pub_at

        reg = (card.state or "national").strip().lower()
        r_entry = regions.setdefault(reg, {"published_count": 0, "latest_published_at": None})
        r_entry["published_count"] += 1
        if pub_at and (r_entry["latest_published_at"] is None or pub_at > r_entry["latest_published_at"]):
            r_entry["latest_published_at"] = pub_at

    for entry in categories.values():
        if entry["latest_published_at"]:
            entry["latest_published_at"] = entry["latest_published_at"].isoformat()
    for entry in regions.values():
        if entry["latest_published_at"]:
            entry["latest_published_at"] = entry["latest_published_at"].isoformat()

    pending_review = db.query(ReviewQueueItem).filter(ReviewQueueItem.status == "pending").count()

    return {
        "generated_at": now.isoformat(),
        "feed_cache_version": get_feed_cache_version(),
        "worker": worker_info,
        "sources": health_counts,
        "published_total": len(published_cards),
        "stale_total": total_stale,
        "pending_review_count": pending_review,
        "categories": categories,
        "regions": regions,
    }


@router.get("/freshness")
def get_admin_freshness(
    db: Session = Depends(get_db),
    _: None = Depends(require_admin),
) -> dict:
    return build_freshness_report(db)
