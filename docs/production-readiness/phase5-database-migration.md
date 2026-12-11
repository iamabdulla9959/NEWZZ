# Phase 5 database migration and recovery report

Date: 2026-12-09 (Asia/Kolkata)

## Evidence and outcome

The configured local development database is SQLite at `D:/News/newsreels.db`. No production PostgreSQL connection was configured in this environment, so no production database was inspected or changed.

Before migration, the database reported Alembic revision `0010_ranking_engine_fields`, although later physical schema changes through `0014` were present. `card_translations` and the two user preference columns from `0015` were absent. Local evidence establishes revision/schema drift, but does not identify whether it came from manual DDL, a partial migration, or another process. The version row was not stamped or edited to conceal the drift.

A SQLite backup was made at `backups/phase5-20261209/newsreels-before-phase5.sqlite3` (62,402,560 bytes; SHA-256 `cc60865fb70000a563f1b409948d0be9a4bb57784db824a5e9f6a926bd24f896`). The backup report records `integrity_check=ok`, revision `0010`, and 7,033 foreign-key-check rows. Migrations 0011–0015 first ran on a staging copy; staging reached `0015_translation_cache_and_prefs`, passed integrity check, and retained all pre-existing row counts. The configured development database was then migrated to 0015. The pre-existing FK violations were preserved, not “fixed” by deleting user or editorial data.

The FK check reports 7,033 violation rows: card_sources→sources 4,121; articles→story_clusters 2,594; review_queue→cards 318. These are violation-row counts, not necessarily unique orphan records. They remain a data-integrity release blocker and need a separately reviewed reconciliation plan.

The backup predates a later accidental local startup ingestion during an API timing probe. That probe added 198 articles; it did not change the 3,982 cards, all still `pending_review`, or the 4,300 review queue rows. Do not restore the pre-probe backup without reconciling those later article rows. This incident is documented because restoring that file as-is would discard post-backup changes.

## Recovery procedure

1. Stop API and worker writers and record the maintenance window.
2. Take a fresh, protected backup of the current database and verify its hash.
3. Restore the desired snapshot to a separate temporary database; never overwrite the only copy.
4. Run SQLite integrity, foreign-key, schema, Alembic revision, and row-count checks on the temporary restore. Review differences against the fresh backup, including post-snapshot articles and editorial changes.
5. Reconcile required later data under editorial/data-owner review. Do not auto-publish quarantined cards.
6. During maintenance, point the application to the validated restored database, run readiness checks, then resume writers only after validation.
7. Retain both pre-restore and post-restore backups for reconciliation and rollback.

Do not use an Alembic downgrade as the rollback plan: earlier downgrades may remove schema/data, and 0015 downgrade removes translation cache/preferences fields. A restore is also data-losing relative to its snapshot unless later changes are reconciled. The existing local backup is unencrypted SQLite; restrict filesystem access and move retained backups to encrypted, access-controlled storage before production use.

## Release decision

Local development migration succeeded on a staging copy and the dev database. Production migration, Postgres compatibility, production backup/restore, and deployment rollback remain unverified. Do not treat this as a production migration sign-off.
