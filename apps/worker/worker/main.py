from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path

if sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

# Ensure apps/worker, apps/api, and repo root are on sys.path before any project imports
_worker_root = Path(__file__).resolve().parents[1]
_api_root = Path(__file__).resolve().parents[2] / "api"
_repo_root = Path(__file__).resolve().parents[3]
for p in [str(_worker_root), str(_api_root), str(_repo_root)]:
    if p not in sys.path:
        sys.path.insert(0, p)

from apscheduler.schedulers.blocking import BlockingScheduler
from dotenv import load_dotenv

from worker import paths  # noqa: F401

from app.db import SessionLocal
from app.models import Article, Card, CardSource, CardTranslation, EditorialHistory, FilteredOutAudit, IngestionRequest, ReviewQueueItem, Source, StoryCluster, WorkerRun, new_id
from packages.ranking_engine.feed_ranking_engine import is_minor_foreign_earthquake
from worker.llm import MultiProviderClient
from worker.newsdata import NEWSDATA_POLL_INTERVAL_MINUTES, poll_newsdata_sources
from worker.currents import CURRENTS_POLL_INTERVAL_MINUTES, poll_currents_sources
from worker.pipeline import cluster_unassigned_articles, evaluate_cluster, process_eligible_clusters
from worker.scoring import recalculate_recent_cards_decay
import httpx
from worker.ingest import ingest_rss_source, ingest_scraped_articles, USER_AGENT
from worker.coordination import (
    acquire_lease,
    acquire_lease_with_generation,
    renew_lease,
    release_lease,
    is_lease_valid,
    validate_lease_fencing,
    atomic_claim_request_with_lease,
    claim_pending_request,
    finish_request,
    recover_abandoned_requests,
    heartbeat_lease,
    heartbeat_request,
    IngestionHeartbeat,
    StaleLeaseError,
)

WORKER_ID = f"worker-{os.getpid()}-{int(time.time())}"

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".env"))

# Separate tuneable scheduling intervals
NEWSDATA_INGEST_INTERVAL_MINUTES: int = int(
    os.getenv("NEWSDATA_INGEST_INTERVAL_MINUTES", str(NEWSDATA_POLL_INTERVAL_MINUTES))
)  # 60-90 mins default
RECENCY_DECAY_INTERVAL_MINUTES: int = int(os.getenv("RECENCY_DECAY_INTERVAL_MINUTES", "60"))  # 1-2 hours default
CURRENTS_INGEST_INTERVAL_MINUTES: int = int(
    os.getenv("CURRENTS_INGEST_INTERVAL_MINUTES", str(CURRENTS_POLL_INTERVAL_MINUTES))
)
RSS_INGEST_INTERVAL_MINUTES: int = int(os.getenv("RSS_INGEST_INTERVAL_MINUTES", "15"))
RSS_INGEST_INTERVAL_SECONDS: int | None = (
    int(os.getenv("RSS_INGEST_INTERVAL_SECONDS"))
    if os.getenv("RSS_INGEST_INTERVAL_SECONDS")
    else None
)

# Hard architectural guard:
# Production worker scheduled jobs MUST NEVER invoke or schedule dev-only source clients (such as NewsAPI).
# NewsAPI.org terms forbid commercial / production use on its free tier.
# Dev-only sources (source_type="newsapi_dev_only") are strictly excluded from all production scheduler jobs.
PROD_EXCLUDED_SOURCE_TYPES: tuple[str, ...] = ("newsapi_dev_only",)


def _get_llm_client() -> MultiProviderClient | None:
    has_llm_key = any([
        os.getenv("LLM_API_KEY"),
        os.getenv("GEMINI_API_KEY"),
        os.getenv("GROQ_API_KEY"),
        os.getenv("OPENROUTER_API_KEY"),
        os.getenv("OLLAMA_MODEL"),
    ])
    return MultiProviderClient() if has_llm_key else None


