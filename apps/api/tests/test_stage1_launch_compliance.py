from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.main import app
from app.models import (
    Article,
    Card,
    CardSource,
    EditorialHistory,
    ReviewQueueItem,
    Source,
    StoryCluster,
    new_id,
)
from worker.llm import MultiProviderClient
from worker.pipeline import cluster_unassigned_articles, evaluate_cluster, process_eligible_clusters
from worker.source_permissions import (
    get_source_permission,
    is_action_permitted,
    is_official_institution_url,
    is_permission_expired,
)
from worker.verify import SourceRef, determine_verification_type, is_publish_eligible
from worker.visuals import UnsplashClient, assign_card_visuals, attach_curated_unsplash_photo


@pytest.fixture()
def db(tmp_path):
    db_file = tmp_path / "stage1_compliance.db"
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


class SpyLLM:
    def __init__(self):
        self.summarize_calls: list[list[dict]] = []
        self.judge_calls: list[list[str]] = []

    def complete_json(self, system: str, user: str) -> dict:
        if "fact-consistency judge" in system.lower():
            self.judge_calls.append([user])
            return {"consistent": True, "issues": []}
        self.summarize_calls.append([{"user": user}])
        titles = [ln.split("TITLE:", 1)[1].strip() for ln in user.splitlines() if ln.startswith("TITLE:")]
        lead = titles[0] if titles else "Verified institutional briefing"
        return {
            "headline": lead[:90],
            "summary": f"{lead}. Released directly by the issuing authority.",
            "summary_sections": {
                "what_happened": lead,
                "who_involved": "Issuing authority",
                "when_where": "Published per notice",
                "why": "Public advisory",
                "important_details": "Official attribution verified",
                "what_next": "",
                "who_affected": "General public",
                "impact": "",
                "why_it_matters": "Provides direct primary official guidance.",
                "unknown": "",
            },
            "category": "national",
            "priority_score": 7,
            "content_type": "NEWS",
            "key_facts": [lead[:80]],
            "conflicts": [],
        }

    def complete_text(self, system: str, user: str) -> str:
        return '{"consistent": true, "issues": []}'


def test_source_permission_register_storage_granularity_and_expiry():
    tc = get_source_permission(source_name="TechCrunch", url="https://techcrunch.com/2026/12/09/sample")
    assert tc.store_metadata is True
    assert tc.store_rss_excerpt is True
    assert tc.store_article_body is False
    assert tc.store_ai_summary is False
    assert tc.preserve_verbatim_rss is True
    assert tc.ai_processing is False
    assert tc.summarise is False
    assert tc.translate is False
    assert tc.images == "prohibited"
    assert tc.permission_evidence and tc.reviewer and tc.date_checked and tc.expiry_or_review_date

    pib = get_source_permission(url="https://www.pib.gov.in/PressReleasePage.aspx?PRID=12345")
    assert pib.is_official_institution is True
    assert pib.images == "check_third_party"  # Never blanket-permitted for third-party images
    assert is_permission_expired(pib) is False


def test_official_institution_exact_allowlist_no_gov_in_wildcard():
    assert is_official_institution_url("https://www.pib.gov.in/PressReleasePage.aspx?PRID=1") is True
    assert is_official_institution_url("https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=1") is True
    assert is_official_institution_url("https://mausam.imd.gov.in/imd_latest/contents/all_india_forcast_bulletin.php") is True
    # Arbitrary .gov.in or spoofed subdomain MUST NOT be allowlisted
    assert is_official_institution_url("https://random-blog.gov.in/news") is False
    assert is_official_institution_url("https://fake-pib.gov.in.evil.example/news") is False

    unapproved = [SourceRef("s-rand", "1", "District Portal", url="https://unapproved.gov.in/release/1")]
    assert is_publish_eligible(unapproved, scope="national") is False


