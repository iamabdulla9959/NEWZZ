# NEWZZ Phase 5.1 critical blocker remediation

Date: 2026-12-09 (Asia/Kolkata). Changes were applied to the existing worktree and local development database only. Production was not contacted or modified.

## 1. Foreign-key reconciliation

An inventory of every current violation is in [phase5.1-fk-inventory.csv](phase5.1-fk-inventory.csv). Each row records the child row ID, offending foreign-key column/value, parent table, and an independent parent-key recheck. The snapshot still reports 7,033 violation rows:

| Relationship | Rows | Disposition |
|---|---:|---|
| `card_sources.source_id` → `sources.id` | 4,121 | Preserved; no verified publisher identity/source row to relink safely |
| `articles.cluster_id` → `story_clusters.id` | 2,594 | Preserved; cluster history or a defensible matching event cannot be inferred from the FK snapshot |
| `review_queue.card_id` → `cards.id` | 318 | Preserved; no card evidence to reconstruct editorial decisions |

The invalid parent key is absent for every inventoried row. The database contains no deletion/change log that establishes whether the parent was removed, the relationship was imported incorrectly, or another process caused the inconsistency. Therefore orphaned relationship rows cannot be distinguished from intentionally retained historical rows by current evidence alone. No row was deleted, rewritten, published, or relinked. This is an explicit, evidence-based hold pending source/event reconciliation and editorial approval; it does **not** meet the acceptance gate requiring approved dispositions.

Backup: `backups/phase5.1-20261209/newsreels-pre-0016.sqlite3`, 101,486,592 bytes, SHA-256 `f106c2481cf29761754847a6099fbb82da01b2b4151452a58b834b57d9c95d5d`. Before migration: SQLite `integrity_check=ok`, Alembic 0015, 7,033 FK rows. Alembic 0016 first ran on `staging-0016.sqlite3`; integrity remained `ok`, FK rows remained 7,033, and row counts remained unchanged (sources 622, articles 4,354, cards 3,982, review queue 4,300, preferences 45, translations 0). The local development database then advanced to 0016. Current integrity is `ok`, still 7,033 FK rows, and zero history/health rows before monitor operation. Machine-readable migration evidence: `backups/phase5.1-20261209/migration-report.json`.

Recovery: stop writers, take a fresh protected snapshot, restore into a separate temporary database, check schema/version/integrity/FKs and row counts, compare with the latest state, reconcile changes newer than the snapshot, then switch connections in maintenance and run readiness checks. Keep both backups. Do not downgrade 0016 to discard history/telemetry or erase newer data. The pre-0016 file is an unencrypted SQLite backup; production retention requires encrypted, access-controlled storage.

PostgreSQL/pgvector staging was not possible: Docker is not installed and no PostgreSQL staging URL was configured. SQLite staging does not prove PostgreSQL migration correctness.

## 2. API, worker, and scheduler separation

| Component | Current behavior |
|---|---|
| API | Startup performs no scheduler setup or ingestion. `/feed` reads only. Authenticated `POST /feed/refresh` creates a persistent request for the worker; it never calls RSS/LLM ingestion inline. |
| Worker | `apps/worker/worker/main.py` runs separately through `worker_start.sh`. It polls queued manual requests and schedules RSS, Currents, NewsData, decay, and source-health jobs. Existing lease fencing, request heartbeats/retry recovery, and `WorkerRun` history remain in place. |
| Scheduler | APScheduler lives only in the worker process. Source-health polling uses a database lease and each completed run is recorded as a `WorkerRun`; `/health/ingestion` detects stale/failing runs. |

Tests prove development and production lifespan do not create background tasks, GET `/feed` does not call the legacy ingestion function, and manual refresh only queues work. A production-configured process against a real PostgreSQL service was not run. LLM translation remains request-driven through API; a durable queued translation-job type is not implemented.

## 3. Source health

Migration 0016 adds source-level `SourceHealth` telemetry and optional country, language, and independence-group fields. `worker.source_health.poll_source_health` checks feed URLs, HTTP status, parser errors, valid entry count, current (7-day) entry count, consecutive failures, and rolling request duration. It classifies sources as healthy only when valid, current entries were observed; HTTP 200 alone is insufficient. The worker schedules a poll every 30 minutes by default. The authenticated `GET /admin/source-health` endpoint exposes registry metadata and latest checks.