def run_rss_once(
    llm: MultiProviderClient | None = None,
    http_client: httpx.Client | None = None,
    require_lease: bool = False,
    worker_id: str | None = None,
    lease_generation: int | None = None,
) -> None:
    """Runs canonical RSS ingestion across active sources into articles and clusters."""
    start_time = time.time()
    w_id = worker_id or WORKER_ID
    db = SessionLocal()
    current_gen = lease_generation
    if require_lease:
        acquired, gen = acquire_lease_with_generation(
            db, lease_name="canonical_ingestion", holder_id=w_id, ttl_seconds=900
        )
        if not acquired:
            print(f"[{w_id}] Skipped RSS run: execution lease held by another process", flush=True)
            db.close()
            return
        current_gen = gen

    polled = 0
    created = 0
    errors: list[str] = []
    active_llm = llm if llm is not None else _get_llm_client()

    try:
        sources = db.query(Source).filter(Source.is_active == True, Source.rss_url.isnot(None)).all()
        if not sources:
            try:
                from scripts.ingest_live import ensure_sources
                sources = ensure_sources(db)
            except ImportError:
                try:
                    from worker.scripts.ingest_live import ensure_sources
                    sources = ensure_sources(db)
                except ImportError:
                    sources = []

        owns_client = http_client is None
        client = http_client or httpx.Client(
            timeout=httpx.Timeout(12.0, connect=5.0),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )
        print(f"[RSS] Polling {len(sources)} active RSS sources...", flush=True)
        try:
            for idx_src, src in enumerate(sources, start=1):
                polled += 1
                if current_gen is not None and idx_src % 8 == 0:
                    renew_lease(
                        db,
                        lease_name="canonical_ingestion",
                        holder_id=w_id,
                        ttl_seconds=900,
                        expected_generation=current_gen,
                    )
                try:
                    new_arts = ingest_rss_source(
                        db,
                        src,
                        client=client,
                        llm=active_llm,
                        expected_lease_holder=w_id if (require_lease or current_gen is not None) else None,
                        expected_lease_generation=current_gen,
                    )
                    created += new_arts
                except Exception as src_exc:
                    err = f"RSS poll failed for {src.name}: {src_exc}"
                    errors.append(err)
        finally:
            if owns_client:
                client.close()

        if current_gen is not None:
            if not validate_lease_fencing(db, lease_name="canonical_ingestion", holder_id=w_id, expected_generation=current_gen):
                db.rollback()
                raise StaleLeaseError(f"Lease superseded for worker '{w_id}' at gen {current_gen} before clustering")

        clustered = cluster_unassigned_articles(db)
        published_or_queued = run_canonical_pipeline(
            db,
            active_llm,
            expected_lease_holder=w_id if require_lease else None,
            expected_lease_generation=current_gen if require_lease else None,
        )
        recalculated = 0
        try:
            recalculated = recalculate_recent_cards_decay(db, max_age_hours=72)
        except Exception as decay_exc:
            print(f"[RSS] Non-fatal decay recalculation warning: {decay_exc}", flush=True)

        warmed = 0
        if not os.getenv("PYTEST_CURRENT_TEST") and os.getenv("ENABLE_WORKER_PRETRANSLATE", "1") == "1":
            try:
                warmed = _prewarm_top_official_translations(db, max_translations=6)
            except Exception as tx_exc:
                print(f"[RSS] Non-fatal translation prewarm warning: {tx_exc}", flush=True)

        print(
            f"[RSS] sources_polled={polled} ingest_new={created} clustered={clustered} "
            f"cards={len(published_or_queued)} rescored={recalculated} pretranslated={warmed} errors={len(errors)}"
        )
    except StaleLeaseError as stale_exc:
        err_msg = f"RSS worker stale lease: {stale_exc}"
        print(err_msg, flush=True)
        errors.append(err_msg)
        raise
    except Exception as exc:
        err_msg = f"RSS worker run exception: {exc}"
        print(err_msg, flush=True)
        errors.append(err_msg)
    finally:
        if require_lease:
            release_lease(db, lease_name="canonical_ingestion", holder_id=w_id, expected_generation=current_gen)
        duration = time.time() - start_time
        try:
            is_stale = any("stale" in str(e).lower() or "superseded" in str(e).lower() for e in errors)
            run_row = WorkerRun(
                id=new_id(),
                provider="rss_pipeline",
                sources_polled=polled,
                articles_ingested=0 if is_stale else created,
                credits_used=0,
                errors=errors if errors else None,
                duration_seconds=round(duration, 3),
            )
            db.add(run_row)
            db.commit()
        except Exception as exc:
            print(f"Failed to record RSS WorkerRun: {exc}")
        finally:
            db.close()