def test_official_source_notice_publishes_with_authority_and_never_claims_corroboration(db):
    pib = Source(
        id=new_id(),
        name="Press Information Bureau (PIB)",
        category="national",
        trust_tier="1",
        source_type="rss",
        rss_url="https://www.pib.gov.in/RssMain.aspx",
        is_active=True,
    )
    db.add(pib)
    db.flush()
    db.add(
        Article(
            id=new_id(),
            source_id=pib.id,
            url="https://www.pib.gov.in/PressReleasePage.aspx?PRID=20261209",
            title="Ministry of Finance Releases Q3 Infrastructure Disbursement Bulletin",
            raw_text="The Press Information Bureau released Q3 capital expenditure details for state highways.",
            category="national",
            published_at=datetime(2026, 12, 9, 8, 30, tzinfo=timezone.utc),
        )
    )
    db.commit()

    assert cluster_unassigned_articles(db) == 1
    for cl in db.query(StoryCluster).all():
        evaluate_cluster(db, cl)
        assert cl.eligible is True

    spy = SpyLLM()
    produced = process_eligible_clusters(db, spy)
    assert len(produced) == 1
    card = db.query(Card).filter(Card.id == produced[0]).one()
    assert card.verification_type == "official_source"
    assert card.verified_status == "published"

    resp = client.get("/feed", params={"limit": 10})
    assert resp.status_code == 200
    items = {it["id"]: it for it in resp.json()["items"]}
    out = items[card.id]
    assert out["verification_type"] == "official_source"
    assert out["issuing_authority"] == "Press Information Bureau (PIB), Government of India"
    assert len(out["sources"]) >= 1
    assert out["sources"][0]["url"] == "https://www.pib.gov.in/PressReleasePage.aspx?PRID=20261209"
    assert out["published_at"] is not None


def test_techcrunch_verbatim_rss_never_summarized_or_translated(monkeypatch, db):
    monkeypatch.setenv("ENFORCE_SOURCE_PERMISSIONS", "1")
    tc_src = Source(
        id=new_id(),
        name="TechCrunch",
        category="tech",
        trust_tier="2",
        source_type="rss",
        rss_url="https://techcrunch.com/feed/",
        is_active=True,
    )
    db.add(tc_src)
    db.flush()
    tc_art = Article(
        id=new_id(),
        source_id=tc_src.id,
        url="https://techcrunch.com/2026/12/09/open-weights-eval/",
        title="Open Weights Model Eval Suite Launches",
        raw_text="Exact TechCrunch RSS feed excerpt preserved without modification.",
        category="tech",
        published_at=datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc),
    )
    cl = StoryCluster(id=new_id(), title_hint=tc_art.title, eligible=True)
    db.add(cl)
    db.flush()
    tc_art.cluster_id = cl.id
    db.add(tc_art)
    db.commit()

    spy = SpyLLM()
    produced = process_eligible_clusters(db, spy)
    assert spy.summarize_calls == []
    assert spy.judge_calls == []
    card = db.query(Card).filter(Card.id == produced[0]).one()
    assert card.headline == "Open Weights Model Eval Suite Launches"
    assert card.summary == "Exact TechCrunch RSS feed excerpt preserved without modification."
    assert card.verified_status == "pending_review"
    assert card.impact_evidence["summary_supporting_article_ids"] == []

    # Even if later marked published manually, public translate must refuse TechCrunch modification
    card.verified_status = "published"
    db.commit()
    tx_resp = client.get(f"/translate/card/{card.id}", params={"lang": "hi"})
    assert tx_resp.status_code == 200
    body = tx_resp.json()
    assert body["translation_available"] is False
    assert body["fallback_to_original"] is True
    assert body["original_content"] is None
    assert body["translated_content"] is None


