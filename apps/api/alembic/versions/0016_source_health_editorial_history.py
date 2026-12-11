"""Add source poll telemetry and append-only editorial events.

Revision ID: 0016_source_health_editorial_history
Revises: 0015_translation_cache_and_prefs
"""
from alembic import op
import sqlalchemy as sa

revision = "0016_source_health_editorial_history"
down_revision = "0015_translation_cache_and_prefs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    source_columns = {c["name"] for c in inspector.get_columns("sources")}
    with op.batch_alter_table("sources") as batch:
        for name, length in (("country_code", 2), ("language_code", 16), ("independence_group", 128)):
            if name not in source_columns:
                batch.add_column(sa.Column(name, sa.String(length), nullable=True))
    if not inspector.has_table("source_health"):
        op.create_table(
            "source_health",
            sa.Column("source_id", sa.String(36), sa.ForeignKey("sources.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
            sa.Column("last_success_at", sa.DateTime(timezone=True)),
            sa.Column("last_article_received_at", sa.DateTime(timezone=True)),
            sa.Column("http_status", sa.Integer()),
            sa.Column("parse_error", sa.String(512)),
            sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("average_duration_ms", sa.Float()),
            sa.Column("valid_entries", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("current_entries", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("classification", sa.String(32), nullable=False, server_default="unverified"),
            sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
    if not inspector.has_table("editorial_history"):
        op.create_table(
            "editorial_history",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("article_id", sa.String(36), nullable=False),
            sa.Column("card_id", sa.String(36), sa.ForeignKey("cards.id"), nullable=True),
            sa.Column("event_type", sa.String(48), nullable=False),
            sa.Column("previous_value", sa.JSON()),
            sa.Column("new_value", sa.JSON()),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("actor", sa.String(128), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("supporting_evidence", sa.JSON()),
        )
        op.create_index("ix_editorial_history_article_id", "editorial_history", ["article_id"])
        op.create_index("ix_editorial_history_card_id", "editorial_history", ["card_id"])
    if bind.dialect.name == "sqlite":
        op.execute("CREATE TRIGGER editorial_history_no_update BEFORE UPDATE ON editorial_history BEGIN SELECT RAISE(ABORT, 'editorial_history is append-only'); END")
        op.execute("CREATE TRIGGER editorial_history_no_delete BEFORE DELETE ON editorial_history BEGIN SELECT RAISE(ABORT, 'editorial_history is append-only'); END")
    elif bind.dialect.name == "postgresql":
        op.execute("CREATE FUNCTION reject_editorial_history_mutation() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'editorial_history is append-only'; END; $$")
        op.execute("CREATE TRIGGER editorial_history_append_only BEFORE UPDATE OR DELETE ON editorial_history FOR EACH ROW EXECUTE FUNCTION reject_editorial_history_mutation()")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS editorial_history_no_update")
        op.execute("DROP TRIGGER IF EXISTS editorial_history_no_delete")
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS editorial_history_append_only ON editorial_history")
        op.execute("DROP FUNCTION IF EXISTS reject_editorial_history_mutation()")
    op.drop_index("ix_editorial_history_card_id", table_name="editorial_history")
    op.drop_index("ix_editorial_history_article_id", table_name="editorial_history")
    op.drop_table("editorial_history")
    op.drop_table("source_health")
    with op.batch_alter_table("sources") as batch:
        batch.drop_column("independence_group")
        batch.drop_column("language_code")
        batch.drop_column("country_code")