def run_newsdata_once(llm: MultiProviderClient | None = None) -> None:
    """Runs NewsData.io ingestion on slower 60-90 minute cadence with credit tracking."""
    api_key = os.getenv("NEWSDATA_API_KEY", "").strip()
    if not api_key:
        print("[NewsData] NEWSDATA_API_KEY not configured; skipping NewsData poll.")
        return

    start_time = time.time()
    db = SessionLocal()
    polled = 0
    created = 0
    credits_used = 0
    errors: list[str] = []
    active_llm = llm if llm is not None else _get_llm_client()

    try:
        polled, created, credits_used, nd_errors = poll_newsdata_sources(
            db, api_key=api_key, llm=active_llm
        )
        errors.extend(nd_errors)

        # Articles flow into the EXACT same clustering and verification pipeline
        clustered = cluster_unassigned_articles(db)
        published_or_queued = run_canonical_pipeline(db, active_llm)

        print(
            f"[NewsData] sources_polled={polled} ingest_new={created} credits_used={credits_used} clustered={clustered} cards={len(published_or_queued)} errors={len(errors)}"
        )
    except Exception as exc:
        err_msg = f"NewsData worker run exception: {exc}"
        print(err_msg)
        errors.append(err_msg)
    finally:
        duration = time.time() - start_time
        try:
            run_row = WorkerRun(
                id=new_id(),
                provider="newsdata_api",
                sources_polled=polled,
                articles_ingested=created,
                credits_used=credits_used,
                errors=errors if errors else None,
                duration_seconds=round(duration, 3),
            )
            db.add(run_row)
            db.commit()
        except Exception as exc:
            print(f"Failed to record NewsData WorkerRun: {exc}")
        finally:
            db.close()


def run_currents_once(llm: MultiProviderClient | None = None) -> None:
    """Runs Currents ingestion and the shared verification pipeline."""
    start_time = time.time()
    db = SessionLocal()
    polled = created = requests_used = 0
    errors: list[str] = []
    active_llm = llm if llm is not None else _get_llm_client()
    try:
        polled, created, requests_used, errors = poll_currents_sources(
            db, api_key=os.getenv("CURRENTS_API_KEY", "").strip(), llm=active_llm
        )
        clustered = cluster_unassigned_articles(db)
        run_canonical_pipeline(db, active_llm)
        print(
            f"[Currents] sources_polled={polled} ingest_new={created} requests={requests_used} "
            f"clustered={clustered} errors={len(errors)}"
        )
    except Exception as exc:
        errors.append(f"Currents worker run exception: {exc}")
        print(errors[-1])
    finally:
        try:
            db.add(
                WorkerRun(
                    id=new_id(),
                    provider="currents_api",
                    sources_polled=polled,
                    articles_ingested=created,
                    credits_used=requests_used,
                    errors=errors or None,
                    duration_seconds=round(time.time() - start_time, 3),
                )
            )
            db.commit()
        finally:
            db.close()