def test_mixed_cluster_excludes_restricted_source_from_llm_and_corroboration(monkeypatch, db):
    monkeypatch.setenv("ENFORCE_SOURCE_PERMISSIONS", "1")
    rbi = Source(id=new_id(), name="RBI", category="national", trust_tier="1", source_type="rss", is_active=True)
    tc = Source(id=new_id(), name="TechCrunch", category="national", trust_tier="2", source_type="rss", is_active=True)
    db.add_all([rbi, tc])
    db.flush()

    cl = StoryCluster(id=new_id(), title_hint="UPI Settlement Update", eligible=True)
    db.add(cl)
    db.flush()

    a_rbi = Article(
        id=new_id(),
        source_id=rbi.id,
        cluster_id=cl.id,
        url="https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=99",
        title="RBI Releases Instant Settlement Framework",
        raw_text="RBI published updated UPI settlement cycle norms for domestic banks.",
        category="national",
        published_at=datetime(2026, 12, 9, 7, 0, tzinfo=timezone.utc),
    )
    a_tc = Article(
        id=new_id(),
        source_id=tc.id,
        cluster_id=cl.id,
        url="https://techcrunch.com/2026/12/09/india-upi-framework/",
        title="TechCrunch Analysis Secret Marker XYZ987",
        raw_text="TECHCRUNCH_RESTRICTED_TEXT_MUST_NEVER_REACH_LLM",
        category="national",
        published_at=datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc),
    )
    db.add_all([a_rbi, a_tc])
    db.commit()

    spy = SpyLLM()
    produced = process_eligible_clusters(db, spy)
    assert len(produced) == 1
    assert len(spy.summarize_calls) == 1
    assert "TECHCRUNCH_RESTRICTED_TEXT_MUST_NEVER_REACH_LLM" not in spy.summarize_calls[0][0]["user"]
    assert "TECHCRUNCH_RESTRICTED_TEXT_MUST_NEVER_REACH_LLM" not in spy.judge_calls[0][0]

    card = db.query(Card).filter(Card.id == produced[0]).one()
    assert card.impact_evidence["summary_supporting_article_ids"] == [a_rbi.id]
    assert card.impact_evidence["summary_supporting_sources"] == ["RBI"]
    assert card.verification_type == "official_source"


def test_unsplash_visual_defaults_and_curated_attribution(monkeypatch, db):
    monkeypatch.delenv("AUTO_ATTACH_STOCK_IMAGES", raising=False)
    cl1 = StoryCluster(id=new_id(), title_hint="RBI liquidity window", eligible=True)
    cl2 = StoryCluster(id=new_id(), title_hint="Unattributed image card", eligible=True)
    db.add_all([cl1, cl2])
    db.flush()
    c1 = Card(
        id=new_id(),
        cluster_id=cl1.id,
        headline="Reserve Bank Announces Liquidity Window",
        summary="Banking operations summary.",
        category="national",
        verified_status="published",
        published_at=datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc),
    )
    assign_card_visuals(c1)
    assert c1.image_url is None

    downloads: list[str] = []
    monkeypatch.setattr(UnsplashClient, "trigger_download", lambda self, dl: downloads.append(dl) or True)

    unsplash = UnsplashClient(access_key="demo")
    ok = attach_curated_unsplash_photo(
        c1,
        {
            "urls": {"regular": "https://images.unsplash.com/photo-123"},
            "user": {
                "name": "Aarav Mehta",
                "links": {"html": "https://unsplash.com/@aaravm"},
            },
            "links": {"download_location": "https://api.unsplash.com/photos/123/download"},
        },
        client=unsplash,
    )
    assert ok is True
    assert downloads == ["https://api.unsplash.com/photos/123/download"]
    assert c1.image_author == "Aarav Mehta"
    assert c1.image_author_url == "https://unsplash.com/@aaravm?utm_source=newzz&utm_medium=referral"

    # Sensitive stories never accept curated stock photos
    sensitive = Card(id=new_id(), headline="Factory fire accident casualty toll rises", summary="Rescue ongoing.", category="national")
    assert attach_curated_unsplash_photo(
        sensitive,
        {
            "urls": {"regular": "https://images.unsplash.com/photo-999"},
            "user": {"name": "Someone", "links": {"html": "https://unsplash.com/@someone"}},
        },
        client=unsplash,
    ) is False
    assert sensitive.image_url is None

    # API strips unattributed images cleanly and exposes full illustrative metadata when attributed
    rbi = Source(id=new_id(), name="RBI", category="national", trust_tier="1", is_active=True)
    db.add(rbi)
    db.flush()
    c1.verification_type = "official_source"
    c1.sources.append(
        CardSource(
            id=new_id(),
            card_id=c1.id,
            source_id=rbi.id,
            name="RBI",
            url="https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=555",
            trust_tier="1",
        )
    )
    c_bad_img = Card(
        id=new_id(),
        cluster_id=cl2.id,
        headline="Unattributed Image Card",
        summary="Clean summary",
        category="national",
        verified_status="published",
        verification_type="official_source",
        image_url="https://images.unsplash.com/photo-no-author",
        image_author=None,
        image_author_url=None,
        published_at=datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc),
    )
    c_bad_img.sources.append(
        CardSource(
            id=new_id(),
            card_id=c_bad_img.id,
            source_id=rbi.id,
            name="RBI",
            url="https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=556",
            trust_tier="1",
        )
    )
    db.add_all([c1, c_bad_img])
    db.commit()

    feed = client.get("/feed", params={"limit": 10}).json()
    by_id = {it["id"]: it for it in feed["items"]}
    assert by_id[c1.id]["image_is_illustrative"] is True
    assert by_id[c1.id]["image_caption"] == "Illustrative image"
    assert by_id[c1.id]["image_source_url"] == "https://unsplash.com/?utm_source=newzz&utm_medium=referral"
    assert by_id[c_bad_img.id]["image_url"] is None
    assert by_id[c_bad_img.id]["image_is_illustrative"] is False


