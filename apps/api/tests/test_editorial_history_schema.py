import sqlite3
import uuid
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from fastapi.testclient import TestClient
from app.main import app
from app.config import settings
from app.db import Base, get_db
from app.models import Card, StoryCluster

from alembic import command
from alembic.config import Config


def test_editorial_history_is_append_only_on_sqlite(tmp_path):
    db_path = tmp_path / "editorial.db"
    url = f"sqlite:///{db_path.as_posix()}"
    cfg = Config("apps/api/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    with sqlite3.connect(db_path) as conn:
        conn.execute("insert into editorial_history (id, article_id, event_type, actor, reason) values ('evt-1','article-1','correction','editor','Corrected date')")
        for sql in (
            "update editorial_history set reason='rewritten' where id='evt-1'",
            "delete from editorial_history where id='evt-1'",
        ):
            try:
                conn.execute(sql)
            except sqlite3.IntegrityError as exc:
                assert "append-only" in str(exc)
            else:
                raise AssertionError("editorial history mutation must be rejected")


def test_editorial_history_requires_admin_and_is_visible_on_published_card(tmp_path):
    client = TestClient(app)
    assert client.get("/admin/source-health").status_code == 401
    health = client.get("/admin/source-health", headers={"X-Admin-Key": settings.admin_api_key})
    assert health.status_code == 200
    assert health.json()["total"] >= 0
    denied = client.post("/admin/cards/no-card/history", json={"article_id":"article-1","event_type":"correction","reason":"Corrected date"})
    assert denied.status_code == 401

    db_path = tmp_path / "history-api.db"
    url = f"sqlite:///{db_path.as_posix()}"
    cfg = Config("apps/api/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    test_engine = create_engine(url)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_db():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    cluster_id, card_id = str(uuid.uuid4()), str(uuid.uuid4())
    db = TestSession()
    try:
        db.add(StoryCluster(id=cluster_id, title_hint="history test", eligible=True))
        db.add(Card(id=card_id, cluster_id=cluster_id, headline="History test", summary="Summary", category="national", verified_status="published"))
        db.commit()
    finally:
        db.close()
    headers = {"X-Admin-Key": settings.admin_api_key}
    response = client.post(f"/admin/cards/{card_id}/history", headers=headers, json={
        "article_id":"article-1", "event_type":"correction", "previous_value":{"date":"old"},
        "new_value":{"date":"new"}, "reason":"Publisher corrected the event date",
        "supporting_evidence":["https://publisher.example/correction"],
    })
    assert response.status_code == 201
    history = client.get(f"/card/{card_id}/history")
    assert history.status_code == 200
    event = history.json()["events"][0]
    assert event["new_value"] == {"date":"new"}
    assert event["actor"] == "admin_api_key"
    app.dependency_overrides.pop(get_db, None)
    test_engine.dispose()