def run_recency_decay_once() -> int:
    """Recalculates recency decay for published cards from the last 48 hours and enforces DB volume budget."""
    start_time = time.time()
    db = SessionLocal()
    updated = 0
    errors: list[str] = []
    try:
        updated = recalculate_recent_cards_decay(db, max_age_hours=48)
        if not os.getenv("PYTEST_CURRENT_TEST"):
            prune_stats = prune_stale_backlog_and_clean_feed(db)
            print(f"[RecencyDecay] updated={updated} cards prune={prune_stats}", flush=True)
        else:
            print(f"[RecencyDecay] updated={updated} cards", flush=True)
        return updated
    except Exception as exc:
        err_msg = f"Recency decay error: {exc}"
        print(f"[RecencyDecay] {err_msg}", flush=True)
        errors.append(err_msg)
        return 0
    finally:
        duration = time.time() - start_time
        try:
            run_row = WorkerRun(
                id=new_id(),
                provider="recency_decay",
                sources_polled=0,
                articles_ingested=updated,
                credits_used=0,
                errors=errors if errors else None,
                duration_seconds=round(duration, 3),
            )
            db.add(run_row)
            db.commit()
        except Exception as exc:
            print(f"Failed to record RecencyDecay WorkerRun: {exc}")
        finally:
            db.close()


def process_pending_requests(
    worker_id: str | None = None,
    llm: MultiProviderClient | None = None,
) -> int:
    """Discovers, claims, and executes any pending manual IngestionRequests."""
    w_id = worker_id or WORKER_ID
    db = SessionLocal()
    processed = 0
    try:
        # Recover any crashed/abandoned running requests before claiming
        recover_abandoned_requests(db, max_age_seconds=300, max_retries=3)

        # Atomically claim request and acquire execution lease
        req, gen = atomic_claim_request_with_lease(db, worker_id=w_id, ttl_seconds=300)
        if not req:
            return 0

        print(f"[{w_id}] Processing manual IngestionRequest {req.id} (lease gen {gen})...", flush=True)
        with IngestionHeartbeat(
            session_factory=SessionLocal,
            lease_name="canonical_ingestion",
            holder_id=w_id,
            generation=gen,
            request_id=req.id,
            interval_seconds=5.0,
            ttl_seconds=300,
        ) as hb:
            try:
                active_llm = llm if llm is not None else _get_llm_client()
                run_rss_once(llm=active_llm, require_lease=False, worker_id=w_id, lease_generation=gen)
                finish_request(
                    db,
                    request_id=req.id,
                    worker_id=w_id,
                    status="succeeded",
                    result_summary={"message": "Canonical ingestion completed successfully"},
                    expected_generation=gen,
                )
                processed += 1
            except StaleLeaseError as stale_exc:
                print(f"[{w_id}] Execution aborted due to stale lease: {stale_exc}", flush=True)
            except Exception as exc:
                finish_request(
                    db,
                    request_id=req.id,
                    worker_id=w_id,
                    status="failed",
                    error_message=str(exc),
                    expected_generation=gen,
                )
            finally:
                release_lease(db, lease_name="canonical_ingestion", holder_id=w_id, expected_generation=gen)
    finally:
        db.close()
    return processed


def run_scheduled_rss():
    run_rss_once(require_lease=True)


def run_source_health_once() -> None:
    """Measure source reachability and current valid RSS entries separately from ingestion."""
    db = SessionLocal()
    holder = f"{WORKER_ID}-source-health"
    acquired, generation = acquire_lease_with_generation(
        db, lease_name="source_health_monitor", holder_id=holder, ttl_seconds=1800
    )
    if not acquired:
        db.close()
        return
    started = time.monotonic()
    result = {"checked": 0}
    errors = []
    try:
        from worker.source_health import poll_source_health
        result = poll_source_health(db)
        print(f"[SourceHealth] {result}", flush=True)
    except Exception as exc:
        errors.append(f"source_health_failed:{type(exc).__name__}")
        print(f"[SourceHealth] monitor failed: {type(exc).__name__}", flush=True)
        db.rollback()
    finally:
        try:
            db.add(WorkerRun(
                id=new_id(), provider="source_health", sources_polled=result.get("checked", 0),
                articles_ingested=0, errors=errors or None,
                duration_seconds=round(time.monotonic() - started, 3),
            ))
            db.commit()
        except Exception as exc:
            print(f"[SourceHealth] run status record failed: {type(exc).__name__}", flush=True)
            db.rollback()
        release_lease(db, lease_name="source_health_monitor", holder_id=holder, expected_generation=generation)
        db.close()


