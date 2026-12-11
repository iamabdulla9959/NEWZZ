from datetime import datetime, timezone

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import Source, SourceHealth
from worker.source_health import classify_source_health, poll_source_health


def test_source_health_classifications_require_current_valid_entries():
    assert classify_source_health(active=False, has_feed=True, failures=0, valid_entries=10, current_entries=10) == "disabled"
    assert classify_source_health(active=True, has_feed=False, failures=0, valid_entries=0, current_entries=0) == "unverified"
    assert classify_source_health(active=True, has_feed=True, failures=0, valid_entries=10, current_entries=1) == "healthy"
    assert classify_source_health(active=True, has_feed=True, failures=0, valid_entries=10, current_entries=0) == "degraded"
    assert classify_source_health(active=True, has_feed=True, failures=3, valid_entries=0, current_entries=0) == "temporarily_unavailable"


def test_source_health_poll_records_current_feed_evidence(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'health.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        source = Source(id="source-1", name="Verified fixture publisher", category="national", rss_url="https://publisher.test/rss", is_active=True)
        db.add(source)
        db.commit()
        published = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
        body = f"<rss version='2.0'><channel><title>Test</title><item><title>Current story</title><link>https://publisher.test/story/1</link><pubDate>{published}</pubDate></item></channel></rss>".encode()
        client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=body)))
        result = poll_source_health(db, client=client)
        health = db.get(SourceHealth, "source-1")
        assert result["healthy"] == 1
        assert health.classification == "healthy"
        assert health.http_status == 200
        assert health.valid_entries == 1
        assert health.current_entries == 1
        assert health.last_success_at is not None
        client.close()