def test_public_report_endpoint_and_static_legal_pages(db):
    rbi = Source(id=new_id(), name="RBI", category="national", trust_tier="1", is_active=True)
    cl = StoryCluster(id=new_id(), title_hint="RBI KYC circular", eligible=True)
    db.add_all([rbi, cl])
    db.flush()
    card = Card(
        id=new_id(),
        cluster_id=cl.id,
        headline="RBI Issues KYC Circular",
        summary="Official guidance note.",
        category="national",
        verified_status="published",
        verification_type="official_source",
        published_at=datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc),
    )
    card.sources.append(
        CardSource(
            id=new_id(),
            card_id=card.id,
            source_id=rbi.id,
            name="RBI",
            url="https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=777",
            trust_tier="1",
        )
    )
    db.add(card)
    db.commit()

    res = client.post(
        f"/card/{card.id}/report",
        json={
            "reason": "offensive_or_harmful_ai_content",
            "details": "Summary wording needs tone review",
            "device_id": "dev-report-test",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "queued_for_review"
    assert db.query(ReviewQueueItem).filter(ReviewQueueItem.id == data["review_item_id"]).one().status == "pending"
    hist = db.query(EditorialHistory).filter(EditorialHistory.card_id == card.id, EditorialHistory.event_type == "reader_report").one()
    assert "offensive_or_harmful_ai_content" in (hist.reason or "")

    feed_res = client.get("/feed", params={"limit": 10})
    assert feed_res.status_code == 200
    for item in feed_res.json()["items"]:
        assert len(item["sources"]) >= 1
        assert all(src["name"] and src["url"].startswith("https://") for src in item["sources"])
        assert "published_at" in item

    assert Path("privacy.html").exists()
    assert Path("contact.html").exists()
    assert Path("apps/api/app/static/privacy.html").exists()
    assert Path("apps/api/app/static/contact.html").exists()


def test_ollama_provider_registration(monkeypatch):
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.1:8b")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    cli = MultiProviderClient()
    assert [p.name for p in cli.providers] == ["ollama"]
    assert cli.providers[0].model == "llama3.1:8b"
