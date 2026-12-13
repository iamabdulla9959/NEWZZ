from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
for p in (ROOT / "apps" / "api", ROOT / "apps" / "worker", ROOT):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from app.main import app  # noqa: E402
from app.routers.feed import _clean_priority_reason, get_feed_cache_version, invalidate_feed_cache  # noqa: E402
from worker.cluster import (  # noqa: E402
    detect_cluster_numeric_conflict,
    has_conflicting_locations,
    same_event,
)
from worker.source_health import classify_source_health  # noqa: E402
from worker.verify import SourceRef, _is_independent  # noqa: E402


def test_clean_priority_reason_suppresses_corroboration_boilerplate() -> None:
    assert _clean_priority_reason("Corroborated across 3 independent sources.") == ""
    assert _clean_priority_reason("Published directly by NOAA.") == ""
    assert (
        _clean_priority_reason("Affects nationwide railway commuter schedules from Monday.")
        == "Affects nationwide railway commuter schedules from Monday."
    )


def test_cadence_aware_weekly_source_health() -> None:
    status = classify_source_health(
        active=True,
        has_feed=True,
        failures=0,
        valid_entries=10,
        current_entries=0,
        cadence_hours=14 * 24,
        hours_since_last_article=96.0,
    )
    assert status == "healthy"


def test_syndication_shared_byline_and_wire_evidence() -> None:
    # Same non-generic byline -> syndicated, not independent
    s1 = SourceRef(
        source_id="src1",
        trust_tier=1,
        name="The Hindu",
        url="https://www.thehindu.com/a",
        byline="By Ramesh Kumar",
        text="Short dispatch about policy.",
    )
    s2 = SourceRef(
        source_id="src2",
        trust_tier=1,
        name="Indian Express",
        url="https://indianexpress.com/b",
        byline="Ramesh Kumar",
        text="Different wording of the same dispatch.",
    )
    assert _is_independent(s1, s2) is False

    # Same wire attribution, but both have distinct original reporting evidence -> independent
    s3 = SourceRef(
        source_id="src3",
        trust_tier=1,
        name="The Hindu",
        url="https://www.thehindu.com/c",
        wire_attribution="REUTERS",
        text=(
            "Our correspondent spoke to senior officials at the Reserve Bank in Mumbai who confirmed to "
            "The Hindu that liquidity measures will continue through the next quarter across regional "
            "cooperative banks and rural credit societies to stabilize lending rates for farmers."
        ),
    )
    s4 = SourceRef(
        source_id="src4",
        trust_tier=1,
        name="Mint",
        url="https://www.livemint.com/d",
        wire_attribution="REUTERS",
        text=(
            "In an interview with Mint, private sector treasury heads told reporters that bond yields "
            "reacted sharply to foreign portfolio inflows and corporate tax collections, prompting "
            "treasury desks to rebalance short-term sovereign debt holdings ahead of Friday's auction."
        ),
    )
    assert _is_independent(s3, s4) is True


def test_location_blocks_merge_while_evolving_numbers_allow_update() -> None:
    assert has_conflicting_locations(
        "Heavy rain floods Mumbai suburban railway tracks",
        "Heavy rain floods Delhi metro station tracks",
    ) is True

    # Evolving casualty figures for the same location & event must NOT block clustering
    t1 = "Highway bus accident near Pune leaves 2 injured and blocks traffic"
    t2 = "Highway bus accident near Pune leaves 5 injured as rescue team clears traffic"
    assert has_conflicting_locations(t1, t2) is False
    assert same_event(t1, t2, threshold=0.25) is True
    conflicts = detect_cluster_numeric_conflict(t1, t2)
    assert any("casualties" in c for c in conflicts)


def test_health_coverage_and_feed_cache_invalidation() -> None:
    before = get_feed_cache_version()
    after = invalidate_feed_cache()
    assert after == before + 1

    client = TestClient(app)
    resp = client.get("/health/coverage")
    assert resp.status_code == 200
    body = resp.json()
    assert "feed_cache_version" in body
    assert "categories" in body
    assert "sources" in body

    feed_resp = client.get("/feed")
    assert feed_resp.status_code == 200
    assert feed_resp.headers.get("X-Feed-Version") == str(get_feed_cache_version())
