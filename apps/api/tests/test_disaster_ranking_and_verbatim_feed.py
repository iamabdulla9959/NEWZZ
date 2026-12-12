from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.main import app
from app.models import Article, Card, CardSource, Source, StoryCluster, new_id
from worker.ingest import parse_datetime
from worker.pipeline import cluster_unassigned_articles, evaluate_cluster, process_eligible_clusters


@pytest.fixture()
def db(tmp_path):
    db_file = tmp_path / "disaster_verbatim.db"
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


client = TestClient(app)


class _SpyNoLLM:
    def __init__(self):
        self.summarize_calls = []

    def complete_json(self, system: str, user: str) -> dict:
        self.summarize_calls.append(user)
        return {}


def test_minor_foreign_quake_excluded_and_routine_disasters_placed_last(db):
    usgs = Source(id=new_id(), name="USGS Significant Earthquakes", category="international", trust_tier="1", is_active=True)
    pib = Source(id=new_id(), name="PIB India", category="national", trust_tier="1", is_active=True)
    imd = Source(id=new_id(), name="IMD", category="national", trust_tier="1", is_active=True)
    db.add_all([usgs, pib, imd])
    db.flush()

    now = datetime.now(timezone.utc)

    def _add_card(src, headline, summary, cat, state=None):
        cl = StoryCluster(id=new_id(), title_hint=headline, eligible=True)
        db.add(cl)
        db.flush()
        c = Card(
            id=new_id(),
            cluster_id=cl.id,
            headline=headline,
            summary=summary,
            category=cat,
            state=state,
            verified_status="published",
            verification_type="official_source",
            published_at=now,
            created_by="live_pipeline",
        )
        db.add(c)
        db.flush()
        url_map = {
            "USGS": "https://earthquake.usgs.gov/earthquakes/eventpage/1",
            "PIB": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=1",
            "IMD": "https://mausam.imd.gov.in/imd_latest/contents/cyclone.php",
        }
        key = "USGS" if "USGS" in src.name else ("IMD" if "IMD" in src.name else "PIB")
        db.add(CardSource(id=new_id(), card_id=c.id, source_id=src.id, name=src.name, url=url_map[key], trust_tier="1"))
        return c

    c_minor = _add_card(
        usgs,
        "Magnitude 3.9 Earthquake Strikes Commerce, California",
        "A magnitude 3.9 earthquake occurred near Commerce, California. The USGS PAGER assessment was green.",
        "international",
    )
    c_major_foreign = _add_card(
        usgs,
        "Magnitude 6.7 earthquake strikes Peru",
        "A magnitude 6.7 earthquake occurred near Carhuamayo, Peru. The USGS PAGER assessment was green.",
        "international",
    )
    c_national = _add_card(
        pib,
        "RBI announces new digital trade liquidity framework",
        "Reserve Bank of India announced an updated liquidity corridor for domestic exporters and banks.",
        "business",
        state="IN",
    )
    c_indian_emergency = _add_card(
        imd,
        "Red Alert Cyclone Warning Issued Along Odisha Coast; Evacuations Ordered",
        "Severe cyclone red alert in Odisha with mandatory evacuation orders across coastal districts.",
        "national",
        state="Odisha",
    )
    db.commit()

    resp = client.get("/feed", params={"limit": 20})
    assert resp.status_code == 200
    ids = [it["id"] for it in resp.json()["items"]]

    assert c_minor.id not in ids
    assert c_indian_emergency.id in ids
    assert c_national.id in ids
    assert c_major_foreign.id in ids
    # National/business and Indian emergency MUST precede foreign disaster bulletin
    assert ids.index(c_national.id) < ids.index(c_major_foreign.id)
    assert ids.index(c_indian_emergency.id) < ids.index(c_major_foreign.id)


