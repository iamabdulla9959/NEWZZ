from fastapi import HTTPException
import pytest

from app import translation_limits


def test_anonymous_translation_budget_enforces_request_rate(monkeypatch):
    translation_limits.reset_local_limits()
    monkeypatch.setattr(translation_limits, "REDIS", None)
    monkeypatch.setattr(translation_limits, "REQUESTS_PER_MINUTE", 2)
    translation_limits.consume_translation_budget("203.0.113.10", 1)
    translation_limits.consume_translation_budget("203.0.113.10", 1)
    with pytest.raises(HTTPException) as exc:
        translation_limits.consume_translation_budget("203.0.113.10", 1)
    assert exc.value.status_code == 429


def test_translation_budget_limits_total_cards(monkeypatch):
    translation_limits.reset_local_limits()
    monkeypatch.setattr(translation_limits, "REDIS", None)
    monkeypatch.setattr(translation_limits, "CARDS_PER_DAY", 3)
    translation_limits.consume_translation_budget("client-a", 2)
    with pytest.raises(HTTPException) as exc:
        translation_limits.consume_translation_budget("client-a", 2)
    assert exc.value.status_code == 429


def test_production_redis_failure_fails_closed(monkeypatch):
    translation_limits.reset_local_limits()
    class BrokenRedis:
        def pipeline(self):
            raise ConnectionError("offline")
    monkeypatch.setattr(translation_limits, "REDIS", BrokenRedis())
    monkeypatch.setattr(translation_limits.settings, "app_env", "production")
    with pytest.raises(HTTPException) as exc:
        translation_limits.consume_translation_budget("client-a", 1)
    assert exc.value.status_code == 503


def test_batch_endpoint_rejects_more_than_ten_cards():
    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    response = client.post("/translate/batch", json={
        "card_ids": [f"card-{i}" for i in range(11)], "target_lang": "hi"
    })
    assert response.status_code == 422


def test_batch_endpoint_enforces_total_body_size():
    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    response = client.post("/translate/batch", json={"card_ids": [], "target_lang": "hi", "ignored": "x" * 17000})
    assert response.status_code == 413


def test_batch_endpoint_limits_each_identifier_length():
    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    response = client.post("/translate/batch", json={"card_ids": ["x" * 65], "target_lang": "hi"})
    assert response.status_code == 422
