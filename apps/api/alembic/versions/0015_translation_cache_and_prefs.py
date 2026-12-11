"""Add card_translations cache table and preferred_language/preferred_state to user_preferences.

Revision ID: 0015_translation_cache_and_prefs
Revises: 0014_add_newzz_published_at
Create Date: 2026-12-09 10:00:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0015_translation_cache_and_prefs"
down_revision: Union[str, Sequence[str], None] = "0014_add_newzz_published_at"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    up_cols = {col["name"] for col in insp.get_columns("user_preferences")}
    with op.batch_alter_table("user_preferences") as batch_op:
        if "preferred_language" not in up_cols:
            batch_op.add_column(
                sa.Column("preferred_language", sa.String(length=16), nullable=False, server_default="en")
            )
        if "preferred_state" not in up_cols:
            batch_op.add_column(
                sa.Column("preferred_state", sa.String(length=128), nullable=True)
            )

    if "card_translations" not in insp.get_table_names():
        op.create_table(
            "card_translations",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("card_id", sa.String(length=36), nullable=False),
            sa.Column("target_language", sa.String(length=16), nullable=False),
            sa.Column("provider", sa.String(length=64), nullable=False),
            sa.Column("source_hash", sa.String(length=64), nullable=False),
            sa.Column("translated_headline", sa.Text(), nullable=True),
            sa.Column("translated_summary", sa.Text(), nullable=True),
            sa.Column("translated_why", sa.Text(), nullable=True),
            sa.Column("translated_content", sa.Text(), nullable=True),
            sa.Column("original_content", sa.Text(), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="translated"),
            sa.Column("validation_passed", sa.Boolean(), nullable=False),
            sa.Column("validation_reasons", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
            sa.ForeignKeyConstraint(["card_id"], ["cards.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("card_id", "target_language", name="uq_card_translations_card_lang"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if "card_translations" in insp.get_table_names():
        op.drop_table("card_translations")

    up_cols = {col["name"] for col in insp.get_columns("user_preferences")}
    with op.batch_alter_table("user_preferences") as batch_op:
        if "preferred_state" in up_cols:
            batch_op.drop_column("preferred_state")
        if "preferred_language" in up_cols:
            batch_op.drop_column("preferred_language")
