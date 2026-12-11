# NEWZZ Phase 5 release audit

Audit date: 2026-12-09 (Asia/Kolkata). Scope: local repository, configured development SQLite database, focused tests, source registry and official feed probes. No production database, hosted staging deployment, or external load environment was available. This report is not a production-readiness declaration.

## Changes and evidence

| Area | Defect / evidence | Correction or result | Verification |
|---|---|---|---|
| Summary validation | 180–260 word and sentence-count rules rejected newer concise structured summaries; section headings distorted sentence counts; “disaster” was treated as opinion language. | Validator now rejects empty text, uses a 500-word safety ceiling, drops sentence-count gate, permits concise summaries and factual disaster language. | `apps/worker/tests/test_validate.py` and summarizer tests pass in focused suite. This does not implement the requested three reading depths or a human fact-completeness benchmark. |
| Production configuration | SQLite could be accepted in production; permissive default/wildcard settings were possible. | Production requires PostgreSQL, a non-default 32+ character admin secret, explicit non-local CORS origins; lifespan validates configuration. Docker no longer copies a DB or supplies SQLite/default credentials. Startup exits on migration failure. | Production config and lifespan tests pass. Hosted deployment not tested. |
| API security | Manual feed refresh was available by GET and lacked required admin authorization. | Changed to authenticated POST. Health failures no longer echo raw database exceptions. Readiness checks migration head. | Crawl security and health focused tests pass. Other auth, rate limiting, CORS, and quota concerns remain. |
| Translation status | Provider presence was represented as language support and IndicTrans2 readiness was overstated. | API reports provider credentials separately from operational/quality validation; IndicTrans2 requires model path and dependencies; unmeasured Groq fallback claims removed. | Translation integrity/status tests pass. No 23-language provider benchmark or native review. |
| Database | Alembic revision lagged physical schema. | Backed up, tested 0011–0015 on staging copy, migrated configured dev DB to 0015. No stamp-only repair. | Backup hash/integrity and staging migration recorded in [database report](phase5-database-migration.md). Existing 7,033 FK violations remain. Production DB absent. |
| Regional sources | Registry records were liable to be read as actual coverage. | Evidence distinguishes active registry rows from working feeds; verified official feed URLs documented. | Probe evidence and 36-region registry counts in [coverage report](phase5-regional-coverage.md). No source-health dashboard or new source integration. |

## Focused test result

Command: `python -m pytest apps/api/tests/test_production_config.py apps/api/tests/test_health.py::test_lifespan_skips_create_all_in_production apps/api/tests/test_health.py::test_ready_returns_status_and_geocoder_provider apps/api/tests/test_health.py::test_ready_reports_migration_version apps/api/tests/test_crawl_trigger_security.py apps/api/tests/test_translation_integrity.py apps/worker/tests/test_validate.py apps/worker/tests/test_summarize.py -q`

Result: **52 passed, 5 warnings, 6.43 seconds**. This is a focused suite, not the full regression suite. A previous full API/worker run was recorded as 188 passed and 25 failed before the latest edits; it has not been rerun, so there is no all-green full-suite claim.

## Performance sample

Local in-process ASGI/SQLite smoke timings with `TESTING=1` (30 samples each):

| Request | p50 | p95 | max | Result |
|---|---:|---:|---:|---|
| `/health` | 0.58 ms | 1.17 ms | 27.78 ms | 200 |
| `/ready` | 10.76 ms | 24.48 ms | 110.46 ms | 200 |
| `/feed?limit=20` | 11.23 ms | 13.64 ms | 47.56 ms | 200, zero items |
| 20 concurrent `/feed?limit=20` | 142.89 ms p50 | 160.52 ms p95 | 164.03 ms | 200, zero items |

These are local empty-feed timings, not production load tests. They say nothing about populated feeds, provider latency, sustained concurrency, worker throughput, or memory use.