Existing source language/country/independence metadata remains null; this audit does not infer it. Aggregator/direct is a hostname heuristic, not publisher verification. No live poll of the 622-row registry was run, so source classifications remain `unverified` until the worker polls each row. Health polling tests use mock RSS responses; network coverage is unmeasured.

## 4. Translation abuse controls and language claims

`POST /translate/batch` now caps request bodies at 16 KiB, limits IDs to 64 characters and 10 per request, deduplicates them, and applies per-IP 10 requests/minute and 100 cards/day budgets. Limits are atomic Redis Lua counters shared across production instances; production fails closed with 503 if Redis is unavailable. Development uses an in-process fallback. No provider credential is returned. Tests cover request size, identifier and batch bounds, request limits, daily card budgets, and production Redis outage. Provider cost telemetry, quota integration, abuse dashboards, proxy-aware trusted IP configuration, and cross-instance live Redis tests remain outstanding.

The browser audit found the onboarding label falsely claimed “Server-translated with factual verification” for unvalidated languages and advertised 60-word reels. The three identical HTML distributions now label non-English translation experimental/unvalidated, retain original access, and do not present a fixed word-count promise. A source regression test ensures all shipped HTML copies match. Native language copy review remains necessary; browser validation did not use a fresh profile after the text edit.

## 5. Editorial history

Migration 0016 adds `editorial_history`. SQLite and PostgreSQL triggers reject UPDATE and DELETE. Admin-only `POST /admin/cards/{id}/history` appends an event with previous/new values, time, actor label, reason, and evidence. Published cards expose events via `GET /card/{id}/history`; unauthorized writes are rejected. Tests verify append-only database behavior and the API read/write path on an isolated migrated test database.

Automated history emission for all article creation, source changes, summary revisions, conflict flags, approval/rejection, correction, and retraction paths is not yet wired through every writer. The history endpoint is not yet connected to the article detail UI, and a shared admin API key cannot identify an individual editor (actor is honestly recorded as `admin_api_key`). This gate remains incomplete.

## 6. Public importance

`packages/ranking_engine/importance_levels.py` assigns Critical (impact ≥85 or impact ≥70 and urgency ≥85), High (impact ≥65 or urgency ≥70), Moderate (impact ≥35), otherwise Low. It does not use verification confidence, regional/personal relevance, or popularity. Feed output includes the band and an explanation with its objective impact/urgency scores and strongest dimension evidence. Threshold, explanation, and domain smoke tests cover disasters, safety, health, education, employment, finance, and policy. Editorial calibration against real-world events is still needed; the bands are deterministic rules, not a claim of expert validation.

## 7. Test and browser evidence

Full relevant command:

```text
NEWZZ_TEST_DATABASE_URL=sqlite:///D:/News/backups/phase5.1-20261209/full-suite.sqlite3 python -m pytest apps/api/tests apps/worker/tests packages/ranking_engine/tests -q --tb=short
```

Result: **268 passed, 32 warnings, 75.98 seconds** using an isolated SQLite DB migrated to head. The configurable test DB path avoids stale append-only data from earlier test runs. It is not PostgreSQL evidence.

Focused post-change tests also verified API startup/feed behavior, manual refresh queueing, source health mock polling, append-only history, translation limits, language copy parity, and ranking levels. Local Brave browser smoke at `127.0.0.1:8765` completed onboarding with Telangana selected, proceeded to the empty feed, and confirmed the empty state says “No verified regional news is currently available.” No actual article was published or translated. The browser screenshot was observed during the session; no screenshot file was saved to the repository. The updated language label was source-checked, not re-rendered after the edit.

## 8. Release blockers

- 7,033 FK violations remain without evidence-supported repair or an approved final disposition.
- PostgreSQL/pgvector staging migration and rollback were not tested; Docker and a staging connection are unavailable.
- Source poll results, source metadata, publisher independence, and regional freshness are not yet populated/validated.
- Translation budgets need live Redis verification, trusted-proxy IP handling, provider cost/quota monitoring, and 23-language human review.
- Editorial history is append-only but not automatically emitted by every editorial writer and is not yet visible in the article UI.
- Browser journey was limited to onboarding and empty feed; failure scenarios and all user journeys remain untested.
- API-only translation and no durable translation queue remain architectural gaps.

**Phase 5.1 acceptance is not complete and NEWZZ remains not production-ready.** No production database was modified, no tests were committed, and no unrelated worktree changes were reset.
