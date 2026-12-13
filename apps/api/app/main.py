import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

logger = logging.getLogger("newzz.api")

# Ensure repository root is on sys.path for packages.* imports
_repo_root = Path(__file__).resolve().parents[3]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))

from dotenv import load_dotenv
load_dotenv(_repo_root / ".env")

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.config import settings, validate_production_configuration
from app.db import engine, get_db
from app.models import Base, IngestionRequest
from app.coordination import atomic_create_ingestion_request_if_allowed
from sqlalchemy.orm import Session
from app.models import Base
from app.routers.admin import router as admin_router
from app.routers.feed import router as feed_router
from app.routers.location import router as location_router
from app.routers.translate import router as translate_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Production schema is authoritatively managed by Alembic migrations (start.sh).
    # Skip create_all() in production to eliminate redundant startup DDL network latency.
    is_prod = (settings.app_env or "").lower() == "production"
    if is_prod:
        validate_production_configuration(
            database_url=settings.database_url,
            admin_api_key=settings.admin_api_key,
            cors_origins=settings.cors_origins,
        )
    else:
        try:
            Base.metadata.create_all(bind=engine)
        except Exception as exc:
            logger.warning("Table initialization notice: %s", exc)
    
    # API startup performs no polling, LLM work, or scheduler setup. The worker
    # runs independently through apps/worker/worker/main.py.
    yield


app = FastAPI(title="NEWZZ API", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def limit_translation_batch_body(request, call_next):
    """Cap batch request bodies even when callers add ignored JSON properties."""
    if request.method != "POST" or request.url.path != "/translate/batch":
        return await call_next(request)
    body = await request.body()
    if len(body) > 16 * 1024:
        return JSONResponse(status_code=413, content={"detail": "Translation request is too large"})

    sent = False
    async def replay_body():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    request._receive = replay_body
    return await call_next(request)

_cors_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(feed_router)
app.include_router(admin_router)
app.include_router(location_router)
app.include_router(translate_router)



def require_ingestion_auth(
    authorization: str | None = Header(default=None),
    x_admin_key: str | None = Header(default=None),
) -> str:
    """Verifies administrative credentials with fail-closed security and constant-time comparison."""
    import secrets
    admin_key = (settings.admin_api_key or "").strip()
    internal_key = (getattr(settings, "internal_ingestion_key", "") or "").strip()
    is_prod = (settings.app_env or "").lower() == "production"

    if is_prod and (not admin_key or admin_key == "change-me-local-only"):
        logger.error("Administrative crawl trigger blocked: admin_api_key unconfigured or default in production")
        raise HTTPException(
            status_code=403,
            detail="Administrative trigger disabled: secure admin key not configured",
        )

    if not admin_key and not internal_key:
        raise HTTPException(
            status_code=403,
            detail="Administrative trigger disabled: secure admin key not configured",
        )

    token = None
    if authorization:
        parts = authorization.split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1].strip()
        else:
            token = authorization.strip()
    elif x_admin_key:
        token = x_admin_key.strip()

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Administrative credentials required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    is_admin_valid = bool(admin_key and secrets.compare_digest(token, admin_key))
    is_internal_valid = bool(internal_key and secrets.compare_digest(token, internal_key))

    if not (is_admin_valid or is_internal_valid):
        raise HTTPException(
            status_code=403,
            detail="Invalid administrative credentials",
        )

    return token


@app.api_route("/crawl/trigger", methods=["POST", "GET"])
def trigger_crawl(
    auth_token: str = Depends(require_ingestion_auth),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    cooldown = getattr(settings, "crawl_cooldown_seconds", 10)
    req, reason, remaining = atomic_create_ingestion_request_if_allowed(
        db, cooldown_seconds=cooldown, trigger_origin="manual_api"
    )
    if not req:
        if reason == "concurrency_busy":
            raise HTTPException(
                status_code=409,
                detail="Ingestion job is already running",
            )
        if reason == "rate_limited":
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded: trigger cooling down ({remaining}s remaining)",
            )
        raise HTTPException(
            status_code=409,
            detail="Ingestion job is already running",
        )

    return {
        "status": "pending",
        "request_id": req.id,
        "message": "Ingestion request queued for worker execution",
    }


