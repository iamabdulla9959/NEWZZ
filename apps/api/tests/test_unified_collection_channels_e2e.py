from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, get_db
from app.main import app
from app.models import Article, Card, CardSource, CardTranslation, ReviewQueueItem, Source, StoryCluster, new_id


@pytest.fixture()
def db(tmp_path):
    """Isolated disposable SQLite database per channel E2E test with FastAPI get_db wiring."""
    db_file = tmp_path / "channel_e2e.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestSession()

    def override_get_db():
        s = TestSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield session
    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()
        engine.dispose()
from worker.currents import CurrentsClient, poll_currents_sources
from worker.ingest import ingest_rss_source, ingest_scraped_articles
from worker.main import run_canonical_pipeline
from worker.newsdata import NewsDataClient, poll_newsdata_sources
from worker.pipeline import cluster_unassigned_articles


client = TestClient(app)


class DeterministicFactLLM:
    """Deterministic LLM stub that builds valid structured summaries strictly from input source text."""

    def complete_text(self, system: str, user: str) -> str:
        if "translate" in system.lower():
            # Simple faithful deterministic translation used for ingest-time translation test
            return (
                "RBI keeps repo rate unchanged at 6.5 percent in Mumbai monetary policy review."
            )
        return json.dumps({"consistent": True, "issues": []})

    def complete_json(self, system: str, user: str) -> dict:
        if "fact-consistency judge" in system.lower():
            return {"consistent": True, "issues": []}

        # Extract category hint and first source title/text deterministically
        cat = "national"
        for line in user.splitlines():
            if line.startswith("Category hint:"):
                cat = line.split(":", 1)[1].strip().lower() or "national"
                break

        titles = [ln.split("TITLE:", 1)[1].strip() for ln in user.splitlines() if ln.startswith("TITLE:")]
        lead_title = titles[0] if titles else "Verified multi-source news report"
        snippet = lead_title[:120]
        return {
            "headline": lead_title[:90],
            "summary": f"{snippet}. Corroborated by independent newsrooms.",
            "summary_sections": {
                "what_happened": f"{snippet} was confirmed in official dispatches.",
                "who_involved": "National authorities and independent reporting bureaus.",
                "when_where": "Reported on the cited publication date.",
                "why": "Routine policy and civic reporting.",
                "important_details": "Verified figures and attribution match cited primary sources.",
                "what_next": "",
                "who_affected": "General public.",
                "impact": "",
                "why_it_matters": "Establishes transparent multi-source factual verification.",
                "unknown": "",
            },
            "category": cat,
            "priority_score": 8,
            "content_type": "NEWS",
            "key_facts": [lead_title[:100]],
            "conflicts": [],
        }


class StaticTransport(httpx.BaseTransport):
    def __init__(self, handler):
        self.handler = handler

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return self.handler(request)


def _assert_frontend_reads_canonical_feed(card_id: str, expected_headline: str, expected_sources: set[str], lang: str = "en"):
    # 1. Legacy feed.json endpoint must stay retired (410 Gone)
    legacy = client.get("/feed.json")
    assert legacy.status_code == 410

    # 2. Frontend HTML served from FastAPI uses /feed or /api/feed dynamically (never feed.json)
    html_resp = client.get("/")
    assert html_resp.status_code == 200
    assert "/feed?limit=25" in html_resp.text
    assert "hydrateLiveFeed" in html_resp.text
    assert "fetch('/feed.json')" not in html_resp.text
    assert 'fetch("feed.json")' not in html_resp.text

    # 3. Feed API returns the published card with full verification, importance, translation & direct sources
    feed_resp = client.get("/feed", params={"limit": 50, "lang": lang})
    assert feed_resp.status_code == 200
    items = {it["id"]: it for it in feed_resp.json()["items"]}
    assert card_id in items
    card_out = items[card_id]
    assert card_out["headline"] == expected_headline
    assert card_out["verified_status"] == "published"
    assert card_out["verification_type"] == "cross_verified"
    assert card_out["is_single_source"] is False
    assert card_out["corroboration_count"] == len(expected_sources)
    assert card_out["importance_score"] > 0
    assert card_out["final_feed_score"] > 0
    assert {s["name"] for s in card_out["sources"]} == expected_sources
    for src in card_out["sources"]:
        assert src["url_type"] == "direct"
        assert "utm_source" not in src["url"]
    return card_out