The first performance probe omitted `TESTING=1`; application startup initiated its built-in live RSS/LLM crawl. It completed and inserted 198 article rows in the local development DB. Cards and review queue were unchanged; no content was published. The probe hit provider 429 retries. The later measurement was rerun with the test guard. This highlights that automatic startup ingestion should be removed from the API process and scheduled/observed as a separate worker before deployment.

## Security and editorial findings

- Existing admin router uses an admin-key dependency; production configuration now rejects the default key. A complete auth/session review is still needed for all frontend/user paths.
- `/translate/batch` remains unauthenticated and may spend upstream quota. It needs rate limits, request budgets, and monitoring. No distributed limiter was established.
- No evidence of provider secrets was printed or added to the frontend; local diagnostics only inspected whether configuration values were present.
- Database backup created here is unencrypted. Production backups need encryption, access control, retention, and tested restore.
- The system has correction fields, but no append-only correction/verification-status history workflow was found. Implement before editorial production.
- No discrete Critical/High/Moderate/Low public importance bands were found. Scores and reasons exist, but requested category coverage needs broader tests.
- Existing provenance/quarantine protections must remain in force. Legacy quarantined content was not reviewed or published in this phase.
- FK integrity violations, stale worker telemetry, and no per-source freshness are open release blockers.

## Deployment shape and required services

```mermaid
flowchart LR
  Browser[Static web client] -->|HTTPS| API[API service]
  API --> DB[(Managed PostgreSQL + pgvector)]
  API --> Cache[(Optional Redis: distributed rate limits / queues)]
  Worker[Isolated scheduled ingestion and processing worker] --> DB
  Worker --> RSS[Publisher and official feeds]
  API --> Translate[Server-side translation providers]
  Worker --> Monitor[Logs, metrics, alerts]
  API --> Monitor
```

Required before launch: HTTPS frontend/API origins; durable managed PostgreSQL with pgvector; separately deployed worker and scheduler; server-side provider credentials; encrypted managed backups; structured logs and alerting for DB readiness, ingestion freshness, feed failures, provider errors, and queue age. Redis is only justified if distributed rate limiting/coordination or queue scale requires it. Object storage is not currently evidenced as a requirement. Staging and production must use separate databases and credentials. No deployment or rollback test was performed.

## Release gates

| Gate | Status |
|---|---|
| Database migration and recovery | Partial: dev migration/staging copy passed; legacy FK violations and production restore unverified |
| Summary quality | Partial: validator conflict fixed; depth modes/fact-trace benchmark incomplete |
| News verification | Partial: strict provenance changes exist; correction audit and wider end-to-end proof incomplete |
| Translation | Fail: no non-English language quality-certified |
| Regional coverage | Fail: registry exists but health/freshness/language telemetry is missing |
| Security | Fail: unauthenticated translation quota route and full audit remain |
| Reliability | Fail: worker freshness/monitoring and separate worker deployment not proven |
| Performance | Partial: local empty-feed smoke only; no production-like load test |
| Frontend | Not verified in this phase: no current browser journeys/screenshots |
| Deployment | Fail: staging deployment and rollback not run |

## External setup still required

- Production and staging PostgreSQL (with pgvector) connection strings, isolated from development.
- Strong per-environment `ADMIN_API_KEY`, explicit frontend CORS origin, and separate provider credentials in the secret manager.
- Bhashini/ULCA credentials if that provider is selected; language-specific provider/model choices only after benchmark.
- Native reviewers for each language offered as quality-validated.
- Monitoring/logging/alerting destination, encrypted backup storage, retention policy, and an operator-owned restore window.
- Hosting for API and separate worker/scheduler, domain and HTTPS, and a staging deployment environment.
- Official/state publisher source-owner review and measured feed polling before local coverage is claimed.

## Overall decision

**Not production-ready.** The work closes several known code and reporting defects, but unresolved database FK violations, unvalidated translation, incomplete regional telemetry, security/quota gaps, missing editorial correction history, and absent hosted staging/rollback/E2E evidence fail release gates. Preserve the existing worktree changes; this audit did not stage or commit files.