@app.get("/crawl/status/{request_id}")
def get_crawl_status(
    request_id: str,
    auth_token: str = Depends(require_ingestion_auth),
    db: Session = Depends(get_db),
) -> dict:
    req = db.query(IngestionRequest).filter(IngestionRequest.id == request_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Ingestion request not found")
    return {
        "request_id": req.id,
        "status": req.status,
        "trigger_origin": req.trigger_origin,
        "worker_id": req.worker_id,
        "created_at": req.created_at.isoformat() if req.created_at else None,
        "started_at": req.started_at.isoformat() if req.started_at else None,
        "completed_at": req.completed_at.isoformat() if req.completed_at else None,
        "error_message": req.error_message,
        "result_summary": req.result_summary,
    }

@app.post("/feed/refresh")
def refresh_live_feed(
    db: Session = Depends(get_db),
    auth_token: str = Depends(require_ingestion_auth),
) -> dict:
    """Queue authenticated refresh work for the independent ingestion worker."""
    req, reason, remaining = atomic_create_ingestion_request_if_allowed(
        db, cooldown_seconds=settings.crawl_cooldown_seconds, trigger_origin="manual_api"
    )
    if req is None:
        if reason == "rate_limited":
            raise HTTPException(status_code=429, detail=f"Rate limit exceeded: trigger cooling down ({remaining}s remaining)")
        raise HTTPException(status_code=409, detail="Ingestion job is already running")
    return {
        "status": "pending",
        "request_id": req.id,
        "message": "Refresh queued for worker execution",
    }


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe: confirms API process is running and responsive."""
    return {"status": "ok"}


@app.get("/feed.json", include_in_schema=False)
def retired_static_feed() -> dict[str, str]:
    """Prevent clients from consuming a stale precomputed JSON snapshot."""
    raise HTTPException(status_code=410, detail="Static feed retired; use /feed")


@app.get("/ready")
def ready() -> dict:
    """Readiness probe: verifies database connectivity and schema migration status."""
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        alembic_config = Config(str(_repo_root / "apps" / "api" / "alembic.ini"))
        expected_version = ScriptDirectory.from_config(alembic_config).get_current_head()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            res = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
            if not res or not res[0]:
                raise HTTPException(status_code=503, detail="Database schema uninitialized: missing alembic_version")
            migration_ver = res[0]
            if migration_ver != expected_version:
                raise HTTPException(
                    status_code=503,
                    detail=f"Database schema requires migration to {expected_version}",
                )
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Database readiness check failed: {type(exc).__name__}")
        raise HTTPException(status_code=503, detail="Database unavailable")

    provider = "locationiq" if settings.locationiq_api_key else "nominatim"
    return {
        "status": "ok",
        "database": "ok",
        "migration_version": migration_ver,
        "expected_migration_version": expected_version,
        "geocoder_provider": provider,
    }


# ---------------------------------------------------------------------------
# Ingestion Health Endpoint & Uptime Monitoring
# ---------------------------------------------------------------------------
# How to wire to UptimeRobot free tier once deployed:
# 1. Sign up for a free account at https://uptimerobot.com
# 2. Add New Monitor -> Monitor Type: "HTTP(s)"
# 3. Friendly Name: "NEWZZ Ingestion Worker"
# 4. URL (or IP): "https://<your-api-domain>/health/ingestion"
# 5. Monitoring Interval: 5 minutes (or 15 minutes on free tier)
# 6. Advanced Settings -> Keyword: Alert when keyword does NOT exist -> "status": "ok"
#    (or set HTTP status alert if health/ingestion returns 503 on worker stalls > 30m)
# 7. Add Alert Contact to receive email/webhook notifications when ingestion stops.
# ---------------------------------------------------------------------------
@app.get("/health/ingestion")
def health_ingestion() -> dict:
    from app.db import SessionLocal
    from app.models import WorkerRun
    from datetime import datetime, timezone

    try:
        db = SessionLocal()
    except Exception as exc:
        logger.error("Ingestion health database connection failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Database unavailable")

    try:
        latest = db.query(WorkerRun).order_by(WorkerRun.timestamp.desc()).first()
        if not latest:
            return {
                "status": "warning",
                "message": "No worker runs recorded yet",
                "last_run_timestamp": None,
                "sources_polled": 0,
                "articles_ingested": 0,
                "errors": [],
            }

        now = datetime.now(timezone.utc)
        diff_seconds = 0.0
        if latest.timestamp:
            ts = latest.timestamp if latest.timestamp.tzinfo else latest.timestamp.replace(tzinfo=timezone.utc)
            diff_seconds = (now - ts).total_seconds()

        stale_threshold = getattr(settings, "ingest_interval_seconds", 900) * 3

        if diff_seconds > stale_threshold:
            status = "stale"
        elif latest.errors and len(latest.errors) > 0:
            if latest.articles_ingested == 0:
                status = "failed"
            else:
                status = "degraded"
        else:
            status = "ok"

        return {
            "status": status,
            "provider": getattr(latest, "provider", "rss_pipeline"),
            "last_run_timestamp": latest.timestamp.isoformat() if latest.timestamp else None,
            "seconds_since_last_run": round(diff_seconds, 1),
            "sources_polled": latest.sources_polled,
            "articles_ingested": latest.articles_ingested,
            "credits_used": getattr(latest, "credits_used", 0),
            "errors": latest.errors or [],
            "duration_seconds": latest.duration_seconds,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database query error: {exc}")
    finally:
        db.close()


@app.get("/health/coverage")
def health_coverage(db: Session = Depends(get_db)) -> dict:
    """Public category, regional, and source freshness coverage telemetry."""
    from app.routers.admin import build_freshness_report
    return build_freshness_report(db)


_static_dir = Path(__file__).resolve().parent / "static"
if _static_dir.exists():
    app.mount("/", StaticFiles(directory=str(_static_dir), html=True), name="static")