def test_channel_a_rss_to_frontend_e2e(db: Session):
    """Test A: RSS -> Worker -> Verification -> Database -> API -> Frontend."""
    s1 = Source(
        id=new_id(),
        name="The Hindu",
        category="Science",
        region=None,
        rss_url="https://mock.thehindu.example/rss.xml",
        trust_tier="1",
        source_type="rss",
        is_active=True,
    )
    s2 = Source(
        id=new_id(),
        name="BBC World",
        category="science",
        region=None,
        rss_url="https://mock.bbc.example/rss.xml",
        trust_tier="1",
        source_type="rss",
        is_active=True,
    )
    db.add_all([s1, s2])
    db.commit()

    rss_hindu = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>The Hindu</title>
    <item>
      <title>ISRO launches coastal oceanography satellite from Sriharikota</title>
      <link>https://www.thehindu.com/sci-tech/science/isro-coastal-sat?utm_source=rss</link>
      <description>ISRO launched the OceanSat-X satellite cleanly into orbit on Tuesday.</description>
      <pubDate>Mon, 07 Dec 2026 08:15:00 GMT</pubDate>
    </item></channel></rss>"""

    rss_bbc = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>BBC World</title>
    <item>
      <title>ISRO launches coastal oceanography satellite from Sriharikota spaceport</title>
      <link>https://www.bbc.co.uk/news/science-environment-isro-coastal-sat</link>
      <description>India's space agency placed the OceanSat-X coastal observation satellite into orbit.</description>
      <pubDate>Mon, 07 Dec 2026 09:00:00 GMT</pubDate>
    </item></channel></rss>"""

    def handler(req: httpx.Request) -> httpx.Response:
        if "thehindu" in str(req.url):
            return httpx.Response(200, content=rss_hindu.encode("utf-8"))
        return httpx.Response(200, content=rss_bbc.encode("utf-8"))

    llm = DeterministicFactLLM()
    with httpx.Client(transport=StaticTransport(handler)) as http_client:
        assert ingest_rss_source(db, s1, client=http_client, llm=llm) == 1
        # Duplicate RSS run must not create duplicate Article rows
        assert ingest_rss_source(db, s1, client=http_client, llm=llm) == 0
        assert ingest_rss_source(db, s2, client=http_client, llm=llm) == 1

    assert cluster_unassigned_articles(db) == 2
    produced = run_canonical_pipeline(db, llm)
    assert len(produced) == 1

    card = db.query(Card).filter(Card.id == produced[0]).one()
    assert card.verified_status == "published"
    assert card.created_by == "live_pipeline"
    assert card.published_at.replace(tzinfo=timezone.utc) == datetime(2026, 12, 7, 8, 15, tzinfo=timezone.utc)

    # Cached Hindi translation verification
    from app.translation_service import _content_hash
    db.add(
        CardTranslation(
            id=new_id(),
            card_id=card.id,
            target_language="hi",
            provider="bhashini",
            source_hash=_content_hash(card.headline, card.summary),
            translated_headline="इसरो ने श्रीहरिकोटा से तटीय उपग्रह लॉन्च किया",
            translated_summary="इसरो ने ओशनसैट-एक्स उपग्रह को कक्षा में स्थापित किया।",
            translated_why="तटीय निगरानी को मजबूती मिली।",
            validation_passed=True,
            validation_reasons=[],
            status="translated",
        )
    )
    db.commit()

    out = _assert_frontend_reads_canonical_feed(
        card.id,
        card.headline,
        {"The Hindu", "BBC World"},
        lang="hi",
    )
    assert out["translation_status"] == "translated"
    assert out["translated_headline"] == "इसरो ने श्रीहरिकोटा से तटीय उपग्रह लॉन्च किया"


