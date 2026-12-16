"""Per-client translation quotas. Redis is shared across production API instances.

Development falls back to an in-process limiter; production fails closed when
Redis is unavailable so adding API instances cannot silently bypass the quota.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException
from redis import Redis

from app.config import settings

REQUESTS_PER_MINUTE = 30
CARDS_PER_DAY = 100
_configured_redis_url = os.getenv("REDIS_URL", "").strip()
REDIS = Redis.from_url(_configured_redis_url, socket_connect_timeout=0.25, socket_timeout=0.25) if _configured_redis_url else None
_lock = threading.Lock()
_requests: dict[str, deque[float]] = defaultdict(deque)
_daily_cards: dict[tuple[str, int], int] = defaultdict(int)


def reset_local_limits() -> None:
    with _lock:
        _requests.clear()
        _daily_cards.clear()


def consume_translation_budget(identity: str, card_count: int) -> None:
    if not identity or card_count < 1 or card_count > 10:
        raise HTTPException(status_code=400, detail="Invalid translation request")
    now = time.time()
    digest = hashlib.sha256(identity.encode("utf-8", errors="replace")).hexdigest()
    minute = int(now // 60)
    day = int(now // 86400)
    if REDIS is not None:
        try:
            request_key = f"newzz:translation:requests:{digest}:{minute}"
            card_key = f"newzz:translation:cards:{digest}:{day}"
            outcome, request_count, card_total = REDIS.eval(
                """
                local requests = tonumber(redis.call('GET', KEYS[1]) or '0')
                local cards = tonumber(redis.call('GET', KEYS[2]) or '0')
                local request_limit = tonumber(ARGV[1])
                local card_limit = tonumber(ARGV[2])
                local card_count = tonumber(ARGV[3])
                if requests >= request_limit then return {0, requests, cards} end
                if cards + card_count > card_limit then return {-1, requests, cards} end
                requests = redis.call('INCR', KEYS[1])
                redis.call('EXPIRE', KEYS[1], 120)
                cards = redis.call('INCRBY', KEYS[2], card_count)
                redis.call('EXPIRE', KEYS[2], 172800)
                return {1, requests, cards}
                """,
                2, request_key, card_key, REQUESTS_PER_MINUTE, CARDS_PER_DAY, card_count,
            )
        except Exception as exc:
            if (settings.app_env or "").lower() == "production":
                raise HTTPException(status_code=503, detail="Translation service temporarily unavailable") from exc
        else:
            if outcome == 0:
                raise HTTPException(status_code=429, detail="Translation request limit exceeded")
            if outcome == -1:
                raise HTTPException(status_code=429, detail="Translation daily budget exceeded")
            return
    with _lock:
        recent = _requests[digest]
        while recent and recent[0] <= now - 60:
            recent.popleft()
        if len(recent) >= REQUESTS_PER_MINUTE:
            raise HTTPException(status_code=429, detail="Translation request limit exceeded")
        key = (digest, day)
        if _daily_cards[key] + card_count > CARDS_PER_DAY:
            raise HTTPException(status_code=429, detail="Translation daily budget exceeded")
        recent.append(now)
        _daily_cards[key] += card_count
        # Bound development memory when clients rotate identities.
        if len(_requests) > 10000:
            expired = [k for k, values in _requests.items() if not values or values[-1] <= now - 60]
            for key_id in expired:
                _requests.pop(key_id, None)
