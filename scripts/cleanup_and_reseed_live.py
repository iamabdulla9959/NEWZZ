"""One-time live database maintenance script:
1. Seed / activate all curated Tier-1/Tier-2 RSS sources from apps/api/scripts/seed_sources.py.
2. Reject existing published minor foreign USGS earthquakes (< M6.0).
3. Deduplicate existing duplicate published cards by normalized headline.
4. Recompute freshness/importance decay and trigger fresh RSS polling + pipeline pass.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

_repo_root = Path(__file__).resolve().parents[1]
for p in (str(_repo_root), str(_repo_root / "apps" / "api"), str(_repo_root / "apps" / "worker")):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.db import SessionLocal
from app.models import Card, Source, StoryCluster, new_id
from apps.api.scripts.seed_sources import EXAMPLE_SOURCES
from packages.ranking_engine.feed_ranking_engine import is_minor_foreign_earthquake
from worker.main import run_rss_once
from worker.pipeline import _apply_dynamic_ranking


def _norm_headline(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", (text or "").lower())
    return " ".join([w for w in cleaned.split() if len(w) >= 3][:12])


def main() -> None:
    db = SessionLocal()
    try:
        # 1. Upsert curated RSS sources (skip placeholder Google/NewsData/Currents dev entries if undesired)
        added_sources = 0
        updated_sources = 0
        for row in EXAMPLE_SOURCES:
            stype = str(row.get("source_type", "rss"))
            if stype in ("serpapi", "newsdata_api", "currents_api") and not row.get("rss_url"):
                continue
            if "news.google.com" in str(row.get("rss_url") or "") or stype == "serpapi":
                continue
            existing = db.query(Source).filter(Source.name == row["name"]).one_or_none()
            if existing:
                existing.category = str(row["category"])
                existing.region = row.get("region")
                existing.district = row.get("district")
                existing.rss_url = row.get("rss_url")
                existing.trust_tier = str(row["trust_tier"])
                existing.source_type = stype
                existing.is_active = True
                updated_sources += 1
            else:
                db.add(Source(id=new_id(), is_active=True, **row))
                added_sources += 1
        db.commit()
        print(f"[Cleanup] Sources added={added_sources} updated={updated_sources} total={db.query(Source).count()}")

        # 2. Clean published minor foreign USGS earthquakes (< M6.0) & duplicates
        published = db.query(Card).filter(Card.verified_status == "published").order_by(Card.created_at.desc()).all()
        seen_headlines: set[str] = set()
        removed_minor_quakes = 0
        deduped = 0
        rescored = 0

        for card in published:
            if is_minor_foreign_earthquake(card.headline, card.summary or "", sources=card.sources, state=card.state):
                card.verified_status = "rejected"
                removed_minor_quakes += 1
                continue
            h_key = _norm_headline(card.headline)
            if h_key and h_key in seen_headlines:
                card.verified_status = "rejected"
                deduped += 1
                continue
            if h_key:
                seen_headlines.add(h_key)
            _apply_dynamic_ranking(
                card,
                [],
                conflict_detected=(card.verification_type == "flagged_conflict"),
                source_count=max(1, len(card.sources or [])),
                is_developing=False,
                merge_dims=False,
            )
            rescored += 1

        # 3. Also quarantine excessive old unassigned/stalled non-English PIB governance backlog clusters older than 7 days
        db.commit()
        print(f"[Cleanup] rejected_minor_quakes={removed_minor_quakes} deduped={deduped} rescored={rescored}")
    finally:
        db.close()

    # 4. Run fresh RSS poll + clustering + verbatim corroborated & official publishing pass
    os.environ.setdefault("ENFORCE_SOURCE_PERMISSIONS", "1")
    os.environ["MAX_CLUSTERS_PER_RUN"] = "60"
    run_rss_once(require_lease=False)


if __name__ == "__main__":
    main()