def test_channel_b_currents_and_newsdata_to_frontend_e2e(db: Session):
    """Test B: Currents / NewsData -> Worker -> Verification -> Database -> API -> Frontend."""
    s_currents = Source(
        id=new_id(),
        name="Currents Business Desk",
        category="business",
        region="IN",
        trust_tier="2",
        source_type="currents_api",
        is_active=True,
    )
    s_newsdata = Source(
        id=new_id(),
        name="NewsData Business Wire",
        category="business",
        region="IN",
        trust_tier="1",
        source_type="newsdata_api",
        is_active=True,
    )
    db.add_all([s_currents, s_newsdata])
    db.commit()

    def currents_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "news": [
                    {
                        "title": "RBI holds benchmark repo rate steady at 6.5 percent in Mumbai policy review",
                        "url": "https://www.reuters.com/world/india/rbi-repo-rate-65?utm_campaign=feed",
                        "description": "The Reserve Bank of India kept the policy repo rate unchanged at 6.5 percent on Friday.",
                        "published": "2026-12-06 10:00:00 +0000",
                    }
                ],
            },
        )

    def newsdata_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "success",
                "results": [
                    {
                        "title": "RBI keeps repo rate steady at 6.5 percent after Mumbai policy meeting",
                        "link": "https://www.ndtv.com/business/rbi-repo-rate-mumbai-2026?utm_source=nd",
                        "description": "Governor confirmed the central bank held the benchmark rate at 6.5 percent.",
                        "pubDate": "2026-12-06 10:30:00",
                        "language": "en",
                    }
                ],
            },
        )

    llm = DeterministicFactLLM()
    with httpx.Client(transport=StaticTransport(currents_handler)) as ch:
        _, cur_created, _, cur_err = poll_currents_sources(
            db, api_key="test-currents", client=CurrentsClient(api_key="test-currents", http_client=ch), llm=llm
        )
    assert cur_err == []
    assert cur_created == 1

    with httpx.Client(transport=StaticTransport(newsdata_handler)) as nh:
        _, nd_created, _, nd_err = poll_newsdata_sources(
            db, api_key="test-newsdata", client=NewsDataClient(api_key="test-newsdata", http_client=nh), llm=llm
        )
        # Re-polling NewsData must deduplicate by URL
        _, nd_dup, _, _ = poll_newsdata_sources(
            db, api_key="test-newsdata", client=NewsDataClient(api_key="test-newsdata", http_client=nh), llm=llm
        )
    assert nd_err == []
    assert nd_created == 1
    assert nd_dup == 0

    assert cluster_unassigned_articles(db) == 2
    produced = run_canonical_pipeline(db, llm)
    assert len(produced) == 1

    card = db.query(Card).filter(Card.id == produced[0]).one()
    assert card.verified_status == "published"
    assert card.created_by == "live_pipeline"
    assert card.published_at.replace(tzinfo=timezone.utc) == datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)

    out = _assert_frontend_reads_canonical_feed(
        card.id,
        card.headline,
        {"Currents Business Desk", "NewsData Business Wire"},
    )
    assert out["translation_status"] == "original"