def run_canonical_pipeline(
    db,
    llm: MultiProviderClient | None,
    *,
    expected_lease_holder: str | None = None,
    expected_lease_generation: int | None = None,
) -> list[str]:
    """Evaluates all story clusters and processes eligible ones through the single editorial pipeline."""
    for cluster in db.query(StoryCluster).all():
        evaluate_cluster(db, cluster)

    if not llm:
        return []
    return process_eligible_clusters(
        db,
        llm,
        expected_lease_holder=expected_lease_holder,
        expected_lease_generation=expected_lease_generation,
    )


def run_scraper_once(
    llm: MultiProviderClient | None = None,
    articles: list[dict] | None = None,
    news_json_path: str | Path | None = None,
) -> dict[str, int]:
    """Ingests web-scraped articles into canonical Article storage and runs the shared verification pipeline."""
    import json

    start_time = time.time()
    db = SessionLocal()
    active_llm = llm if llm is not None else _get_llm_client()
    payload_articles = list(articles) if articles is not None else []
    errors: list[str] = []
    created = 0
    skipped = 0
    clustered = 0
    cards: list[str] = []

    if articles is None:
        target_path = Path(news_json_path) if news_json_path else (_repo_root / "website_scraping" / "news.json")
        if target_path.exists():
            try:
                content = target_path.read_text(encoding="utf-8").strip()
                if content.startswith("["):
                    payload_articles = json.loads(content)
                elif content:
                    for line in content.splitlines():
                        if line.strip():
                            payload_articles.append(json.loads(line.strip()))
            except Exception as exc:
                errors.append(f"Failed loading scraper JSON: {type(exc).__name__}")

    try:
        if payload_articles:
            created, skipped = ingest_scraped_articles(db, payload_articles, llm=active_llm)
        clustered = cluster_unassigned_articles(db)
        cards = run_canonical_pipeline(db, active_llm)
        print(
            f"[Scraper] submitted={len(payload_articles)} ingest_new={created} skipped={skipped} "
            f"clustered={clustered} cards={len(cards)} errors={len(errors)}"
        )
        return {
            "submitted": len(payload_articles),
            "created": created,
            "skipped": skipped,
            "clustered": clustered,
            "cards": len(cards),
        }
    except Exception as exc:
        errors.append(f"Scraper worker run exception: {exc}")
        raise
    finally:
        try:
            db.add(
                WorkerRun(
                    id=new_id(),
                    provider="scraper_pipeline",
                    sources_polled=len(payload_articles),
                    articles_ingested=created,
                    credits_used=0,
                    errors=errors or None,
                    duration_seconds=round(time.time() - start_time, 3),
                )
            )
            db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()


def run_once() -> None:
    """Runs RSS, optionally licensed Currents/NewsData, optional scraper ingest, recency decay, and pending manual requests."""
    llm = _get_llm_client()
    process_pending_requests(llm=llm)
    run_rss_once(llm=llm)
    if os.getenv("ALLOW_CURRENTS_PUBLIC") == "1":
        run_currents_once(llm=llm)
    if os.getenv("ALLOW_NEWSDATA_PUBLIC") == "1":
        run_newsdata_once(llm=llm)
    if os.getenv("ENABLE_SCRAPER_JSON_INGEST") == "1":
        run_scraper_once(llm=llm, news_json_path=os.getenv("SCRAPER_NEWS_JSON_PATH"))
    run_recency_decay_once()


