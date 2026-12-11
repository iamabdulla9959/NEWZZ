from __future__ import annotations

import importlib
import sys
from pathlib import Path


def test_public_live_feed_builder_delegates_to_canonical_worker(monkeypatch):
    repo_root = Path(__file__).resolve().parents[3]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    module = importlib.import_module("scripts.ingest_real_live_news")
    calls = []
    monkeypatch.setattr("worker.main.run_rss_once", lambda: calls.append("canonical"))
    monkeypatch.setattr(
        module.feedparser,
        "parse",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("legacy RSS path invoked")),
    )

    module.fetch_and_build_live_feed(target_state="Bihar", max_per_feed=1)

    assert calls == ["canonical"]