def test_corroborated_verbatim_rss_publishes_without_llm(monkeypatch, db):
    monkeypatch.setenv("ENFORCE_SOURCE_PERMISSIONS", "1")
    hindu = Source(id=new_id(), name="The Hindu", category="tech", trust_tier="1", source_type="rss", rss_url="https://www.thehindu.com/rss", is_active=True)
    bbc = Source(id=new_id(), name="BBC News", category="tech", trust_tier="1", source_type="rss", rss_url="https://feeds.bbci.co.uk/news/technology/rss.xml", is_active=True)
    db.add_all([hindu, bbc])
    db.flush()

    now = datetime.now(timezone.utc)
    a1 = Article(
        id=new_id(),
        source_id=hindu.id,
        url="https://www.thehindu.com/sci-tech/technology/india-semiconductor-fab-launch/1.ece",
        title="India commissions first commercial semiconductor fabrication facility in Gujarat",
        raw_text="India commissioned its commercial chip fab facility in Gujarat with multiple domestic electronics partners.",
        category="tech",
        published_at=now,
    )
    a2 = Article(
        id=new_id(),
        source_id=bbc.id,
        url="https://www.bbc.com/news/technology-india-semiconductor-fab-launch",
        title="India launches commercial semiconductor fabrication plant in Gujarat",
        raw_text="Indian electronics officials opened the commercial semiconductor manufacturing plant in Gujarat on Friday.",
        category="tech",
        published_at=now,
    )
    db.add_all([a1, a2])
    db.commit()

    assert cluster_unassigned_articles(db) == 2
    clusters = db.query(StoryCluster).all()
    assert len(clusters) == 1
    evaluate_cluster(db, clusters[0])
    assert clusters[0].eligible is True

    spy = _SpyNoLLM()
    produced = process_eligible_clusters(db, spy)
    assert spy.summarize_calls == []
    assert len(produced) == 1

    card = db.query(Card).filter(Card.id == produced[0]).one()
    assert card.verified_status == "published"
    assert card.verification_type == "cross_verified"
    assert card.impact_evidence["verbatim_rss_preserved"] is True

    feed = client.get("/feed", params={"categories": "tech", "limit": 10}).json()
    assert len(feed["items"]) == 1
    assert feed["items"][0]["id"] == card.id


def test_duplicate_headlines_deduplicated_and_ist_dates_parsed(db):
    pib = Source(id=new_id(), name="PIB India", category="national", trust_tier="1", is_active=True)
    db.add(pib)
    db.flush()

    now = datetime.now(timezone.utc)
    for idx in range(2):
        cl = StoryCluster(id=new_id(), title_hint=f"Modi duplicate {idx}", eligible=True)
        db.add(cl)
        db.flush()
        c = Card(
            id=new_id(),
            cluster_id=cl.id,
            headline="Modi Welcomed by Canadian Ministers in Toronto",
            summary="Official diplomatic welcome summary in Toronto.",
            category="politics",
            state="IN",
            verified_status="published",
            verification_type="official_source",
            published_at=now,
            created_by="live_pipeline",
        )
        db.add(c)
        db.flush()
        db.add(CardSource(id=new_id(), card_id=c.id, source_id=pib.id, name=pib.name, url=f"https://www.pib.gov.in/PressReleasePage.aspx?PRID=99{idx}", trust_tier="1"))
    db.commit()

    items = client.get("/feed", params={"limit": 10}).json()["items"]
    matching = [it for it in items if "Modi Welcomed" in it["headline"]]
    assert len(matching) == 1

    dt_ist = parse_datetime("Fri, 11 Dec 2026 17:30:00 IST")
    assert dt_ist is not None
    assert dt_ist.hour == 12 and dt_ist.minute == 0


def test_paraphrased_pib_duplicates_collapsed_and_numeric_incidents_preserved(db):
    pib = Source(id=new_id(), name="PIB India", category="national", trust_tier="1", is_active=True)
    db.add(pib)
    db.flush()

    def _add(headline: str, category: str = "politics", summary: str = "Official government press briefing."):
        cl = StoryCluster(id=new_id(), title_hint=headline[:60], eligible=True)
        db.add(cl)
        db.flush()
        c = Card(
            id=new_id(),
            cluster_id=cl.id,
            headline=headline,
            summary=summary,
            category=category,
            state="IN",
            verified_status="published",
            verification_type="official_source",
            published_at=datetime.now(timezone.utc),
            created_by="live_pipeline",
        )
        db.add(c)
        db.flush()
        db.add(CardSource(id=new_id(), card_id=c.id, source_id=pib.id, name=pib.name, url=f"https://www.pib.gov.in/PressReleasePage.aspx?PRID={len(c.id)}", trust_tier="1"))
        return c

    _add("President Murmu Awards National Handicraft Prizes")
    _add("President Murmu Addresses National Handicraft Awards")
    _add("President Murmu Opens National Handicraft Awards Ceremony")
    _add("Modi Meets Czech President in Prague", category="politics")
    _add("PM Modi Meets Czech President", category="national")
    _add("Dholavira Named Best Tourism Village 2026", category="national")
    _add("UN Tourism names Dholavira best village 2026", category="national")
    # Distinct gold seizures must remain separate because quantities & cities differ
    _add("DRI Seizes 5.6kg Gold at IGI Airport", category="national")
    _add("DRI Seizes 4.95kg Gold in Mumbai", category="national")
    db.commit()

    headlines = [it["headline"] for it in client.get("/feed", params={"limit": 30}).json()["items"]]
    assert sum(1 for h in headlines if "Handicraft" in h) == 1
    assert sum(1 for h in headlines if "Czech President" in h) == 1
    assert sum(1 for h in headlines if "Dholavira" in h) == 1
    assert sum(1 for h in headlines if "Gold" in h) == 2