def prune_stale_backlog_and_clean_feed(db) -> dict[str, int]:
    """Enforces <485MB PostgreSQL volume safety by pruning old telemetry, orphaned articles, and backlog clusters."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import text as _sa_text

    now = datetime.now(timezone.utc)
    rejected_quakes = 0
    published = db.query(Card).filter(Card.verified_status == "published").all()
    for card in published:
        if is_minor_foreign_earthquake(card.headline, card.summary or "", sources=card.sources, state=card.state):
            card.verified_status = "rejected"
            rejected_quakes += 1

    cutoff_48h = now - timedelta(hours=48)
    stale_clusters = (
        db.query(StoryCluster)
        .filter(StoryCluster.eligible.is_(True), StoryCluster.created_at < cutoff_48h)
        .all()
    )
    archived_clusters = 0
    for cl in stale_clusters:
        has_published = (
            db.query(Card.id)
            .filter(Card.cluster_id == cl.id, Card.verified_status == "published")
            .first()
            is not None
        )
        if has_published:
            continue
        has_queued_or_error = (
            db.query(Card.id).filter(Card.cluster_id == cl.id).first() is not None
            or db.query(ReviewQueueItem.id).filter(ReviewQueueItem.cluster_id == cl.id).first() is not None
        )
        if has_queued_or_error:
            cl.eligible = False
            archived_clusters += 1

    # Prune old WorkerRun telemetry (>24h), old IngestionRequests (>48h), FilteredOutAudit bloat, and non-published stale backlog rows
    cutoff_24h = now - timedelta(hours=24)
    deleted_runs = db.query(WorkerRun).filter(WorkerRun.timestamp < cutoff_24h).delete(synchronize_session=False)
    deleted_reqs = (
        db.query(IngestionRequest)
        .filter(IngestionRequest.created_at < cutoff_48h, IngestionRequest.status.in_(["succeeded", "failed"]))
        .delete(synchronize_session=False)
    )
    deleted_filtered = db.query(FilteredOutAudit).filter(FilteredOutAudit.created_at < cutoff_24h).delete(synchronize_session=False)
    excess_filtered_ids = [
        r[0]
        for r in db.query(FilteredOutAudit.id)
        .order_by(FilteredOutAudit.created_at.desc())
        .offset(200)
        .all()
    ]
    if excess_filtered_ids:
        deleted_filtered += (
            db.query(FilteredOutAudit)
            .filter(FilteredOutAudit.id.in_(excess_filtered_ids))
            .delete(synchronize_session=False)
        )

    # Cap total published cards at ~250 most recent to keep small PostgreSQL volumes well below 485MB
    published_ids_ordered = [
        r[0]
        for r in db.query(Card.id)
        .filter(Card.verified_status == "published")
        .order_by(Card.published_at.desc().nullslast(), Card.created_at.desc())
        .all()
    ]
    pruned_cards = 0
    excess_ids = published_ids_ordered[250:]
    if excess_ids:
        db.query(ReviewQueueItem).filter(ReviewQueueItem.card_id.in_(excess_ids)).delete(synchronize_session=False)
        db.query(CardSource).filter(CardSource.card_id.in_(excess_ids)).delete(synchronize_session=False)
        db.query(CardTranslation).filter(CardTranslation.card_id.in_(excess_ids)).delete(synchronize_session=False)
        db.query(EditorialHistory).filter(EditorialHistory.card_id.in_(excess_ids)).delete(synchronize_session=False)
        pruned_cards = db.query(Card).filter(Card.id.in_(excess_ids)).delete(synchronize_session=False)

    # Clean old rejected/queued cards older than 48h
    old_bad_cards = [
        r[0]
        for r in db.query(Card.id)
        .filter(Card.verified_status != "published", Card.created_at < cutoff_48h)
        .all()
    ]
    if old_bad_cards:
        db.query(ReviewQueueItem).filter(ReviewQueueItem.card_id.in_(old_bad_cards)).delete(synchronize_session=False)
        db.query(CardSource).filter(CardSource.card_id.in_(old_bad_cards)).delete(synchronize_session=False)
        db.query(CardTranslation).filter(CardTranslation.card_id.in_(old_bad_cards)).delete(synchronize_session=False)
        db.query(EditorialHistory).filter(EditorialHistory.card_id.in_(old_bad_cards)).delete(synchronize_session=False)
        pruned_cards += db.query(Card).filter(Card.id.in_(old_bad_cards)).delete(synchronize_session=False)

    # Delete unreferenced stale articles >48h & dedup redundant original_text to save PostgreSQL volume
    published_cids = {
        row[0] for row in db.query(Card.cluster_id).filter(Card.verified_status == "published").all() if row[0]
    }
    linked_article_ids = {
        row[0] for row in db.query(CardSource.article_id).filter(CardSource.article_id.isnot(None)).all() if row[0]
    }
    pruned_articles = 0
    stale_articles = db.query(Article).filter(Article.ingested_at < cutoff_48h).all()
    for art in stale_articles:
        if art.cluster_id not in published_cids and art.id not in linked_article_ids:
            db.delete(art)
            pruned_articles += 1
        elif art.original_text and (art.original_language == "en" or art.original_text == art.raw_text):
            art.original_text = None

    db.query(Article).filter(
        Article.original_language == "en",
        Article.original_text.isnot(None),
    ).update({Article.original_text: None}, synchronize_session=False)

    db.commit()

    # Check PostgreSQL database size in MB if on Postgres
    pg_mb = 0
    try:
        bind = db.get_bind()
        if bind is not None and "postgres" in str(bind.dialect.name).lower():
            bytes_used = db.execute(_sa_text("SELECT pg_database_size(current_database())")).scalar() or 0
            pg_mb = round(int(bytes_used) / (1024 * 1024), 1)
    except Exception:
        pass

    return {
        "rejected_quakes": rejected_quakes,
        "archived_clusters": archived_clusters,
        "deleted_runs": deleted_runs,
        "deleted_reqs": deleted_reqs,
        "deleted_filtered": deleted_filtered,
        "pruned_articles": pruned_articles,
        "pruned_cards": pruned_cards,
        "pg_mb": pg_mb,
    }


def _configure_small_volume_postgres() -> None:
    """Caps PostgreSQL WAL growth cleanly on 500 MB Railway volumes."""
    from sqlalchemy import text as _sa_text
    from app.db import engine

    try:
        if "postgres" not in str(engine.dialect.name).lower():
            return
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(_sa_text("ALTER SYSTEM SET max_wal_size = '48MB'"))
            conn.execute(_sa_text("ALTER SYSTEM SET min_wal_size = '16MB'"))
            conn.execute(_sa_text("ALTER SYSTEM SET checkpoint_timeout = '60s'"))
            conn.execute(_sa_text("ALTER SYSTEM SET wal_compression = 'pglz'"))
            conn.execute(_sa_text("SELECT pg_reload_conf()"))
            conn.execute(_sa_text("CHECKPOINT"))
        print("[StartupPG] Configured tight WAL limits (max_wal_size=48MB, checkpoint_timeout=60s)", flush=True)
    except Exception as exc:
        print(f"[StartupPG] Non-fatal WAL config notice: {exc}", flush=True)


def _prewarm_top_official_translations(db, max_translations: int = 6) -> int:
    """Warms top official cards into major Indic languages so language switches render immediately."""
    from app.translation_service import get_provider_diagnostics, translate_card_record

    if get_provider_diagnostics().get("active_provider") == "none":
        return 0
    official_cards = (
        db.query(Card)
        .filter(Card.verified_status == "published", Card.verification_type == "official_source")
        .order_by(Card.published_at.desc().nullslast(), Card.created_at.desc())
        .limit(5)
        .all()
    )
    if not official_cards:
        return 0
    target_langs = ("hi", "te", "ta", "kn", "mr", "bn", "ur")
    warmed = 0
    for card in official_cards:
        for lang in target_langs:
            existing = (
                db.query(CardTranslation.id)
                .filter(
                    CardTranslation.card_id == card.id,
                    CardTranslation.target_language == lang,
                    CardTranslation.validation_passed.is_(True),
                )
                .first()
            )
            if existing is not None:
                continue
            res = translate_card_record(db, card, lang, include_content=False)
            if res.get("status") == "translated":
                warmed += 1
            if warmed >= max_translations:
                return warmed
    return warmed


def main() -> None:
    if os.getenv("RUN_ONCE") == "1":
        run_once()
        return

    def _graceful_sigterm(*_args):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _graceful_sigterm)

    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)

    # Recover any crashed/abandoned requests and clean stale backlog at startup
    if not os.getenv("PYTEST_CURRENT_TEST"):
        _configure_small_volume_postgres()
    startup_db = SessionLocal()
    try:
        recover_abandoned_requests(startup_db, max_age_seconds=300, max_retries=3)
        if not os.getenv("PYTEST_CURRENT_TEST"):
            summary = prune_stale_backlog_and_clean_feed(startup_db)
            print(f"[StartupCleanup] {summary}", flush=True)
    finally:
        startup_db.close()

    scheduler = BlockingScheduler(timezone="UTC", job_defaults={"misfire_grace_time": 60})
    scheduler.add_job(
        process_pending_requests,
        "interval",
        seconds=10,
        next_run_time=now,
        id="manual_requests_poll",
        max_instances=1,
    )
    if RSS_INGEST_INTERVAL_SECONDS:
        scheduler.add_job(
            run_scheduled_rss,
            "interval",
            seconds=RSS_INGEST_INTERVAL_SECONDS,
            next_run_time=now + timedelta(seconds=1),
            id="rss_ingest",
            max_instances=1,
        )
    else:
        scheduler.add_job(
            run_scheduled_rss,
            "interval",
            minutes=RSS_INGEST_INTERVAL_MINUTES,
            next_run_time=now + timedelta(seconds=2),
            id="rss_ingest",
            max_instances=1,
        )
    if os.getenv("ALLOW_CURRENTS_PUBLIC") == "1":
        scheduler.add_job(
            run_currents_once,
            "interval",
            minutes=CURRENTS_INGEST_INTERVAL_MINUTES,
            next_run_time=now + timedelta(minutes=2),
            id="currents_ingest",
            max_instances=1,
        )
    if os.getenv("ALLOW_NEWSDATA_PUBLIC") == "1":
        scheduler.add_job(
            run_newsdata_once,
            "interval",
            minutes=NEWSDATA_INGEST_INTERVAL_MINUTES,
            next_run_time=now + timedelta(minutes=5),
            id="newsdata_ingest",
            max_instances=1,
        )
    scheduler.add_job(
        run_recency_decay_once,
        "interval",
        minutes=RECENCY_DECAY_INTERVAL_MINUTES,
        next_run_time=now + timedelta(minutes=15),
        id="recency_decay",
        max_instances=1,
    )
    scheduler.add_job(
        run_source_health_once,
        "interval",
        minutes=int(os.getenv("SOURCE_HEALTH_INTERVAL_MINUTES", "30")),
        next_run_time=now + timedelta(minutes=3),
        id="source_health_monitor",
        max_instances=1,
    )
    rss_display = (
        f"{RSS_INGEST_INTERVAL_SECONDS}s"
        if RSS_INGEST_INTERVAL_SECONDS
        else f"{RSS_INGEST_INTERVAL_MINUTES}m"
    )
    print(
        f"Worker [{WORKER_ID}] started with schedules: "
        f"ManualRequestsPoll every 10s, "
        f"RSS every {rss_display}, "
        f"Currents every {CURRENTS_INGEST_INTERVAL_MINUTES}m, "
        f"NewsData every {NEWSDATA_INGEST_INTERVAL_MINUTES}m, "
        f"RecencyDecay every {RECENCY_DECAY_INTERVAL_MINUTES}m, "
        f"SourceHealth every {os.getenv('SOURCE_HEALTH_INTERVAL_MINUTES', '30')}m",
        flush=True,
    )
    try:
        scheduler.start()
    except KeyboardInterrupt:
        scheduler.shutdown()


if __name__ == "__main__":
    main()
