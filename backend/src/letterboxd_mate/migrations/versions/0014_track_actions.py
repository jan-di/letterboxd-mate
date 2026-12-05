"""film and ranking caches, track action state, messages

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

_now = sa.text("now()")


def upgrade() -> None:
    op.add_column("letterboxd_lists", sa.Column("version", sa.String(length=32), nullable=True))
    op.create_table(
        "letterboxd_films",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("release_year", sa.Integer(), nullable=True),
        sa.Column("poster_url", sa.String(length=500), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "letterboxd_rankings",
        sa.Column("key", sa.String(length=100), primary_key=True),
        sa.Column("film_ids", postgresql.ARRAY(sa.String(length=32)), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "letterboxd_unwatched",
        sa.Column("source", sa.String(length=100), primary_key=True),
        sa.Column("letterboxd_id", sa.String(length=32), primary_key=True),
        sa.Column("film_id", sa.String(length=32), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "action_user_state",
        sa.Column(
            "action_id",
            sa.Uuid(),
            sa.ForeignKey("actions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("letterboxd_id", sa.String(length=32), primary_key=True),
        sa.Column("film_id", sa.String(length=32), nullable=True),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_now, nullable=False),
    )
    op.create_table(
        "messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "action_id", sa.Uuid(), sa.ForeignKey("actions.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("type", sa.String(length=50), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now, nullable=False),
    )
    op.create_index("ix_messages_feed", "messages", ["workspace_id", "created_at", "id"])
    op.create_index("ix_messages_created", "messages", ["created_at"])


def downgrade() -> None:
    op.drop_table("messages")
    op.drop_table("action_user_state")
    op.drop_table("letterboxd_unwatched")
    op.drop_table("letterboxd_rankings")
    op.drop_table("letterboxd_films")
    op.drop_column("letterboxd_lists", "version")