def test_wwe_clickbait_ranks_below_ceasefire_and_national_security(db):
    reuters = Source(id=new_id(), name="Reuters", category="international", trust_tier="1", is_active=True)
    bbc = Source(id=new_id(), name="BBC News", category="international", trust_tier="1", is_active=True)
    db.add_all([reuters, bbc])
    db.flush()

    def _add_corr(headline: str, summary: str, category: str):
        cl = StoryCluster(id=new_id(), title_hint=headline[:60], eligible=True)
        db.add(cl)
        db.flush()
        c = Card(
            id=new_id(),
            cluster_id=cl.id,
            headline=headline,
            summary=summary,
            category=category,
            verified_status="published",
            verification_type="cross_verified",
            published_at=datetime.now(timezone.utc),
            created_by="live_pipeline",
        )
        db.add(c)
        db.flush()
        db.add(CardSource(id=new_id(), card_id=c.id, source_id=reuters.id, name=reuters.name, url=f"https://www.reuters.com/{c.id}", trust_tier="1"))
        db.add(CardSource(id=new_id(), card_id=c.id, source_id=bbc.id, name=bbc.name, url=f"https://www.bbc.com/news/{c.id}", trust_tier="1"))
        return c

    c_wwe = _add_corr(
        "BREAKING: The Demon unleashes a terrifying transformation to conquer opponent at WWE Wrestlepalooza",
        "Wrestling entertainment storyline from Wrestlepalooza.",
        "sports",
    )
    c_ceasefire = _add_corr(
        "Ukraine and Russia signal support for ceasefire talks",
        "Governments confirmed multilateral diplomatic discussions on temporary truce frameworks.",
        "international",
    )
    db.commit()

    ids = [it["id"] for it in client.get("/feed", params={"limit": 10}).json()["items"]]
    assert ids.index(c_ceasefire.id) < ids.index(c_wwe.id)


def test_worker_startup_prune_rejects_minor_quakes_and_archives_stale_backlog(db):
    from datetime import timedelta
    from worker.main import prune_stale_backlog_and_clean_feed

    usgs = Source(id=new_id(), name="USGS", category="international", trust_tier="1", is_active=True)
    pib = Source(id=new_id(), name="PIB India", category="national", trust_tier="1", is_active=True)
    db.add_all([usgs, pib])
    db.flush()

    old_ts = datetime.now(timezone.utc) - timedelta(days=5)
    # 1. Minor foreign quake accidentally published -> must become rejected
    cl_q = StoryCluster(id=new_id(), title_hint="M4.8 Chile", eligible=True, created_at=old_ts)
    db.add(cl_q)
    db.flush()
    c_q = Card(
        id=new_id(),
        cluster_id=cl_q.id,
        headline="Magnitude 4.8 Earthquake Strikes Northern Chile",
        summary="PAGER green bulletin.",
        category="international",
        verified_status="published",
        verification_type="official_source",
        created_by="live_pipeline",
        published_at=old_ts,
    )
    db.add(c_q)
    db.flush()
    db.add(CardSource(id=new_id(), card_id=c_q.id, source_id=usgs.id, name="USGS", url="https://earthquake.usgs.gov/q48", trust_tier="1"))

    # 2. Old unpublishable queued PIB cluster -> must be archived (eligible=False)
    cl_stale = StoryCluster(id=new_id(), title_hint="Old Hindi PIB PRESS_RELEASE", eligible=True, created_at=old_ts)
    db.add(cl_stale)
    db.flush()
    c_stale = Card(
        id=new_id(),
        cluster_id=cl_stale.id,
        headline="Old Hindi PIB queued",
        summary="Queued.",
        category="politics",
        verified_status="queued",
        verification_type="official_source",
        created_by="live_pipeline",
    )
    db.add(c_stale)

    # 3. Healthy published PIB cluster -> must stay published & eligible
    cl_good = StoryCluster(id=new_id(), title_hint="Good PIB", eligible=True, created_at=old_ts)
    db.add(cl_good)
    db.flush()
    c_good = Card(
        id=new_id(),
        cluster_id=cl_good.id,
        headline="RBI Releases Monetary Stability Report",
        summary="Published summary.",
        category="business",
        verified_status="published",
        verification_type="official_source",
        created_by="live_pipeline",
        published_at=old_ts,
    )
    db.add(c_good)
    db.commit()

    stats = prune_stale_backlog_and_clean_feed(db)
    assert stats["rejected_quakes"] >= 1
    assert stats["archived_clusters"] >= 1
    db.refresh(c_q)
    db.refresh(cl_stale)
    db.refresh(c_good)
    assert c_q.verified_status == "rejected"
    assert cl_stale.eligible is False
    assert c_good.verified_status == "published"
