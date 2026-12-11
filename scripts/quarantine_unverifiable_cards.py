"""Audit and optionally quarantine published cards without defensible corroboration.

Run without --apply for a read-only count. Before applying on production data, make
a database backup; quarantined cards remain intact and can be restored from it.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import uuid
from pathlib import Path

_WORKER = Path(__file__).resolve().parents[1] / "apps" / "worker"
import sys

if str(_WORKER) not in sys.path:
    sys.path.insert(0, str(_WORKER))

from worker.verify import SourceRef, count_independent_sources, is_publish_eligible


def quarantine_unverifiable_cards(db: sqlite3.Connection, *, apply: bool = False) -> dict[str, int]:
    db.row_factory = sqlite3.Row
    cards = db.execute(
        "SELECT id, headline, summary, category FROM cards WHERE verified_status='published'"
    ).fetchall()
    examined = len(cards)
    quarantined = 0
    for card in cards:
        rows = db.execute(
            "SELECT source_id, name, url, trust_tier, article_id FROM card_sources WHERE card_id=?",
            (card['id'],),
        ).fetchall()
        refs = []
        evidence = []
        for row in rows:
            wire_attribution = None
            article_text = ''
            article = None
            if row['article_id'] and db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='articles'"
            ).fetchone():
                article = db.execute(
                    "SELECT title, raw_text, wire_attribution FROM articles WHERE id=?",
                    (row['article_id'],),
                ).fetchone()
                if article:
                    wire_attribution = article['wire_attribution']
                    article_text = f"{article['title'] or ''}\n{article['raw_text'] or ''}"
            refs.append(SourceRef(
                source_id=row['source_id'] or '', trust_tier=row['trust_tier'] or '',
                name=row['name'] or '', url=row['url'] or '',
                wire_attribution=wire_attribution, text=article_text,
                headline=article['title'] if article else '',
            ))
            evidence.append(f"{row['name']}\n{row['url']}\n{article_text[:500]}")

        groups = count_independent_sources(refs)
        eligible = is_publish_eligible(refs, scope=card['category'] or '')
        if eligible:
            continue
        quarantined += 1
        reasons = []
        if not refs or not groups:
            reasons.append("publisher_provenance_unresolved")
        if len(groups) < 2:
            reasons.append("fewer_than_two_independent_sources")
        if any('news.google.' in (ref.url or '').lower() for ref in refs):
            reasons.append("aggregator_url_not_original_publisher")
        if apply:
            db.execute(
                "UPDATE cards SET verified_status='pending_review' WHERE id=? AND verified_status='published'",
                (card['id'],),
            )
            pending = db.execute(
                "SELECT 1 FROM review_queue WHERE card_id=? AND status='pending' LIMIT 1",
                (card['id'],),
            ).fetchone()
            if not pending:
                db.execute(
                    "INSERT INTO review_queue (id, card_id, reasons, source_excerpts, status) VALUES (?, ?, ?, ?, 'pending')",
                    (str(uuid.uuid4()), card['id'], json.dumps(reasons),
                     (f"{card['headline']}\n{card['summary']}\n\n" + "\n-----\n".join(evidence))[:12000]),
                )
    if apply:
        db.commit()
    return {"examined": examined, "quarantined": quarantined}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=Path(__file__).resolve().parents[1] / 'newsreels.db')
    parser.add_argument('--apply', action='store_true', help='move ineligible published cards to pending review')
    args = parser.parse_args()
    connection = sqlite3.connect(str(args.db))
    try:
        result = quarantine_unverifiable_cards(connection, apply=args.apply)
        print(json.dumps({**result, 'mode': 'apply' if args.apply else 'dry-run'}, sort_keys=True))
    finally:
        connection.close()


if __name__ == '__main__':
    main()