def test_channel_c_scraper_to_frontend_and_bypass_prevention_e2e(db: Session, tmp_path, monkeypatch):
    """Test C: Web Scraper -> Raw Article Storage -> Canonical Worker -> Verification -> Database -> API -> Frontend.

    Also proves:
    1) A single-source scraped article submitted through `process_news.sync_to_newsreels_monorepo`,
       `auto_news_crawler.sync_articles_to_newsreels_db`, or `sync_existing_data.run_sync`
       CANNOT bypass verification and become automatically published.
    2) Two genuinely independent direct scraper/worker articles DO verify cleanly through canonical pipeline.
    """
    from website_scraping import auto_news_crawler, process_news, sync_existing_data

    # Protect real static feed.json & apps/api/app/static/feed.json from any accidental test mutation
    repo_root = Path(__file__).resolve().parents[3]
    before_root_feed = (repo_root / "feed.json").read_text(encoding="utf-8")

    now_dt = datetime.now(timezone.utc)
    pub_iso = (now_dt - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    fetch_iso = (now_dt - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    pub2_iso = (now_dt - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Single-source scraped article submitted via scraper sync helpers MUST NOT become published Card
    single_scraped = {
        "scope": "India",
        "category": "Technology",
        "state": None,
        "source": "WION News",
        "title": "Bengaluru institute unveils indigenous quantum chip prototype",
        "link": "https://www.wionews.com/science/quantum-chip-bengaluru-1234?utm_source=web",
        "canonical_url": "https://www.wionews.com/science/quantum-chip-bengaluru-1234?utm_source=web",
        "summary": "Researchers demonstrated the indigenous quantum chip prototype during a technical showcase in Bengaluru.",
        "published_date": pub_iso,
        "fetched_at": fetch_iso,
    }

    # Ensure SessionLocal used inside scraper helpers binds to test DB
    monkeypatch.setattr("app.db.SessionLocal", lambda: db)
    # Prevent db.close() inside helper from detaching test fixture session
    monkeypatch.setattr(db, "close", lambda: None)

    synced = auto_news_crawler.sync_articles_to_newsreels_db([single_scraped])
    assert synced == 1
    assert (repo_root / "feed.json").read_text(encoding="utf-8") == before_root_feed

    # Must have created raw Article + scraper Source ONLY; zero Cards!
    assert db.query(Card).count() == 0
    art1 = db.query(Article).one()
    assert art1.url == "https://www.wionews.com/science/quantum-chip-bengaluru-1234"
    assert art1.source.source_type == "scraper"
    assert art1.source.name == "WION News"
    assert art1.published_at.replace(tzinfo=timezone.utc) == datetime.fromisoformat(pub_iso.replace("Z", "+00:00"))
    assert art1.cluster_id is None

    # process_news.sync_to_newsreels_monorepo and sync_existing_data.run_sync also must NOT publish single-source cards
    process_news.sync_to_newsreels_monorepo(
        {"headline": single_scraped["title"], "summary": single_scraped["summary"], "category": "Technology"},
        [single_scraped],
    )
    summary_file = tmp_path / "summarized_news.json"
    summary_file.write_text(
        json.dumps([{"headline": single_scraped["title"], "summary": single_scraped["summary"], "category": "Technology", "sources": [{"name": "WION News", "link": single_scraped["link"]}]}]),
        encoding="utf-8",
    )
    monkeypatch.setattr(sync_existing_data, "JSON_PATH", summary_file)
    sync_existing_data.run_sync()

    assert db.query(Card).count() == 0

    # Running canonical worker on single-source scraped article keeps cluster ineligible and produces 0 published cards
    llm = DeterministicFactLLM()
    assert cluster_unassigned_articles(db) == 1
    assert run_canonical_pipeline(db, llm) == []
    cluster = db.query(StoryCluster).one()
    assert cluster.eligible is False
    assert db.query(Card).count() == 0
    assert client.get("/feed").json()["items"] == []

    # 2. Now a second independent scraped publisher corroborates the same story (case-variant category "tech" vs "Technology")
    corroborating_scraped = {
        "scope": "India",
        "category": "Tech",
        "state": None,
        "source": "The Hindu",
        "title": "Indigenous quantum chip prototype unveiled in Bengaluru laboratory",
        "link": "https://www.thehindu.com/sci-tech/technology/quantum-chip-bengaluru-1234",
        "summary": "Scientists showcased the quantum chip prototype in Bengaluru during technical trials.",
        "published_date": pub2_iso,
        "fetched_at": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    created2, skipped2 = ingest_scraped_articles(db, [corroborating_scraped, single_scraped], llm=llm)
    assert created2 == 1
    assert skipped2 == 1  # single_scraped duplicate URL rejected

    assert cluster_unassigned_articles(db) == 1
    produced = run_canonical_pipeline(db, llm)
    assert len(produced) == 1

    card = db.query(Card).filter(Card.id == produced[0]).one()
    assert card.verified_status == "published"
    assert card.created_by == "live_pipeline"
    assert card.published_at.replace(tzinfo=timezone.utc) == datetime.fromisoformat(pub_iso.replace("Z", "+00:00"))

    _assert_frontend_reads_canonical_feed(
        card.id,
        card.headline,
        {"WION News", "The Hindu"},
    )


def test_canonical_editorial_review_holds_sensitive_multi_source_scraped_story(db: Session):
    """Even multi-source scraped news must enter pending_review if it triggers editorial sensitivity or judge rejection."""
    art_pair = [
        {
            "source": "BBC News",
            "title": "Explosion at industrial plant sparks safety probe",
            "link": "https://www.bbc.co.uk/news/world-explosion-probe-1",
            "summary": "Investigators opened a probe after an industrial plant explosion on Wednesday.",
            "category": "World",
            "published_date": "2026-12-08T11:00:00Z",
        },
        {
            "source": "Reuters",
            "title": "Industrial plant explosion prompts safety investigation",
            "link": "https://www.reuters.com/world/industrial-plant-explosion-probe-1",
            "summary": "Officials inspect the industrial facility following Wednesday's explosion.",
            "category": "International",
            "published_date": "2026-12-08T11:30:00Z",
        },
    ]
    created, _ = ingest_scraped_articles(db, art_pair)
    assert created == 2
    assert cluster_unassigned_articles(db) == 2
    produced = run_canonical_pipeline(db, DeterministicFactLLM())
    assert len(produced) == 1

    card = db.query(Card).filter(Card.id == produced[0]).one()
    assert card.verified_status == "pending_review"
    rq = db.query(ReviewQueueItem).filter(ReviewQueueItem.card_id == card.id).one()
    assert "sensitivity_keyword" in rq.reasons
    assert client.get("/feed").json()["items"] == []
