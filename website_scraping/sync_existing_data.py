"""
Submit valid raw scraped articles from summarized_news.json into canonical worker storage
and recalculate recency decay on already-published canonical cards.

Direct Card creation and auto-publishing are removed: all stories must pass
canonical verification, clustering, conflict checks, and editorial gates.
"""

import json
import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
for _p in [str(repo_root), str(repo_root / "apps" / "api"), str(repo_root / "apps" / "worker")]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.db import SessionLocal
from worker.ingest import ingest_scraped_articles
from worker.scoring import recalculate_recent_cards_decay

JSON_PATH = repo_root / "website_scraping" / "summarized_news.json"

CATEGORY_MAP = {
    "Anthropic": "technology",
    "AI": "technology",
    "Currency": "business",
    "Economic": "business",
    "Floods": "disaster",
    "Flood": "disaster",
    "Court": "politics",
    "Modi": "politics",
    "BRICS": "national",
}

def determine_category(title: str, orig_cat: str) -> str:
    title_lower = title.lower()
    if any(k in title_lower for k in ["anthropic", "ai ", "tech", "cyber", "software"]):
        return "technology"
    if any(k in title_lower for k in ["currency", "market", "economy", "bank", "trade"]):
        return "business"
    if any(k in title_lower for k in ["court", "high court", "minister", "parliament", "brics", "modi"]):
        return "politics"
    if any(k in title_lower for k in ["flood", "accident", "killed", "collision", "deaths", "cyclone"]):
        return "national" if "nepal" in title_lower else "state"
    c = (orig_cat or "national").strip().lower()
    if c in ["national", "state", "business", "technology", "politics", "science", "health", "sports", "entertainment"]:
        return c
    return "national"

def run_sync():
    if not JSON_PATH.exists():
        print(f"File not found: {JSON_PATH}")
        return

    with open(JSON_PATH, "r", encoding="utf-8") as f:
        stories = json.load(f)

    print(f"Loaded {len(stories)} stories from {JSON_PATH}")
    db = SessionLocal()
    try:
        raw_articles = []
        for s in stories:
            headline = str(s.get("headline") or "").strip()
            if not headline:
                continue
            category = determine_category(headline, s.get("category"))
            state_name = s.get("state")
            summary = s.get("summary") or headline
            pub_str = s.get("published_at")
            for src in s.get("sources") or []:
                link = src.get("link") or src.get("url")
                if not link:
                    continue
                raw_articles.append(
                    {
                        "title": headline,
                        "summary": summary,
                        "category": category,
                        "state": state_name,
                        "source": src.get("name", ""),
                        "link": link,
                        "published_date": pub_str,
                    }
                )

        created, skipped = ingest_scraped_articles(db, raw_articles)
        updated_decay = recalculate_recent_cards_decay(db)
        print(
            f"Submitted {created} raw scraped article(s) to canonical ingestion "
            f"(skipped={skipped}); refreshed decay on {updated_decay} published card(s)."
        )
    finally:
        db.close()

if __name__ == "__main__":
    run_sync()
