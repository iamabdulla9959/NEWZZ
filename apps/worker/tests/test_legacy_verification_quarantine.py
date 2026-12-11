from __future__ import annotations

import sqlite3
import sys
from pathlib import Path


def _db():
    db = sqlite3.connect(":memory:")
    db.executescript("""
        create table cards (id text primary key, headline text, summary text, verified_status text, verification_type text, category text);
        create table card_sources (id text, card_id text, source_id text, name text, url text, trust_tier text, article_id text);
        create table review_queue (id text primary key, card_id text, reasons text, source_excerpts text, status text, resolved_at text);
        insert into cards values ('bad', 'Headline', 'Summary', 'published', 'cross_verified', 'national');
        insert into cards values ('good', 'Headline', 'Summary', 'published', 'cross_verified', 'national');
        insert into card_sources values ('b1','bad','g1','The Hindu','https://news.google.com/rss/articles/abc','1',null);
        insert into card_sources values ('g1','good','s1','The Hindu','https://thehindu.com/news/1','1',null);
        insert into card_sources values ('g2','good','s2','Reuters','https://reuters.com/world/1','1',null);
    """)
    return db


def test_quarantine_uses_provenance_and_independence_and_is_reversible():
    repo_root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(repo_root))
    from scripts.quarantine_unverifiable_cards import quarantine_unverifiable_cards

    db = _db()
    result = quarantine_unverifiable_cards(db, apply=False)
    assert result == {"examined": 2, "quarantined": 1}
    assert db.execute("select verified_status from cards where id='bad'").fetchone()[0] == "published"

    result = quarantine_unverifiable_cards(db, apply=True)
    assert result == {"examined": 2, "quarantined": 1}
    assert db.execute("select verified_status from cards where id='bad'").fetchone()[0] == "pending_review"
    assert db.execute("select verified_status from cards where id='good'").fetchone()[0] == "published"
    assert db.execute("select count(*) from review_queue where card_id='bad'").fetchone()[0] == 1
